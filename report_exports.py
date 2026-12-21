"""Shared report exports for Django API."""
from io import BytesIO
from openpyxl import Workbook
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors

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
    raise ValueError('Unknown report')

def export_report(r,start:str,end:str,kind:str,format:str):
    rows=report_rows(r,kind); output=BytesIO()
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
    else: raise ValueError('Unknown export format')
    output.seek(0); return output,mime,f'TaxFlow-{kind}-{end}.{format}'
