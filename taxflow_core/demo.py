"""Fictional, reproducible staging data and an independent accounting acceptance case."""
from datetime import date, timedelta
from decimal import Decimal
from ledger import add_item, post, reports, save_party, returnable, get_items, operations

# Prices are fictional UGX, not current hardware market quotes.
CATALOG = [
 ("CEM-50","Cement 50 kg","bag","pallet",50,35400,41300,100,20),
 ("IRON-28","Iron sheet gauge 28","sheet","bundle",10,35400,47200,100,12),
 ("IRON-30","Iron sheet gauge 30","sheet","bundle",10,23600,33040,100,12),
 ("NAIL-3","Wire nails 3 inch","kg","box",25,5900,8260,120,15),
 ("NAIL-2","Wire nails 2 inch","kg","box",25,4720,7080,120,15),
 ("PAINT-20","Emulsion paint 20 L","tin","carton",4,82600,118000,50,6),
 ("PAINT-4","Gloss paint 4 L","tin","carton",6,35400,47200,60,6),
 ("PVC-25","PVC pipe 25 mm","m","roll",100,2360,3540,250,30),
 ("PVC-50","PVC pipe 50 mm","length","bundle",10,11800,17700,100,10),
 ("PPR-20","PPR pipe 20 mm","length","bundle",10,8260,11800,100,10),
 ("REBAR-12","Steel bar 12 mm","bar","bundle",10,35400,47200,100,12),
 ("REBAR-8","Steel bar 8 mm","bar","bundle",10,17700,23600,100,12),
 ("WIRE-B","Binding wire","kg","coil",25,5900,8260,100,10),
 ("SCREW","Roofing screw","piece","box",500,236,354,1500,200),
 ("TAPE","Thread seal tape","roll","box",10,1180,2360,40,6),
 ("HINGE","Door hinge 4 inch","piece","box",20,4720,7080,4,8),
 ("LOCK","Mortice lock","piece","box",10,23600,35400,3,5),
 ("SEAL","Silicone sealant","tube","carton",12,8260,11800,5,8),
]
CUSTOMERS=("DEMO – Kasubi Builders", "DEMO – Nakawa Contractors", "DEMO – Makindye Renovations")
SUPPLIERS=("DEMO – Steel & Roofing Supply", "DEMO – Cement Distribution", "DEMO – Plumbing Wholesale")

def exact_month(db, start="2026-01-01", end="2026-01-31"):
    """The owner's supplied worked example, with opening cash explicitly posted."""
    item=add_item(db,dict(sku="EX-CEMENT",name="Cement 50 kg",unit="bag",pack="pallet",factor=50,price=41300,category="standard"))
    def tx(kind,day,lines):
        return post(db,dict(kind=kind,day=day,request_id="example-"+kind,lines=lines))
    tx("capital",start,[dict(price=1000000)])
    tx("purchase",start,[dict(item=item,qty=100,price=35400,eligible=True)])
    tx("sale",start,[dict(item=item,qty=80,price=41300)])
    tx("expense",end,[dict(label="Rent and loader wages",price=250000,category="exempt")])
    return reports(db,start,end)

def populate(db, end, accounts):
    """Post through the real ledger engine, never insert fabricated financial totals."""
    start=end.replace(day=1)
    ids=[]
    for sku,name,unit,pack,factor,buy,sell,qty,reorder in CATALOG:
        ids.append(add_item(db,dict(sku=sku,name=name,unit=unit,pack=pack,factor=factor,price=sell,category="standard",reorder=reorder)))
    for role,names in (("customer",CUSTOMERS),("supplier",SUPPLIERS)):
        for name in names:save_party(db,dict(role=role,name=name))
    serial=0
    def tx(day,kind,role,lines,**kwargs):
        nonlocal serial
        serial+=1
        user=accounts[role]
        return post(db,dict(day=day.isoformat(),kind=kind,request_id=f"DEMO-{serial:04}",lines=lines,_actor_id=user.pk,_actor_name=user.username,**kwargs))
    tx(start,"capital","owner",[dict(price=5000000)])
    tx(start,"capital","owner",[dict(price=50000000)],payment="bank")
    for i,supplier in enumerate(SUPPLIERS):
        tx(start,"purchase","procurement",[dict(item=ids[j],qty=CATALOG[j][7],price=CATALOG[j][5],eligible=True) for j in range(i,len(ids),3)],party=supplier,payment="credit" if i==0 else "bank",**({"due_day":(start+timedelta(days=14)).isoformat()} if i==0 else {}))
    tx(start,"expense","accountant",[dict(label="Monthly shop rent – demo",price=950000,category="exempt"),dict(label="Loader wages – demo",price=300000,category="exempt")])
    credit=[]
    for day_no in range(1,end.day+1):
        day=start+timedelta(days=day_no-1)
        if day_no in (8,15,22,29):
            tx(day,"purchase","procurement",[dict(item=ids[j],qty=30 if j!=13 else 500,price=CATALOG[j][5],eligible=True) for j in range(15)],party=SUPPLIERS[1],payment="bank")
            tx(day,"expense","accountant",[dict(label="Transport – demo",price=85000,category="exempt")])
        for n in range(4):
            i=(day_no*3+n*4)%15
            j=(i+5)%15
            lines=[dict(item=ids[i],qty=2,price=CATALOG[i][6]),dict(item=ids[j],qty=1,price=CATALOG[j][6])]
            if i==13 and day_no<=7:lines[0].update(qty=1,pack=True,price=CATALOG[i][6]*CATALOG[i][4])
            # Save pack sales for items with enough stock; smaller quantities thereafter.
            if i==13 and day_no<=7:
                available=Decimal(next(x["qty"] for x in get_items(db) if x["id"]==ids[i]))
                if available<500:lines[0].update(qty=10,pack=False,price=CATALOG[i][6])
            payment=("cash","mobile","bank","credit")[n]
            kwargs={}
            if payment=="credit":
                kwargs=dict(party=CUSTOMERS[day_no%3],due_day=(day+timedelta(days=7)).isoformat(),delivery_destination="DEMO construction site")
            doc=tx(day,"sale","cashier",lines,payment=payment,**kwargs)
            if payment=="credit":credit.append((doc,kwargs["party"]))
            if day_no==3 and n==0:
                original=returnable(db,doc)[0]
                tx(day,"sale_return","owner",[dict(original_line=original["id"],qty=1)],original_doc=doc,reason="Demo customer returned unused goods")
        if day_no%5==0 and credit:
            invoice,party=credit.pop(0)
            tx(day,"customer_payment","cashier",[dict(price=1000)],party=party,invoice=invoice,payment="mobile")
        if day_no==10:
            tx(day,"supplier_payment","accountant",[dict(price=1000000)],party=SUPPLIERS[0],payment="bank")
        if day_no%7==0:
            tx(day,"wastage","storekeeper",[dict(item=ids[0],qty=1)],reason="Demo damaged cement bag")
    report=reports(db,start.isoformat(),end.isoformat())
    if not report["balanced"]:raise ValueError("Demo ledger is unbalanced")
    if any(Decimal(x["qty"])<0 for x in get_items(db)):raise ValueError("Negative stock")
    return {"start":start.isoformat(),"end":end.isoformat(),"items":len(ids),"documents":serial,"sales":report["sales"],"profit":report["profit"],"vat_balance":report["vat_balance"],"stock":report["stock"],"assets":report["total_assets"],"liabilities_equity":report["total_liabilities_equity"],"balanced":report["balanced"],"low_stock":sum(x["low_stock"] for x in get_items(db)),"credit_customers":sum(x["outstanding"]>0 for x in operations(db)["parties"] if x["role"]=="customer")}
