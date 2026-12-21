from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
from io import BytesIO
import sqlite3
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from openpyxl import Workbook
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors
from ledger import connect, get_items, add_item, post, reports, operations, save_party, close_period, returnable, create_quote, update_delivery, shift_action, save_reconciliation

BASE=Path(__file__).parent
app=FastAPI(title='TaxFlow')
app.mount('/static',StaticFiles(directory=BASE/'static'),name='static')

@app.get('/')
def home(): return FileResponse(BASE/'static'/'index.html')

def handle(fn):
    try:
        with closing(connect()) as db: return fn(db)
    except (ValueError, TypeError, KeyError, sqlite3.IntegrityError) as e:
        raise HTTPException(400,str(e)) from e

@app.get('/api/items')
def items(): return handle(get_items)

@app.post('/api/items',status_code=201)
def create_item(data:dict): return handle(lambda db:{'id':add_item(db,data)})

@app.post('/api/transactions',status_code=201)
def transaction(data:dict): return handle(lambda db:{'id':post(db,data)})

@app.get('/api/reports')
def report(start:str,end:str): return handle(lambda db:reports(db,start,end))

@app.get('/api/operations')
def business_operations(): return handle(operations)

@app.post('/api/parties',status_code=201)
def parties(data:dict): return handle(lambda db:{'id':save_party(db,data)})

@app.get('/api/documents/{doc}/returnable')
def return_lines(doc:int): return handle(lambda db:returnable(db,doc))

@app.post('/api/quotes',status_code=201)
def quotes(data:dict): return handle(lambda db:{'id':create_quote(db,data)})

@app.post('/api/deliveries')
def deliveries(data:dict): return handle(lambda db:{'success':update_delivery(db,data)})

@app.post('/api/periods')
def periods(data:dict): return handle(lambda db:{'through_day':close_period(db,data)})

@app.post('/api/shifts')
def shifts(data:dict): return handle(lambda db:{'id':shift_action(db,data)})

@app.post('/api/reconciliations')
def reconcile(data:dict): return handle(lambda db:{'id':save_reconciliation(db,data)})

@app.get('/api/documents')
def documents():
    return handle(lambda db:[dict(r) for r in db.execute('SELECT d.*,SUM(l.gross)/100.0 AS gross FROM documents d JOIN lines l ON l.doc=d.id GROUP BY d.id ORDER BY d.id DESC LIMIT 200')])

def report_rows(r,kind):
    if kind=='tax':
        return [['Date','Document','FDN','Type','Item','Category','Net UGX','VAT UGX','Gross UGX','Input eligible']]+[[x['day'],x['doc'],x['fdn'],x['kind'],x['label'],x['category'],x['net'],x['vat'],x['gross'],'Yes' if x['eligible'] else 'No'] for x in r['tax_rows']]+[['Output VAT',r['output_vat']],['Eligible input VAT',r['input_vat']],['Period net VAT',r['vat_net']]]
    if kind=='profit':
        return [['Account','UGX'],['Net sales',r['sales']],['COGS',r['cogs']],['Gross profit',r['gross_profit']],['Operating expenses & wastage',r['expenses']],['Net profit / loss',r['profit']]]
    if kind=='balance':
        return [['Account','UGX'],['Assets','']]+list(map(list,r['assets'].items()))+[['Total assets',r['total_assets']],['Liabilities','']]+list(map(list,r['liabilities'].items()))+[['Equity','']]+list(map(list,r['equity'].items()))+[['Total liabilities and equity',r['total_liabilities_equity']],['Balanced','Yes' if r['balanced'] else 'No']]
    if kind=='stock':
        return [['Metric','UGX'],['Stock value as of end date',r['stock']],['Wastage during period',r['wastage']]]
    if kind=='trial':
        return [['Account','Type','Opening net','Period debit','Period credit','Closing debit','Closing credit']]+[[x[k] for k in ('account','category','opening','debit','credit','closing_debit','closing_credit')] for x in r['trial_balance']]
    if kind=='ledger':
        return [['Date','Document','Type','Account','Party','Debit','Credit']]+[[x[k] for k in ('day','doc','kind','account','party','debit','credit')] for x in r['general_ledger']]
    if kind=='cashflow':
        return [['Cash flow','UGX']]+list(map(list,r['cash_flow'].items()))+[['Movement by transaction type','']]+list(map(list,r['cash_movements'].items()))
    raise HTTPException(400,'Unknown report')

@app.get('/api/export')
def export(start:str,end:str,kind:str,format:str):
    r=report(start,end); rows=report_rows(r,kind); output=BytesIO()
    if format=='xlsx':
        wb=Workbook(); ws=wb.active; ws.title=kind.title(); ws.append([f'TaxFlow — {kind.title()}']); ws.append([start,end]); 
        for row in rows: ws.append(row)
        from openpyxl.styles import Font
        for c in ws[3]: c.font=Font(bold=True,color='0F172A')
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width=min(45,max(14,max(len(str(c.value or '')) for c in col)+2))
            for c in col:
                if isinstance(c.value,(float,int)): c.number_format='#,##0.00'
                if isinstance(c.value,str) and c.value.startswith(('=','+','-','@')): c.data_type='s'
        wb.save(output); mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    elif format=='pdf':
        from reportlab.lib.pagesizes import A4,landscape
        from xml.sax.saxutils import escape
        styles=getSampleStyleSheet(); width=max(map(len,rows)); padded=[row+['']*(width-len(row)) for row in rows]
        cells=[[Paragraph(escape(f'{v:,.2f}' if isinstance(v,(int,float)) else str(v)),styles['BodyText']) for v in row] for row in padded]
        table=Table(cells,repeatRows=1); table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#E2E8F0')),('VALIGN',(0,0),(-1,-1),'TOP'),('LINEBELOW',(0,0),(-1,-1),.4,colors.HexColor('#CBD5E1'))]))
        SimpleDocTemplate(output,pagesize=landscape(A4) if width>4 else A4,leftMargin=28,rightMargin=28).build([Paragraph(f'TaxFlow — {kind.title()}',styles['Title']),Paragraph(f'{start} to {end}',styles['Normal']),Spacer(1,12),table]); mime='application/pdf'
    else: raise HTTPException(400,'Unknown export format')
    output.seek(0); return StreamingResponse(output,media_type=mime,headers={'Content-Disposition':f'attachment; filename="TaxFlow-{kind}-{end}.{format}"'})
