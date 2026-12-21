import unittest,uuid
from datetime import date,timedelta
from ledger import (connect,add_item,post,reports,get_items,party_accounts,create_quote,operations,
                    shift_action,close_period,returnable,update_delivery,today,save_reconciliation)

class OperationsTests(unittest.TestCase):
    def setUp(self):
        self.db=connect(':memory:')
        self.item=add_item(self.db,dict(sku='P',name='Pipe',unit='m',pack='roll',factor=100,price=1180,category='standard',reorder=10))
    def tearDown(self): self.db.close()
    def tx(self,kind,lines,payment='cash',party='',**extra):
        return post(self.db,dict(kind=kind,lines=lines,payment=payment,party=party,day=today(),request_id=str(uuid.uuid4()),**extra))
    def buy(self,qty=100,price=1180,**extra): return self.tx('purchase',[dict(item=self.item,qty=qty,price=price,eligible=True)],**extra)
    def sale(self,qty=10,price=2360,**extra): return self.tx('sale',[dict(item=self.item,qty=qty,price=price)],**extra)
    def ret(self,doc,qty,kind='sale_return',**extra):
        lid=returnable(self.db,doc)[0]['id']
        return self.tx(kind,[dict(original_line=lid,qty=qty)],original_doc=doc,reason='Customer requested return',**extra)
    def report(self): return reports(self.db,today(),today())
    def test_discount(self):
        self.buy();self.tx('sale',[dict(item=self.item,qty=10,price=2360,discount=10)])
        r=self.report();self.assertEqual(r['sales'],18000);self.assertEqual(r['output_vat'],3240);self.assertEqual(r['cogs'],10000);self.assertTrue(r['balanced'])
    def test_sale_return_original_tax_and_cost(self):
        self.buy();sale=self.sale();self.buy(100,2360);self.ret(sale,3);self.ret(sale,7)
        r=self.report();self.assertEqual(r['sales'],0);self.assertEqual(r['output_vat'],0);self.assertEqual(r['cogs'],0);self.assertEqual(r['stock'],300000);self.assertTrue(r['balanced'])
        with self.assertRaises(ValueError): self.ret(sale,1)
    def test_purchase_return_wac_variance(self):
        orig=self.buy(10);self.buy(10,2360);self.ret(orig,5,'purchase_return')
        r=self.report();self.assertEqual(r['stock'],22500);self.assertEqual(r['input_vat'],4500);self.assertEqual(r['expenses'],2500);self.assertTrue(r['balanced'])
    def test_partial_credit_return(self):
        self.buy();sale=self.sale(payment='credit',party='Builder')
        self.tx('customer_payment',[dict(price=15000)],party='Builder',invoice=sale)
        self.ret(sale,5)
        p=next(p for p in party_accounts(self.db) if p['name']=='Builder')
        self.assertEqual(p['outstanding'],0);self.assertEqual(self.report()['assets']['Receivables'],0);self.assertTrue(self.report()['balanced'])
        self.assertEqual(self.report()['sales'],10000)
    def test_payment_allocation_and_overpayment(self):
        self.buy();a=self.sale(payment='credit',party='Builder'); b=self.sale(payment='credit',party='Builder')
        self.tx('customer_payment',[dict(price=10000)],party='Builder',invoice=b)
        p=next(p for p in party_accounts(self.db) if p['name']=='Builder')
        self.assertEqual([x['outstanding'] for x in p['invoices']],[23600,13600])
        with self.assertRaises(ValueError): self.tx('customer_payment',[dict(price=14000)],party='Builder',invoice=b)
        self.assertEqual(self.report()['assets']['Receivables'],37200)
    def test_quote_conversion_delivery(self):
        self.buy()
        q=create_quote(self.db,dict(party='Contractor',valid_until=today(),lines=[dict(item=self.item,qty=2,price=2360,discount=10)]))
        self.assertEqual(self.report()['sales'],0)
        doc=self.tx('sale',[dict(item=self.item,qty=99,price=1)],quote_id=q,delivery_destination='Site A')
        self.assertEqual(self.report()['sales'],3600)
        self.assertEqual(operations(self.db)['quotes'][0]['converted'],doc)
        delivery=operations(self.db)['deliveries'][0]
        with self.assertRaises(ValueError):update_delivery(self.db,dict(id=delivery['id'],status='delivered'))
        update_delivery(self.db,dict(id=delivery['id'],status='dispatched'));update_delivery(self.db,dict(id=delivery['id'],status='delivered'))
        self.assertEqual(operations(self.db)['deliveries'][0]['status'],'delivered')
        with self.assertRaises(ValueError):self.tx('sale',[dict(item=self.item,qty=1,price=2360)],quote_id=q)
    def test_vat_payment_and_trial_balance(self):
        self.buy(10);self.sale(10)
        self.tx('vat_payment',[dict(price=1800)])
        r=self.report();self.assertEqual(r['output_vat'],3600);self.assertEqual(r['input_vat'],1800);self.assertEqual(r['vat_balance'],0);self.assertEqual(r['vat_payments'],1800)
        self.assertAlmostEqual(sum(a['closing_debit'] for a in r['trial_balance']),sum(a['closing_credit'] for a in r['trial_balance']))
        self.assertTrue(r['balanced'])
    def test_shift_drawings_transfer_and_cashflow(self):
        shift_action(self.db,dict(action='open',operator='Cashier',amount=100))
        self.tx('capital',[dict(price=1000)]);self.tx('drawings',[dict(price=100)]);self.tx('transfer',[dict(price=200)],destination='bank')
        shift_action(self.db,dict(action='close',amount=800))
        self.assertEqual(operations(self.db)['shifts'][0]['variance'],0)
        self.assertEqual(self.report()['cash_flow']['Closing cash'],900);self.assertTrue(self.report()['balanced'])
    def test_lock(self):
        past=(date.today()-timedelta(days=1)).isoformat()
        close_period(self.db,dict(through_day=past,reason='Reviewed'))
        with self.assertRaises(ValueError):post(self.db,dict(kind='capital',day=past,request_id='locked',lines=[dict(price=10)]))
    def test_opening_stock_and_reconciliation(self):
        self.tx('opening_stock',[dict(item=self.item,qty=10,price=100)],reason='Opening stock')
        r=self.report();self.assertEqual(r['stock'],1000);self.assertEqual(r['profit'],0);self.assertEqual(r['equity']['Capital'],1000)
        self.tx('capital',[dict(price=200)],payment='bank')
        save_reconciliation(self.db,dict(day=today(),account='bank',statement=250,notes='Bank statement'))
        self.assertEqual(operations(self.db)['reconciliations'][0]['difference'],50)
        self.assertTrue(self.report()['balanced'])
    def test_stock_gain(self):
        self.tx('stock_gain',[dict(item=self.item,qty=10,price=100)],reason='Count correction')
        r=self.report();self.assertEqual(r['stock'],1000);self.assertEqual(r['profit'],1000);self.assertTrue(r['balanced'])

if __name__=='__main__':unittest.main()
