"""TaxFlow transactional ledger. Monetary values are integer hundredths of UGX."""
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from datetime import date, datetime
import sqlite3
import os

ACCOUNTS = {'Cash':'asset','Mobile Money':'asset','Bank':'asset','Receivables':'asset','Inventory':'asset','Input VAT':'asset','Output VAT':'liability','Payables':'liability','Capital':'equity','Sales':'revenue','COGS':'expense','Operating Expenses':'expense','Wastage':'expense'}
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
'''

def connect(path=None):
    db=sqlite3.connect(path or os.environ.get('TAXFLOW_DB','taxflow.sqlite3'),timeout=20)
    db.row_factory=sqlite3.Row; db.execute('PRAGMA foreign_keys=ON'); db.executescript(SCHEMA); return db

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
    kind=data.get('kind'); payment=data.get('payment','cash'); party=str(data.get('party','')).strip(); request_id=str(data.get('request_id','')).strip(); day=date.fromisoformat(data.get('day',date.today().isoformat())).isoformat()
    if kind not in {'sale','purchase','expense','capital','wastage','customer_payment','supplier_payment'} or payment not in PAYMENTS or not request_id: raise ValueError('Invalid transaction')
    if day>date.today().isoformat(): raise ValueError('Future-dated transactions are not allowed')
    if payment=='credit' and (kind not in {'sale','purchase','expense'} or not party): raise ValueError('Credit transactions require a named party')
    if kind in {'customer_payment','supplier_payment'} and not party: raise ValueError('Settlement requires a named party')
    rows=data.get('lines',[])
    if not isinstance(rows,list) or not rows or len(rows)>200: raise ValueError('Provide 1–200 lines')
    db.execute('BEGIN IMMEDIATE')
    try:
        existing=db.execute('SELECT id FROM documents WHERE request_id=?',(request_id,)).fetchone()
        if existing: db.commit(); return existing['id']
        latest=db.execute('SELECT MAX(day) FROM documents').fetchone()[0]
        if latest and day<latest: raise ValueError('Backdated posting is disabled to preserve historical weighted-average costs')
        doc=db.execute('INSERT INTO documents(day,kind,party,payment,reference,fdn,created,request_id) VALUES(?,?,?,?,?,?,?,?)',(day,kind,party,payment,str(data.get('reference','')),str(data.get('fdn','')),datetime.now().isoformat(),request_id)).lastrowid
        def journal(line,entries):
            if sum(v for _,v in entries)!=0: raise ArithmeticError('Unbalanced journal')
            db.executemany('INSERT INTO journal(doc,line,account,debit,credit) VALUES(?,?,?,?,?)',[(doc,line,a,max(v,0),max(-v,0)) for a,v in entries if v])
        for r in rows:
            item=None; cost=0; eligible=False; category='exempt'; qty=decimal(r.get('qty',1)); price=decimal(r.get('price',0)); unit='unit'; label=str(r.get('label','')).strip(); inclusive=bool(r.get('inclusive',True))
            if qty<=0: raise ValueError('Quantity must be positive')
            if kind in {'sale','purchase','wastage'}:
                item=db.execute('SELECT * FROM items WHERE id=?',(r.get('item'),)).fetchone()
                if not item: raise ValueError('Item not found')
                label=item['name']; category=item['category']; unit=item['pack'] if r.get('pack') else item['unit']; base_qty=qty*(decimal(item['factor']) if r.get('pack') else 1); old_qty=decimal(item['qty']); old_value=item['value']
                if kind in {'sale','wastage'}:
                    if base_qty>old_qty: raise ValueError(f'Insufficient stock: {label}')
                    cost=old_value if base_qty==old_qty else rounding(Decimal(old_value)*base_qty/old_qty)
                    db.execute('UPDATE items SET qty=?,value=? WHERE id=?',(str(old_qty-base_qty),old_value-cost,item['id']))
                if kind=='wastage': net=vat=0; gross=0; category='exempt'; entries=[('Wastage',cost),('Inventory',-cost)]
                else:
                    net,vat,gross=split(price,qty,category,inclusive)
                    if kind=='sale': entries=[(PAYMENTS[payment],gross),('Sales',-net),('Output VAT',-vat),('COGS',cost),('Inventory',-cost)]
                    else:
                        eligible=bool(r.get('eligible',False)); cost=net if eligible else gross
                        db.execute('UPDATE items SET qty=?,value=? WHERE id=?',(str(old_qty+base_qty),old_value+cost,item['id']))
                        entries=[('Inventory',cost),('Input VAT',vat if eligible else 0),('Payables' if payment=='credit' else PAYMENTS[payment],-gross)]
            elif kind=='expense':
                if not label: raise ValueError('Expense description required')
                category=r.get('category','exempt'); net,vat,gross=split(price,qty,category,inclusive); eligible=bool(r.get('eligible',False)); entries=[('Operating Expenses',net if eligible else gross),('Input VAT',vat if eligible else 0),('Payables' if payment=='credit' else PAYMENTS[payment],-gross)]
            else:
                net,vat,gross=split(price,qty,'exempt',True); label=label or kind.replace('_',' ').title(); account=PAYMENTS[payment]
                if kind=='capital': entries=[(account,gross),('Capital',-gross)]
                else:
                    target='Receivables' if kind=='customer_payment' else 'Payables'; sign=1 if target=='Receivables' else -1
                    balance=db.execute('SELECT COALESCE(SUM(j.debit-j.credit),0) FROM journal j JOIN documents d ON d.id=j.doc WHERE j.account=? AND d.party=?',(target,party)).fetchone()[0]*sign
                    if gross>balance: raise ValueError('Payment exceeds party outstanding balance')
                    entries=[(account,gross*sign),(target,-gross*sign)]
            line=db.execute('INSERT INTO lines(doc,item,label,category,quantity,unit,price,inclusive,net,vat,gross,eligible,cost) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(doc,item['id'] if item else None,label,category,str(qty),unit,str(price),int(inclusive),net,vat,gross,int(eligible),cost)).lastrowid
            journal(line,entries)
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
    revenue=-p('Sales'); cogs=p('COGS'); expenses=p('Operating Expenses')+p('Wastage'); profit=revenue-cogs-expenses
    output=-p('Output VAT'); input_vat=p('Input VAT'); vat_net=-c('Output VAT')-c('Input VAT')
    assets={a:c(a) for a in ['Cash','Mobile Money','Bank','Receivables','Inventory']}; assets['VAT credit']=max(-vat_net,0)
    liabilities={'Payables':-c('Payables'),'VAT payable':max(vat_net,0)}
    equity={'Capital':-c('Capital'),'Accumulated profit':-c('Sales')-c('COGS')-c('Operating Expenses')-c('Wastage')}
    a=sum(assets.values()); l=sum(liabilities.values()); e=sum(equity.values())
    rows=[]
    for row in db.execute("SELECT l.*,d.day,d.kind,d.party,d.reference,d.fdn,d.created,d.payment FROM lines l JOIN documents d ON d.id=l.doc WHERE d.day BETWEEN ? AND ? AND d.kind IN ('sale','purchase','expense') ORDER BY d.day DESC,l.id DESC",(start,end)):
        r=dict(row)
        for k in ['net','vat','gross','cost']: r[k]=amount(r[k])
        r['journal']=[{'account':j['account'],'debit':amount(j['debit']),'credit':amount(j['credit'])} for j in db.execute('SELECT account,debit,credit FROM journal WHERE line=?',(r['id'],))]; rows.append(r)
    convert=lambda d:{k:amount(v) for k,v in d.items()}
    return {'sales':amount(revenue),'cogs':amount(cogs),'gross_profit':amount(revenue-cogs),'expenses':amount(expenses),'profit':amount(profit),'output_vat':amount(output),'input_vat':amount(input_vat),'vat_net':amount(output-input_vat),'stock':amount(c('Inventory')),'assets':convert(assets),'liabilities':convert(liabilities),'equity':convert(equity),'total_assets':amount(a),'total_liabilities_equity':amount(l+e),'balanced':a==l+e,'tax_rows':rows,'wastage':amount(p('Wastage'))}
