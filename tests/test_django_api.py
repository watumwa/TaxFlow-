from datetime import date
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase,override_settings,Client
from rest_framework.test import APIClient
from ledger import today

@override_settings(SESSION_COOKIE_SECURE=False,CSRF_COOKIE_SECURE=False,SECURE_SSL_REDIRECT=False)
class ApiTests(TestCase):
    def setUp(self):
        self.directory=TemporaryDirectory()
        self.patch=patch.dict("os.environ",{"TAXFLOW_DB":str(Path(self.directory.name)/"ledger.sqlite3")})
        self.patch.start()
        self.user=get_user_model().objects.create_user(username="tester",password="TestPassphrase-2026!")
        from taxflow.access import set_role
        set_role(self.user,"owner")
        self.client=APIClient()
    def tearDown(self):
        self.patch.stop();self.directory.cleanup()
    def test_unauthenticated_and_login(self):
        self.assertEqual(self.client.get("/api/items").status_code,403)
        self.assertFalse(self.client.get("/api/session").json()["authenticated"])
        self.assertEqual(self.client.post("/api/login",{"username":"tester","password":"wrong"},format="json").status_code,401)
        self.assertEqual(self.client.post("/api/login",{"username":"tester","password":"TestPassphrase-2026!"},format="json").status_code,200)
        self.assertTrue(self.client.get("/api/session").json()["authenticated"])
        self.assertEqual(self.client.get("/api/items").json(),[])
        self.assertEqual(self.client.post("/api/logout",{},format="json").status_code,200)
        self.assertEqual(self.client.get("/api/items").status_code,403)
    def test_csrf_enforced(self):
        client=Client(enforce_csrf_checks=True)
        client.get("/api/session")
        self.assertEqual(client.post("/api/login",{"username":"tester","password":"TestPassphrase-2026!"},content_type="application/json").status_code,403)
        token=client.cookies["csrftoken"].value
        self.assertEqual(client.post("/api/login",{"username":"tester","password":"TestPassphrase-2026!"},content_type="application/json",HTTP_X_CSRFTOKEN=token).status_code,200)
        self.assertEqual(client.post("/api/transactions",{},content_type="application/json").status_code,403)
    def test_routes_and_exports(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get("/api/items").json(),[])
        self.assertEqual(self.client.get("/api/operations").status_code,200)
        self.assertEqual(self.client.post("/api/transactions",{"kind":"capital","day":today(),"request_id":"one","lines":[{"price":100}]},format="json").status_code,201)
        self.assertEqual(self.client.get("/api/documents").json()[0]["gross"],100)
        for kind in ("tax","profit","balance","stock","trial","ledger","cashflow"):
            for fmt,magic in [("xlsx",b"PK"),("pdf",b"%PDF")]:
                result=self.client.get("/api/export",{"start":today(),"end":today(),"kind":kind,"format":fmt})
                self.assertEqual(result.status_code,200)
                self.assertTrue(b"".join(result.streaming_content).startswith(magic))
    def test_invalid_request(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.post("/api/items",[],format="json").status_code,400)
        self.assertEqual(self.client.get("/api/reports").status_code,400)
    def test_credit_sale_return_api(self):
        self.client.force_login(self.user)
        p=self.client.post("/api/items",{"sku":"C","name":"Cement","unit":"bag","pack":"pallet","factor":50,"price":41300,"category":"standard","reorder":2},format="json")
        self.assertEqual(p.status_code,201);item=p.json()["id"]
        def tx(data):
            r=self.client.post("/api/transactions",dict(day=today(),**data),format="json");self.assertEqual(r.status_code,201,r.content);return r.json()["id"]
        tx(dict(kind="purchase",request_id="buy",lines=[dict(item=item,qty=10,price=35400,eligible=True)]))
        sale=tx(dict(kind="sale",request_id="sale",payment="credit",party="Contractor",lines=[dict(item=item,qty=5,price=41300)]))
        lines=self.client.get(f"/api/documents/{sale}/returnable").json()
        tx(dict(kind="sale_return",request_id="ret",original_doc=sale,reason="Returned unused",lines=[dict(original_line=lines[0]["id"],qty=1)]))
        report=self.client.get("/api/reports",{"start":today(),"end":today()}).json()
        self.assertEqual(report["sales"],140000);self.assertTrue(report["balanced"]);self.assertEqual(report["assets"]["Receivables"],165200)
