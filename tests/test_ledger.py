import unittest, uuid, tempfile, os
from datetime import date
from ledger import connect, add_item, post, reports, get_items, split

DAY=date.today().isoformat()
class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.db=connect(':memory:')
        self.item=add_item(self.db,dict(sku='CEMENT',name='Cement',unit='bag',pack='pallet',factor=100,price=41300,category='standard',reorder=10))
    def tearDown(self): self.db.close()
    def tx(self,kind,lines,payment='cash',party='',**extra):
        return post(self.db,dict(kind=kind,lines=lines,payment=payment,party=party,day=DAY,request_id=str(uuid.uuid4()),**extra))
    def buy(self,qty=100,price=35400):
        return self.tx('purchase',[dict(item=self.item,qty=qty,price=price,eligible=True)])
    def test_example(self):
        self.tx('capital',[dict(price=1000000)])
        self.buy()
        self.tx('sale',[dict(item=self.item,qty=80,price=41300)])
        self.tx('expense',[dict(label='Rent & loader wages',price=250000)])
        r=reports(self.db,DAY,DAY)
        for k,v in dict(sales=2800000,cogs=2400000,profit=150000,vat_net=-36000,stock=600000,total_assets=1150000,total_liabilities_equity=1150000).items(): self.assertEqual(r[k],v,k)
        self.assertEqual(r['assets']['Cash'],514000); self.assertTrue(r['balanced'])
    def test_pack_wac(self):
        self.tx('purchase',[dict(item=self.item,qty=1,pack=True,price=3540000,eligible=True)])
        self.buy(100,47200)
        self.assertEqual(get_items(self.db)[0]['wac'],35000)
        self.tx('sale',[dict(item=self.item,qty=100,price=50000)])
        self.assertEqual(reports(self.db,DAY,DAY)['cogs'],3500000)
    def test_rollback(self):
        self.buy(2)
        with self.assertRaises(ValueError): self.tx('sale',[dict(item=self.item,qty=1,price=40000),dict(item=self.item,qty=3,price=40000)])
        self.assertEqual(get_items(self.db)[0]['qty'],'2')
        self.assertEqual(reports(self.db,DAY,DAY)['sales'],0)
    def test_credit_and_settle(self):
        self.tx('purchase',[dict(item=self.item,qty=1,price=35400,eligible=True)],'credit','Supplier')
        self.tx('sale',[dict(item=self.item,qty=1,price=41300)],'credit','Contractor')
        self.tx('customer_payment',[dict(price=10000)],party='Contractor')
        self.tx('supplier_payment',[dict(price=20000)],party='Supplier')
        r=reports(self.db,DAY,DAY)
        self.assertEqual(r['assets']['Receivables'],31300);self.assertEqual(r['liabilities']['Payables'],15400);self.assertTrue(r['balanced'])
        with self.assertRaises(ValueError): self.tx('customer_payment',[dict(price=40000)],party='Contractor')
    def test_ineligible_vat(self):
        self.tx('purchase',[dict(item=self.item,qty=1,price=35400)])
        r=reports(self.db,DAY,DAY); self.assertEqual(r['input_vat'],0);self.assertEqual(r['stock'],35400)
    def test_idempotent(self):
        data=dict(kind='capital',lines=[dict(price=100)],day=DAY,request_id='unique')
        self.assertEqual(post(self.db,data),post(self.db,data));self.assertEqual(reports(self.db,DAY,DAY)['assets']['Cash'],100)
    def test_rounding(self):
        self.assertEqual(split('41300',80,'standard',True),(280000000,50400000,330400000))
        self.assertEqual(split('100',1,'standard',False),(10000,1800,11800))
        self.assertEqual(split('100',1,'exempt',True),(10000,0,10000))
    def test_wastage(self):
        self.buy(2);self.tx('wastage',[dict(item=self.item,qty=1)])
        r=reports(self.db,DAY,DAY);self.assertEqual(r['wastage'],30000);self.assertEqual(r['stock'],30000);self.assertTrue(r['balanced'])

class ApiTests(unittest.TestCase):
    def test_routes_and_exports(self):
        from fastapi.testclient import TestClient
        from main import app
        with tempfile.TemporaryDirectory() as d:
            old=os.environ.get('TAXFLOW_DB');os.environ['TAXFLOW_DB']=os.path.join(d,'test.sqlite3')
            try:
                client=TestClient(app);self.assertEqual(client.get('/').status_code,200)
                self.assertEqual(client.get('/api/items').json(),[])
                self.assertEqual(client.post('/api/transactions',json=dict(kind='capital',day=DAY,request_id='one',lines=[dict(price=100)])).status_code,201)
                for kind in ('tax','profit','balance','stock','trial','ledger','cashflow'):
                    for fmt,magic in [('xlsx',b'PK'),('pdf',b'%PDF')]:
                        result=client.get('/api/export',params=dict(start=DAY,end=DAY,kind=kind,format=fmt))
                        self.assertEqual(result.status_code,200);self.assertTrue(result.content.startswith(magic))
            finally:
                if old is None: os.environ.pop('TAXFLOW_DB',None)
                else: os.environ['TAXFLOW_DB']=old

if __name__=='__main__':unittest.main()
