"""TaxFlow transactional ledger. Monetary values are integer hundredths of UGX."""
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from datetime import date, datetime
from zoneinfo import ZoneInfo
import sqlite3
import os
import json

ACCOUNTS = {'Cash':'asset','Mobile Money':'asset','Bank':'asset','Receivables':'asset','Inventory':'asset','Input VAT':'asset','Output VAT':'liability','Payables':'liability','Capital':'equity','Sales':'revenue','COGS':'expense','Operating Expenses':'expense','Wastage':'expense','Stock Adjustment':'expense','Purchase Return Variance':'expense','Drawings':'equity'}
RATES = {'standard':Decimal('0.18'),'zero':Decimal(0),'exempt':Decimal(0)}
PAYMENTS = {'cash':'Cash','mobile':'Mobile Money','bank':'Bank','credit':'Receivables'}

def decimal(v):
    try: n = Decimal(str(v))
    except (InvalidOperation, ValueError): raise ValueError('Invalid number')
    if not n.is_finite() or abs(n)>Decimal('1000000000000'): raise ValueError('Number out of range')
    return n

def money(v): return int((decimal(v)*100).quantize(Decimal(1),rounding=ROUND_HALF_UP))
def amount(v): return float(Decimal(v)/100)
def rounding(v): return int(v.quantize(Decimal(1),rounding=ROUND_HALF_UP))
def split(price, qty, category, inclusive):
    if category not in RATES: raise ValueError('Unknown tax category')
    gross_or_net=decimal(price)*decimal(qty)*100
    if gross_or_net<=0: raise ValueError('Amount must be positive')
    rate=RATES[category]
    if inclusive:
        gross=rounding(gross_or_net); net=rounding(Decimal(gross)/(1+rate)); vat=gross-net
    else:
        net=rounding(gross_or_net); vat=rounding(Decimal(net)*rate); gross=net+vat
    if gross<=0: raise ValueError('Amount rounds to zero')
    return net,vat,gross

SCHEMA='''
CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY,sku TEXT UNIQUE NOT NULL,name TEXT NOT NULL,unit TEXT NOT NULL,pack TEXT NOT NULL,factor TEXT NOT NULL,price TEXT NOT NULL,category TEXT NOT NULL,reorder TEXT NOT NULL,qty TEXT NOT NULL DEFAULT '0',value INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS documents(id INTEGER PRIMARY KEY,day TEXT NOT NULL,kind TEXT NOT NULL,party TEXT NOT NULL,payment TEXT NOT NULL,reference TEXT NOT NULL,fdn TEXT NOT NULL DEFAULT '',created TEXT NOT NULL,request_id TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS lines(id INTEGER PRIMARY KEY,doc INTEGER NOT NULL REFERENCES documents(id),item INTEGER REFERENCES items(id),label TEXT NOT NULL,category TEXT NOT NULL,quantity TEXT NOT NULL,unit TEXT NOT NULL,price TEXT NOT NULL,inclusive INTEGER NOT NULL,net INTEGER NOT NULL,vat INTEGER NOT NULL,gross INTEGER NOT NULL,eligible INTEGER NOT NULL,cost INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS journal(id INTEGER PRIMARY KEY,doc INTEGER NOT NULL REFERENCES documents(id),line INTEGER REFERENCES lines(id),account TEXT NOT NULL,debit INTEGER NOT NULL CHECK(debit>=0),credit INTEGER NOT NULL CHECK(credit>=0),CHECK(debit=0 OR credit=0));
CREATE INDEX IF NOT EXISTS journal_doc ON journal(doc);
CREATE INDEX IF NOT EXISTS documents_day ON documents(day);
CREATE TABLE IF NOT EXISTS parties(id INTEGER PRIMARY KEY, role TEXT NOT NULL CHECK(role IN ('customer','supplier')), name TEXT NOT NULL COLLATE NOCASE, tin TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '', UNIQUE(role,name));
CREATE TABLE IF NOT EXISTS period_locks(id INTEGER PRIMARY KEY,through_day TEXT NOT NULL UNIQUE,reason TEXT NOT NULL,created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS allocations(id INTEGER PRIMARY KEY,invoice INTEGER NOT NULL REFERENCES documents(id),settlement INTEGER NOT NULL REFERENCES documents(id),amount INTEGER NOT NULL CHECK(amount>0));
CREATE TABLE IF NOT EXISTS quotes(id INTEGER PRIMARY KEY,day TEXT NOT NULL,party TEXT NOT NULL,valid_until TEXT NOT NULL,lines_json TEXT NOT NULL,total INTEGER NOT NULL,converted INTEGER REFERENCES documents(id));
CREATE TABLE IF NOT EXISTS deliveries(id INTEGER PRIMARY KEY,invoice INTEGER UNIQUE NOT NULL REFERENCES documents(id),destination TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'pending',updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reconciliations(id INTEGER PRIMARY KEY,day TEXT NOT NULL,account TEXT NOT NULL,statement INTEGER NOT NULL,ledger INTEGER NOT NULL,notes TEXT NOT NULL,created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS shifts(id INTEGER PRIMARY KEY,operator TEXT NOT NULL,opened TEXT NOT NULL,opening INTEGER NOT NULL,initial_journal INTEGER NOT NULL,closed TEXT,closing INTEGER,expected INTEGER);

'''

def connect(path=None, *, initialize=True):
    if path is None and os.environ.get('DATABASE_URL'):
        from postgres_store import PostgresStore
        db=PostgresStore(os.environ['DATABASE_URL'])
        if initialize: db.executescript(SCHEMA); migrate(db)
        return db
    db=sqlite3.connect(path or os.environ.get('TAXFLOW_DB','taxflow.sqlite3'),timeout=20)
    db.row_factory=sqlite3.Row; db.execute('PRAGMA foreign_keys=ON')
    if initialize: db.executescript(SCHEMA); migrate(db)
    return db

def today():
    return datetime.now(ZoneInfo("Africa/Kampala")).date().isoformat()

def migrate(db):
    # Additive migration, preserving original posted documents.
    additions={'documents':{'due_day':"TEXT NOT NULL DEFAULT ''",'original_doc':'INTEGER','reason':"TEXT NOT NULL DEFAULT ''",'actor_id':'INTEGER','actor_name':"TEXT NOT NULL DEFAULT ''"},
               'lines':{'base_qty':"TEXT NOT NULL DEFAULT '0'",'original_line':'INTEGER','discount':"TEXT NOT NULL DEFAULT '0'"}}
    with db:
        db.execute('BEGIN IMMEDIATE')
        for table,columns in additions.items():
            existing={r['name'] for r in db.execute(f'PRAGMA table_info({table})')}
            for name,definition in columns.items():
                if name not in existing: db.execute(f'ALTER TABLE {table} ADD COLUMN {name} {definition}')
        # Legacy product lines: the original catalog was immutable.
        for row in db.execute("SELECT l.id,l.quantity,l.unit,i.unit AS base_unit,i.pack,i.factor FROM lines l JOIN items i ON i.id=l.item WHERE l.base_qty='0' AND l.original_line IS NULL").fetchall():
            base=decimal(row['quantity'])*(decimal(row['factor']) if row['unit']==row['pack'] and row['pack']!=row['base_unit'] else 1)
            db.execute('UPDATE lines SET base_qty=? WHERE id=?',(str(base),row['id']))
        for role,kinds in [('customer',('sale','customer_payment')),('supplier',('purchase','expense','supplier_payment'))]:
            for row in db.execute('SELECT DISTINCT party FROM documents WHERE kind IN ('+','.join('?' for _ in kinds)+") AND party<>''",kinds).fetchall():
                db.execute('INSERT OR IGNORE INTO parties(role,name) VALUES(?,?)',(role,row['party']))
        # Allocate historic settlements once, FIFO, without rewriting their general ledger.
        for row in db.execute("SELECT d.id,d.kind,d.party,SUM(l.gross) AS gross FROM documents d JOIN lines l ON l.doc=d.id WHERE d.kind IN ('customer_payment','supplier_payment') AND NOT EXISTS(SELECT 1 FROM allocations a WHERE a.settlement=d.id) GROUP BY d.id ORDER BY d.id").fetchall():
            allocate(db,row['id'],row['party'],'customer' if row['kind']=='customer_payment' else 'supplier',row['gross'],before=row['id'])

def party_name(db,role,name):
    name=str(name).strip()
    if not name: return ''
    db.execute('INSERT OR IGNORE INTO parties(role,name) VALUES(?,?)',(role,name))
    return db.execute('SELECT name FROM parties WHERE role=? AND lower(name)=lower(?)',(role,name)).fetchone()[0]

def save_party(db,data):
    role=data.get('role'); name=str(data.get('name','')).strip()
    if role not in ('customer','supplier') or not name: raise ValueError('Name and party type are required')
    with db:
        db.execute('BEGIN IMMEDIATE')
        canonical=party_name(db,role,name)
        db.execute('UPDATE parties SET tin=?,phone=?,email=? WHERE role=? AND lower(name)=lower(?)',(str(data.get('tin','')),str(data.get('phone','')),str(data.get('email','')),role,canonical))
        return db.execute('SELECT id FROM parties WHERE role=? AND lower(name)=lower(?)',(role,canonical)).fetchone()[0]

def invoices(db,role,party=None,before=None):
    kinds=('sale',) if role=='customer' else ('purchase','expense')
    query="SELECT d.id,d.day,d.due_day,d.party,d.kind,SUM(l.gross) gross,COALESCE((SELECT SUM(a.amount) FROM allocations a WHERE a.invoice=d.id),0) settled FROM documents d JOIN lines l ON l.doc=d.id WHERE d.payment='credit' AND d.kind IN ("+','.join('?' for _ in kinds)+')'
    args=list(kinds)
    if party: query+=' AND lower(d.party)=lower(?)';args.append(party)
    if before: query+=' AND d.id<?';args.append(before)
    return [dict(r,outstanding=r['gross']-r['settled']) for r in db.execute(query+' GROUP BY d.id ORDER BY d.day,d.id',args)]

def allocate(db,settlement,party,role,total,invoice=None,before=None):
    remaining=total
    for row in invoices(db,role,party,before):
        if invoice is not None and row['id']!=invoice: continue
        applied=min(max(row['outstanding'],0),remaining)
        if applied:
            db.execute('INSERT INTO allocations(invoice,settlement,amount) VALUES(?,?,?)',(row['id'],settlement,applied));remaining-=applied
        if not remaining: break
    if remaining: raise ValueError('Payment exceeds outstanding invoice balance')

def party_accounts(db):
    result=[]
    for p in db.execute('SELECT * FROM parties ORDER BY role,name'):
        r=dict(p); rows=invoices(db,r['role'],r['name'])
        r['outstanding']=amount(sum(x['outstanding'] for x in rows));r['overdue']=amount(sum(x['outstanding'] for x in rows if x['due_day'] and x['due_day']<today()))
        r['invoices']=[dict(x,gross=amount(x['gross']),settled=amount(x['settled']),outstanding=amount(x['outstanding'])) for x in rows];result.append(r)
    return result

def close_period(db,data):
    day=date.fromisoformat(data['through_day']).isoformat();reason=str(data.get('reason','')).strip()
    if day>=today() or not reason: raise ValueError('Enter a past closing date and reason')
    with db:
        db.execute('BEGIN IMMEDIATE')
        last=db.execute('SELECT MAX(through_day) FROM period_locks').fetchone()[0]
        if last and day<=last: raise ValueError('Period already closed')
        db.execute('INSERT INTO period_locks(through_day,reason,created) VALUES(?,?,?)',(day,reason,datetime.now().isoformat()))
    return day

def assert_postable(db,day):
    if db.execute('SELECT 1 FROM period_locks WHERE through_day>=?',(day,)).fetchone(): raise ValueError('Accounting period is closed')
    latest=db.execute('SELECT MAX(day) FROM documents').fetchone()[0]
    if latest and day<latest: raise ValueError('Backdated posting is disabled to preserve historical weighted-average costs')

def get_items(db):
    result=[]
    for row in db.execute('SELECT * FROM items ORDER BY name'):
        r=dict(row); q=decimal(r['qty']); r.update(stock_value=amount(r['value']),wac=amount(Decimal(r['value'])/q) if q else 0,low_stock=q<=decimal(r['reorder'])); result.append(r)
    return result

def add_item(db,data):
    sku=str(data.get('sku','')).strip(); name=str(data.get('name','')).strip(); unit=str(data.get('unit','')).strip(); pack=str(data.get('pack','')).strip() or unit
    factor=decimal(data.get('factor',1)); price=decimal(data.get('price',0)); reorder=decimal(data.get('reorder',0)); cat=data.get('category','standard')
    if not all([sku,name,unit]) or factor<=0 or price<0 or reorder<0 or cat not in RATES: raise ValueError('Invalid catalog entry')
    with db:
        cur=db.execute('INSERT INTO items(sku,name,unit,pack,factor,price,category,reorder) VALUES(?,?,?,?,?,?,?,?)',(sku,name,unit,pack,str(factor),str(price),cat,str(reorder)))
    return cur.lastrowid

def post(db,data):
    if data.get('kind') in ('sale_return','purchase_return'): return post_return(db,data)
    kind=data.get('kind'); payment=data.get('payment','cash'); party=str(data.get('party','')).strip(); request_id=str(data.get('request_id','')).strip(); day=date.fromisoformat(data.get('day',today())).isoformat()
    if kind not in {'sale','purchase','expense','capital','wastage','customer_payment','supplier_payment','drawings','vat_payment','stock_gain','opening_stock','transfer'} or payment not in PAYMENTS or not request_id: raise ValueError('Invalid transaction')
    if day>today(): raise ValueError('Future-dated transactions are not allowed')
    if payment=='credit' and (kind not in {'sale','purchase','expense'} or not party): raise ValueError('Credit transactions require a named party')
    if kind in {'customer_payment','supplier_payment'} and not party: raise ValueError('Settlement requires a named party')
    rows=data.get('lines',[])
    if not isinstance(rows,list) or not rows or len(rows)>200: raise ValueError('Provide 1–200 lines')
    db.execute('BEGIN IMMEDIATE')
    try:
        existing=db.execute('SELECT id,kind,actor_id FROM documents WHERE request_id=?',(request_id,)).fetchone()
        if existing:
            if existing['kind']!=kind or existing['actor_id']!=data.get('_actor_id'): raise ValueError('Request ID is already in use')
            db.commit(); return existing['id']
        assert_postable(db,day)
        quote=None
        if data.get('quote_id'):
            quote=db.execute('SELECT * FROM quotes WHERE id=?',(data['quote_id'],)).fetchone()
            if kind!='sale' or not quote or quote['converted'] or quote['valid_until']<day: raise ValueError('Quotation is unavailable or expired')
            rows=json.loads(quote['lines_json']);party=quote['party']
        if kind=='sale' and data.get('_restrict_pricing') and not quote:
            validate_list_prices(db,rows)
        role='customer' if kind in ('sale','customer_payment') else 'supplier' if kind in ('purchase','expense','supplier_payment') else None
        if role and party: party=party_name(db,role,party)
        due=str(data.get('due_day') or '')
        if due and (payment!='credit' or date.fromisoformat(due).isoformat()<day): raise ValueError('Due date must be on or after a credit invoice date')
        if payment=='credit' and not due: due=day
        doc=db.execute('INSERT INTO documents(day,kind,party,payment,reference,fdn,created,request_id,due_day,reason,actor_id,actor_name) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(day,kind,party,payment,str(data.get('reference','')),str(data.get('fdn','')),datetime.now().isoformat(),request_id,due,str(data.get('reason','')),data.get('_actor_id'),str(data.get('_actor_name','')))).lastrowid
        def journal(line,entries):
            if sum(v for _,v in entries)!=0: raise ArithmeticError('Unbalanced journal')
            db.executemany('INSERT INTO journal(doc,line,account,debit,credit) VALUES(?,?,?,?,?)',[(doc,line,a,max(v,0),max(-v,0)) for a,v in entries if v])
        for r in rows:
            item=None; base_qty=Decimal(0); discount=decimal(r.get('discount',0)); cost=0; eligible=False; category='exempt'; qty=decimal(r.get('qty',1)); price=decimal(r.get('price',0)); unit='unit'; label=str(r.get('label','')).strip(); inclusive=bool(r.get('inclusive',True))
            if qty<=0: raise ValueError('Quantity must be positive')
            if discount<0 or discount>=100 or (discount and kind not in ('sale','purchase','expense')): raise ValueError('Discount must be between 0 and 100 percent')
            effective=price*(1-discount/100)
            if kind in {'sale','purchase','wastage','stock_gain','opening_stock'}:
                item=db.execute('SELECT * FROM items WHERE id=?',(r.get('item'),)).fetchone()
                if not item: raise ValueError('Item not found')
                label=item['name']; category=item['category']; unit=item['pack'] if r.get('pack') else item['unit']; base_qty=qty*(decimal(item['factor']) if r.get('pack') else 1); old_qty=decimal(item['qty']); old_value=item['value']
                if kind in {'sale','wastage'}:
                    if base_qty>old_qty: raise ValueError(f'Insufficient stock: {label}')
                    cost=old_value if base_qty==old_qty else rounding(Decimal(old_value)*base_qty/old_qty)
                    db.execute('UPDATE items SET qty=?,value=? WHERE id=?',(str(old_qty-base_qty),old_value-cost,item['id']))
                if kind in ('stock_gain','opening_stock'):
                    if not str(data.get('reason','')).strip(): raise ValueError('Stock adjustment requires a reason')
                    if kind=='opening_stock' and db.execute("SELECT 1 FROM documents WHERE kind IN ('sale','purchase','sale_return','purchase_return','wastage','stock_gain') AND id<>?",(doc,)).fetchone(): raise ValueError('Opening stock must be entered before trading')
                    cost=money(decimal(price)*qty); category='exempt';net=vat=gross=0
                    if cost<=0: raise ValueError('Stock gain requires positive valuation')
                    db.execute('UPDATE items SET qty=?,value=? WHERE id=?',(str(old_qty+base_qty),old_value+cost,item['id']))
                    entries=[('Inventory',cost),('Capital' if kind=='opening_stock' else 'Stock Adjustment',-cost)]
                elif kind=='wastage': net=vat=0; gross=0; category='exempt'; entries=[('Wastage',cost),('Inventory',-cost)]
                else:
                    net,vat,gross=split(effective,qty,category,inclusive)
                    if kind=='sale': entries=[(PAYMENTS[payment],gross),('Sales',-net),('Output VAT',-vat),('COGS',cost),('Inventory',-cost)]
                    else:
                        eligible=bool(r.get('eligible',False)); cost=net if eligible else gross
                        db.execute('UPDATE items SET qty=?,value=? WHERE id=?',(str(old_qty+base_qty),old_value+cost,item['id']))
                        entries=[('Inventory',cost),('Input VAT',vat if eligible else 0),('Payables' if payment=='credit' else PAYMENTS[payment],-gross)]
            elif kind=='expense':
                if not label: raise ValueError('Expense description required')
                category=r.get('category','exempt'); net,vat,gross=split(effective,qty,category,inclusive); eligible=bool(r.get('eligible',False)); entries=[('Operating Expenses',net if eligible else gross),('Input VAT',vat if eligible else 0),('Payables' if payment=='credit' else PAYMENTS[payment],-gross)]
            else:
                net,vat,gross=split(price,qty,'exempt',True); label=label or kind.replace('_',' ').title(); account=PAYMENTS[payment]
                if kind=='capital': entries=[(account,gross),('Capital',-gross)]
                elif kind=='drawings': entries=[('Drawings',gross),(account,-gross)]
                elif kind=='transfer':
                    dest=PAYMENTS.get(data.get('destination'))
                    if not dest or dest==account or dest=='Receivables': raise ValueError('Choose another cash/bank/mobile account')
                    entries=[(dest,gross),(account,-gross)]
                elif kind=='vat_payment':
                    liability=-db.execute("SELECT COALESCE(SUM(debit-credit),0) FROM journal WHERE account IN ('Input VAT','Output VAT')").fetchone()[0]
                    if gross>liability: raise ValueError('VAT payment exceeds current recorded liability')
                    entries=[('Output VAT',gross),(account,-gross)]
                else:
                    target='Receivables' if kind=='customer_payment' else 'Payables'; sign=1 if target=='Receivables' else -1
                    balance=db.execute('SELECT COALESCE(SUM(j.debit-j.credit),0) FROM journal j JOIN documents d ON d.id=j.doc WHERE j.account=? AND lower(d.party)=lower(?)',(target,party)).fetchone()[0]*sign
                    if gross>balance: raise ValueError('Payment exceeds party outstanding balance')
                    allocate(db,doc,party,'customer' if target=='Receivables' else 'supplier',gross,int(data['invoice']) if data.get('invoice') else None)
                    entries=[(account,gross*sign),(target,-gross*sign)]
            line=db.execute('INSERT INTO lines(doc,item,label,category,quantity,unit,price,inclusive,net,vat,gross,eligible,cost,base_qty,discount) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(doc,item['id'] if item else None,label,category,str(qty),unit,str(price),int(inclusive),net,vat,gross,int(eligible),cost,str(base_qty),str(discount))).lastrowid
            journal(line,entries)
        if quote: db.execute('UPDATE quotes SET converted=? WHERE id=?',(doc,quote['id']))
        destination=str(data.get('delivery_destination','')).strip()
        if destination and kind=='sale': db.execute('INSERT INTO deliveries(invoice,destination,updated) VALUES(?,?,?)',(doc,destination,datetime.now().isoformat()))
        db.commit(); return doc
    except BaseException:
        db.rollback(); raise

def reports(db,start,end):
    start=date.fromisoformat(start).isoformat(); end=date.fromisoformat(end).isoformat()
    if start>end: raise ValueError('Start must precede end')
    def balances(start=None):
        query='SELECT account,SUM(debit-credit) n FROM journal JOIN documents ON documents.id=journal.doc WHERE day<=?'; params=[end]
        if start: query+=' AND day>=?'; params.append(start)
        return {r['account']:r['n'] for r in db.execute(query+' GROUP BY account',params)}
    period=balances(start); cumulative=balances(); p=lambda a:period.get(a,0); c=lambda a:cumulative.get(a,0)
    revenue=-p('Sales'); cogs=p('COGS'); expenses=sum(p(a) for a in ('Operating Expenses','Wastage','Stock Adjustment','Purchase Return Variance')); profit=revenue-cogs-expenses
    output=-db.execute("SELECT COALESCE(SUM(j.debit-j.credit),0) FROM journal j JOIN documents d ON d.id=j.doc WHERE j.account='Output VAT' AND d.kind<>'vat_payment' AND d.day BETWEEN ? AND ?",(start,end)).fetchone()[0]; input_vat=p('Input VAT'); vat_net=-c('Output VAT')-c('Input VAT')
    assets={a:c(a) for a in ['Cash','Mobile Money','Bank','Receivables','Inventory']}; assets['VAT credit']=max(-vat_net,0)
    liabilities={'Payables':-c('Payables'),'VAT payable':max(vat_net,0)}
    equity={'Capital':-c('Capital'),'Drawings':-c('Drawings'),'Accumulated profit':-c('Sales')-sum(c(a) for a in ('COGS','Operating Expenses','Wastage','Stock Adjustment','Purchase Return Variance'))}
    a=sum(assets.values()); l=sum(liabilities.values()); e=sum(equity.values())
    rows=[]
    for row in db.execute("SELECT l.*,d.day,d.kind,d.party,d.reference,d.fdn,d.created,d.payment FROM lines l JOIN documents d ON d.id=l.doc WHERE d.day BETWEEN ? AND ? AND d.kind IN ('sale','purchase','expense','sale_return','purchase_return') ORDER BY d.day DESC,l.id DESC",(start,end)):
        r=dict(row)
        for k in ['net','vat','gross','cost']: r[k]=amount(r[k])
        r['journal']=[{'account':j['account'],'debit':amount(j['debit']),'credit':amount(j['credit'])} for j in db.execute('SELECT account,debit,credit FROM journal WHERE line=?',(r['id'],))]; rows.append(r)
    convert=lambda d:{k:amount(v) for k,v in d.items()}
    return {'sales':amount(revenue),'cogs':amount(cogs),'gross_profit':amount(revenue-cogs),'expenses':amount(expenses),'profit':amount(profit),'output_vat':amount(output),'input_vat':amount(input_vat),'vat_net':amount(output-input_vat),'stock':amount(c('Inventory')),'assets':convert(assets),'liabilities':convert(liabilities),'equity':convert(equity),'total_assets':amount(a),'total_liabilities_equity':amount(l+e),'balanced':a==l+e,'tax_rows':rows,'wastage':amount(p('Wastage')),'vat_balance':amount(vat_net),'vat_payments':amount(db.execute("SELECT COALESCE(SUM(j.debit),0) FROM journal j JOIN documents d ON d.id=j.doc WHERE d.kind='vat_payment' AND j.account='Output VAT' AND d.day BETWEEN ? AND ?",(start,end)).fetchone()[0]),'missing_fdn':len({r['doc'] for r in rows if r['category']=='standard' and not r['fdn']}),**accounting_details(db,start,end)}

def post_return(db,data):
    """Credit/debit note linked to original line, proportional original tax and sale cost."""
    kind=data['kind']; original_kind='sale' if kind=='sale_return' else 'purchase'
    day=date.fromisoformat(data.get('day',today())).isoformat()
    request_id=str(data.get('request_id','')).strip();reason=str(data.get('reason','')).strip()
    payment=data.get('payment','cash')
    rows=data.get('lines',[])
    if not request_id or not reason or day>today() or payment not in ('cash','mobile','bank') or not isinstance(rows,list) or not 1<=len(rows)<=200:
        raise ValueError('Return requires a reason, valid date, refund account and lines')
    db.execute('BEGIN IMMEDIATE')
    try:
        existing=db.execute('SELECT id,kind,actor_id FROM documents WHERE request_id=?',(request_id,)).fetchone()
        if existing:
            if existing['kind']!=kind or existing['actor_id']!=data.get('_actor_id'): raise ValueError('Request ID is already in use')
            db.commit();return existing['id']
        assert_postable(db,day)
        original=db.execute('SELECT * FROM documents WHERE id=? AND kind=?',(data.get('original_doc'),original_kind)).fetchone()
        if not original: raise ValueError('Original invoice not found')
        doc=db.execute('INSERT INTO documents(day,kind,party,payment,reference,fdn,created,request_id,original_doc,reason,actor_id,actor_name) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(day,kind,original['party'],payment,'TF-'+str(original['id']),str(data.get('fdn','')),datetime.now().isoformat(),request_id,original['id'],reason,data.get('_actor_id'),str(data.get('_actor_name','')))).lastrowid
        for r in rows:
            old=db.execute('SELECT * FROM lines WHERE id=? AND doc=?',(r.get('original_line'),original['id'])).fetchone()
            if not old: raise ValueError('Original line not found')
            qty=decimal(r.get('qty',0)); original_qty=decimal(old['quantity'])
            prev=db.execute('SELECT quantity,net,vat,cost,base_qty FROM lines WHERE original_line=?',(old['id'],)).fetchall()
            returned=sum((decimal(x['quantity']) for x in prev),Decimal(0))
            if qty<=0 or returned+qty>original_qty: raise ValueError('Quantity exceeds remaining returnable amount')
            def portion(key):
                return rounding(Decimal(old[key])*(returned+qty)/original_qty)+sum(x[key] for x in prev)
            net=portion('net');vat=portion('vat');gross=net+vat
            base=decimal(old['base_qty'])*qty/original_qty; item=db.execute('SELECT * FROM items WHERE id=?',(old['item'],)).fetchone()
            stock_qty=decimal(item['qty']);stock_value=item['value']
            if kind=='sale_return':
                cost=portion('cost')
                db.execute('UPDATE items SET qty=?,value=? WHERE id=?',(str(stock_qty+base),stock_value+cost,item['id']))
                entries=[('Sales',net),('Output VAT',vat),('Inventory',cost),('COGS',-cost)]
                credit_account='Receivables';sign=-1
            else:
                if base>stock_qty: raise ValueError('Insufficient stock to return to supplier')
                cost=stock_value if base==stock_qty else rounding(Decimal(stock_value)*base/stock_qty)
                db.execute('UPDATE items SET qty=?,value=? WHERE id=?',(str(stock_qty-base),stock_value-cost,item['id']))
                recoverable=vat if old['eligible'] else 0
                entries=[('Inventory',-cost),('Input VAT',-recoverable),('Purchase Return Variance',cost-(gross-recoverable))]
                credit_account='Payables';sign=1
            outstanding=0
            if original['payment']=='credit':
                invoice=next((x for x in invoices(db,'customer' if kind=='sale_return' else 'supplier',original['party']) if x['id']==original['id']),None)
                outstanding=min(gross,max(invoice['outstanding'],0)) if invoice else 0
            if outstanding: db.execute('INSERT INTO allocations(invoice,settlement,amount) VALUES(?,?,?)',(original['id'],doc,outstanding))
            entries.extend([(credit_account,sign*outstanding),(PAYMENTS[payment],sign*(gross-outstanding))])
            if sum(v for _,v in entries)!=0: raise ArithmeticError('Return journal is not balanced')
            line=db.execute('INSERT INTO lines(doc,item,label,category,quantity,unit,price,inclusive,net,vat,gross,eligible,cost,base_qty,original_line,discount) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(doc,old['item'],old['label'],old['category'],str(qty),old['unit'],old['price'],old['inclusive'],-net,-vat,-gross,old['eligible'],-cost,str(base),old['id'],old['discount'])).lastrowid
            db.executemany('INSERT INTO journal(doc,line,account,debit,credit) VALUES(?,?,?,?,?)',[(doc,line,a,max(v,0),max(-v,0)) for a,v in entries if v])
        db.commit();return doc
    except BaseException:
        db.rollback();raise

def returnable(db,doc):
    result=[]
    for r in db.execute("SELECT l.* FROM lines l JOIN documents d ON d.id=l.doc WHERE l.doc=? AND d.kind IN ('sale','purchase')",(doc,)):
        returned=sum((decimal(x[0]) for x in db.execute('SELECT quantity FROM lines WHERE original_line=?',(r['id'],))),Decimal(0))
        result.append(dict(id=r['id'],label=r['label'],unit=r['unit'],quantity=r['quantity'],remaining=str(decimal(r['quantity'])-returned),gross=amount(r['gross'])))
    return result

def accounting_details(db,start,end):
    ledger=[dict(r,debit=amount(r['debit']),credit=amount(r['credit'])) for r in db.execute('SELECT j.account,j.debit,j.credit,d.id AS doc,d.day,d.kind,d.party,d.reference FROM journal j JOIN documents d ON d.id=j.doc WHERE d.day BETWEEN ? AND ? ORDER BY d.id,j.id',(start,end))]
    trial=[]
    for a in ACCOUNTS:
        row=db.execute("SELECT COALESCE(SUM(CASE WHEN d.day<? THEN j.debit-j.credit ELSE 0 END),0) AS opening,COALESCE(SUM(CASE WHEN d.day>=? THEN j.debit ELSE 0 END),0) AS dr,COALESCE(SUM(CASE WHEN d.day>=? THEN j.credit ELSE 0 END),0) AS cr FROM journal j JOIN documents d ON d.id=j.doc WHERE d.day<=? AND j.account=?",(start,start,start,end,a)).fetchone()
        opening,dr,cr=(row["opening"],row["dr"],row["cr"])
        closing=opening+dr-cr
        trial.append(dict(account=a,category=ACCOUNTS[a],opening=amount(opening),debit=amount(dr),credit=amount(cr),closing_debit=amount(max(closing,0)),closing_credit=amount(max(-closing,0))))
    cash=('Cash','Mobile Money','Bank')
    opening=db.execute("SELECT COALESCE(SUM(j.debit-j.credit),0) FROM journal j JOIN documents d ON d.id=j.doc WHERE d.day<? AND j.account IN (?,?,?)",(start,*cash)).fetchone()[0]
    groups={r['kind']:r['n'] for r in db.execute("SELECT d.kind,SUM(j.debit-j.credit) n FROM journal j JOIN documents d ON d.id=j.doc WHERE d.day BETWEEN ? AND ? AND j.account IN (?,?,?) GROUP BY d.kind",(start,end,*cash))}
    funding=sum(groups.get(k,0) for k in ('capital','drawings'));operating=sum(groups.values())-funding
    return dict(general_ledger=ledger,trial_balance=trial,cash_flow={'Opening cash':amount(opening),'Operating cash flow':amount(operating),'Financing cash flow':amount(funding),'Net cash movement':amount(operating+funding),'Closing cash':amount(opening+operating+funding)},cash_movements={k:amount(v) for k,v in groups.items()})

def create_quote(db,data):
    party=str(data.get('party','')).strip()
    expiry=date.fromisoformat(data.get('valid_until',today())).isoformat()
    rows=data.get('lines',[])
    if not party or expiry<today() or not isinstance(rows,list) or not 1<=len(rows)<=200: raise ValueError('Quote requires customer, valid expiry and lines')
    total=0;lines=[]
    with db:
        party=party_name(db,'customer',party)
        if data.get('_restrict_pricing'): validate_list_prices(db,rows)
        for row in rows:
            item=db.execute('SELECT * FROM items WHERE id=?',(row.get('item'),)).fetchone()
            if not item: raise ValueError('Item not found')
            qty=decimal(row.get('qty',0));price=decimal(row.get('price',0));discount=decimal(row.get('discount',0));inc=bool(row.get('inclusive',True))
            if qty<=0 or not 0<=discount<100: raise ValueError('Invalid quotation quantity or discount')
            _,_,gross=split(price*(1-discount/100),qty,item['category'],inc)
            total+=gross
            lines.append(dict(item=item['id'],label=item['name'],qty=str(qty),price=str(price),discount=str(discount),pack=bool(row.get('pack')),inclusive=inc))
        return db.execute('INSERT INTO quotes(day,party,valid_until,lines_json,total) VALUES(?,?,?,?,?)',(today(),party,expiry,json.dumps(lines),total)).lastrowid

def list_quotes(db):
    return [dict(id=r['id'],day=r['day'],party=r['party'],valid_until=r['valid_until'],lines=json.loads(r['lines_json']),total=amount(r['total']),converted=r['converted']) for r in db.execute('SELECT * FROM quotes ORDER BY id DESC')]

def update_delivery(db,data):
    state=data.get('status')
    if state not in ('dispatched','delivered'): raise ValueError('Invalid delivery status')
    expected='pending' if state=='dispatched' else 'dispatched'
    with db:
        if not db.execute('UPDATE deliveries SET status=?,updated=? WHERE id=? AND status=?',(state,datetime.now().isoformat(),data.get('id'),expected)).rowcount: raise ValueError('Delivery must progress pending → dispatched → delivered')
    return True

def shift_action(db,data):
    action=data.get('action')
    with db:
        db.execute('BEGIN IMMEDIATE')
        active=db.execute('SELECT * FROM shifts WHERE closed IS NULL').fetchone()
        if action=='open':
            operator=str(data.get('operator','')).strip();opening=money(data.get('amount',0))
            if active or not operator or opening<0: raise ValueError('Close the active shift first and enter valid operator/float')
            last=db.execute('SELECT COALESCE(MAX(id),0) FROM journal').fetchone()[0]
            return db.execute('INSERT INTO shifts(operator,opened,opening,initial_journal) VALUES(?,?,?,?)',(operator,datetime.now().isoformat(),opening,last)).lastrowid
        if action=='close':
            if not active: raise ValueError('No open shift')
            if data.get('_own_shift_only') and active['operator']!=data.get('operator'): raise ValueError('Only the operator who opened this shift can close it')
            closing=money(data.get('amount',0))
            if closing<0: raise ValueError('Counted cash cannot be negative')
            expected=active['opening']+db.execute("SELECT COALESCE(SUM(debit-credit),0) FROM journal WHERE account='Cash' AND id>?",(active['initial_journal'],)).fetchone()[0]
            db.execute('UPDATE shifts SET closed=?,closing=?,expected=? WHERE id=?',(datetime.now().isoformat(),closing,expected,active['id']))
            return active['id']
        raise ValueError('Invalid shift action')

def shift_list(db):
    return [dict(r,opening=amount(r['opening']),closing=amount(r['closing']) if r['closing'] is not None else None,expected=amount(r['expected']) if r['expected'] is not None else None,variance=amount(r['closing']-r['expected']) if r['closed'] else None) for r in db.execute('SELECT * FROM shifts ORDER BY id DESC LIMIT 100')]

def operations(db):
    return {'parties':party_accounts(db),'quotes':list_quotes(db),'deliveries':[dict(r) for r in db.execute('SELECT x.*,d.party FROM deliveries x JOIN documents d ON d.id=x.invoice ORDER BY x.id DESC')],'locks':[dict(r) for r in db.execute('SELECT * FROM period_locks ORDER BY through_day DESC')],'shifts':shift_list(db),'reconciliations':[dict(r,statement=amount(r['statement']),ledger=amount(r['ledger']),difference=amount(r['statement']-r['ledger'])) for r in db.execute('SELECT * FROM reconciliations ORDER BY id DESC')]}

def save_reconciliation(db,data):
    day=date.fromisoformat(data['day']).isoformat();account=PAYMENTS.get(data.get('account'))
    statement=money(data['statement']);notes=str(data.get('notes','')).strip()
    if account not in ('Cash','Mobile Money','Bank') or day>today() or not notes: raise ValueError('Enter a valid account, statement date and reference/notes')
    with db:
        db.execute('BEGIN IMMEDIATE')
        book=db.execute('SELECT COALESCE(SUM(j.debit-j.credit),0) FROM journal j JOIN documents d ON d.id=j.doc WHERE j.account=? AND d.day<=?',(account,day)).fetchone()[0]
        return db.execute('INSERT INTO reconciliations(day,account,statement,ledger,notes,created) VALUES(?,?,?,?,?,?)',(day,account,statement,book,notes,datetime.now().isoformat())).lastrowid

def validate_list_prices(db, rows):
    for row in rows:
        item=db.execute('SELECT price,factor FROM items WHERE id=?',(row.get('item'),)).fetchone()
        if not item: raise ValueError('Item not found')
        expected=decimal(item['price'])*(decimal(item['factor']) if row.get('pack') else 1)
        if decimal(row.get('price',0))!=expected or decimal(row.get('discount',0))!=0:
            raise ValueError('Your role may only use catalog prices without discounts')


def record_fiscal_reference(db,doc,fdn,reason):
    """Record a reference received externally, not proof of URA validation."""
    if not isinstance(fdn,str) or not fdn.strip() or len(fdn.strip())>100:
        raise ValueError("Enter the external fiscal document number (maximum 100 characters)")
    if not isinstance(reason,str) or not reason.strip() or len(reason.strip())>500:
        raise ValueError("Enter a reason/source for recording the reference")
    fdn=fdn.strip()
    with db:
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("SELECT kind,fdn FROM documents WHERE id=?",(doc,)).fetchone()
        if not row or row["kind"] not in ("sale","purchase","expense","sale_return","purchase_return"):
            raise ValueError("Document is not eligible for fiscal reference recording")
        old=row["fdn"]
        if old and old!=fdn:raise ValueError("An existing fiscal reference cannot be overwritten automatically; contact your administrator")
        db.execute("UPDATE documents SET fdn=? WHERE id=?",(fdn,doc))
    return {"previous":old,"new":fdn,"reason":reason.strip()}
