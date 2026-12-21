from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from taxflow.access import set_role
from taxflow_core.models import AuditEvent
from ledger import today

PASSWORD = "Secure-Test-Passphrase-2026!"

@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class RoleSecurityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.root = User.objects.create_superuser("root", password=PASSWORD)
        cls.staff = {}
        for role in ("owner", "cashier", "accountant", "tax_officer", "storekeeper", "procurement", "auditor", "administrator"):
            user = User.objects.create_user(role, password=PASSWORD)
            set_role(user, role)
            cls.staff[role] = user
        cls.unassigned = User.objects.create_user("unassigned", password=PASSWORD)

    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        env = patch.dict("os.environ", {"TAXFLOW_DB": str(Path(self.directory.name)/"ledger.sqlite3")})
        env.start()
        self.addCleanup(env.stop)
        self.client = APIClient()
        self.client.force_login(self.root)
        item = self.client.post("/api/items", dict(sku="C", name="Cement", unit="bag", pack="pallet", factor=50, price=41300, category="standard", reorder=2), format="json")
        self.assertEqual(item.status_code, 201, item.content)
        self.item = item.json()["id"]
        self.buy = self.tx("purchase", "buy", [dict(item=self.item, qty=100, price=35400, eligible=True)]).json()["id"]
        self.sale = self.tx("sale", "sold", [dict(item=self.item, qty=10, price=41300)]).json()["id"]
        self.range = dict(start=today(), end=today())

    def login(self, role):
        self.client.force_login(self.staff[role])

    def tx(self, kind, req, lines, **extra):
        return self.client.post("/api/transactions", dict(day=today(), kind=kind, request_id=req, lines=lines, **extra), format="json")

    def test_cashier_restricted_and_attributed(self):
        self.login("cashier")
        item = self.client.get("/api/items").json()[0]
        self.assertFalse({"value", "wac", "stock_value"} & item.keys())
        for path in ("/api/reports", "/api/tax-report", "/api/users", "/api/audit", "/api/export", f"/api/documents/{self.sale}/returnable"):
            self.assertEqual(self.client.get(path, self.range).status_code, 403, path)
        self.assertEqual(self.client.post("/api/items", {}, format="json").status_code, 403)
        self.assertEqual(self.tx("purchase", "forbidden", [dict(item=self.item, qty=1, price=1)]).status_code, 403)
        self.assertEqual(self.tx("sale", "cheap", [dict(item=self.item, qty=1, price=1)]).status_code, 400)
        self.assertEqual(self.tx("sale", "discount", [dict(item=self.item, qty=1, price=41300, discount=5)]).status_code, 400)
        self.assertEqual(self.client.post("/api/quotes", dict(party="Buyer", lines=[dict(item=self.item, qty=1, price=1)]), format="json").status_code, 400)
        result = self.tx("sale", "valid", [dict(item=self.item, qty=1, price=41300)], _actor_name="spoof", _actor_id=self.root.pk)
        self.assertEqual(result.status_code, 201, result.content)
        docs = self.client.get("/api/documents").json()
        self.assertTrue(all(d["kind"] == "sale" for d in docs))
        self.assertEqual(docs[0]["actor_name"], "cashier")
        self.assertEqual(docs[0]["actor_id"], self.staff["cashier"].pk)
        self.assertNotIn("request_id", docs[0])
        self.assertEqual(self.tx("sale", "sold", [dict(item=self.item, qty=1, price=41300)]).status_code, 400)
        self.assertTrue(AuditEvent.objects.filter(actor=self.staff["cashier"], action="access.denied").exists())

    def test_shift_operator_is_authenticated(self):
        self.login("cashier")
        self.assertEqual(self.client.post("/api/shifts", dict(action="open", operator="spoof", amount=0), format="json").status_code, 200)
        self.assertEqual(self.client.get("/api/operations").json()["shifts"][0]["operator"], "cashier")
        other = get_user_model().objects.create_user("other", password=PASSWORD)
        set_role(other, "cashier")
        self.client.force_login(other)
        self.assertEqual(self.client.get("/api/operations").json()["shifts"], [])
        self.assertEqual(self.client.post("/api/shifts", dict(action="close", operator="cashier", amount=0), format="json").status_code, 400)

    def test_tax_only_and_auditor(self):
        self.login("tax_officer")
        r = self.client.get("/api/tax-report", self.range)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse({"sales", "profit", "cogs", "assets"} & r.json().keys())
        for row in r.json()["tax_rows"]:
            self.assertNotIn("cost", row)
            self.assertTrue(all(j["account"] in ("Input VAT","Output VAT") for j in row["journal"]))
        self.assertEqual(self.client.get("/api/export", dict(**self.range, kind="tax", format="xlsx")).status_code, 200)
        self.assertEqual(self.client.get("/api/export", dict(**self.range, kind="profit", format="xlsx")).status_code, 403)
        self.assertEqual(self.client.get("/api/documents").status_code, 403)
        self.login("auditor")
        self.assertTrue(self.client.get("/api/reports", self.range).json()["balanced"])
        self.assertEqual(self.tx("sale", "audit", [dict(item=self.item, qty=1, price=41300)]).status_code, 403)
        self.assertEqual(self.client.get("/api/audit").status_code, 200)

    def test_store_and_procurement_permissions(self):
        self.login("storekeeper")
        self.assertNotIn("wac", self.client.get("/api/items").json()[0])
        self.assertEqual(self.client.get("/api/reports", self.range).status_code, 403)
        self.assertEqual(self.tx("wastage", "no-reason", [dict(item=self.item, qty=1)]).status_code, 400)
        self.assertEqual(self.tx("wastage", "waste", [dict(item=self.item, qty=1)], reason="Broken bag").status_code, 201)
        self.assertEqual([d["kind"] for d in self.client.get("/api/documents").json()], ["wastage"])
        self.login("procurement")
        self.assertIn("wac", self.client.get("/api/items").json()[0])
        self.assertEqual(self.client.post("/api/items", {}, format="json").status_code, 403)
        self.assertEqual(self.client.get("/api/documents").json()[0]["kind"], "purchase")
        self.assertEqual(self.tx("sale", "no-sale", [dict(item=self.item, qty=1, price=41300)]).status_code, 403)

    def test_user_admin_lifecycle(self):
        self.login("administrator")
        self.assertEqual(self.client.post("/api/users", dict(username="new", role="administrator", password=PASSWORD), format="json").status_code, 403)
        self.assertEqual(self.client.post(f"/api/users/{self.root.pk}", dict(active=False), format="json").status_code, 403)
        self.assertEqual(self.client.post("/api/users", dict(username="new", role="cashier", password="short"), format="json").status_code, 400)
        result = self.client.post("/api/users", dict(username="new", role="cashier", password=PASSWORD), format="json")
        self.assertEqual(result.status_code, 201, result.content)
        new = get_user_model().objects.get(username="new")
        self.assertTrue(new.check_password(PASSWORD))
        url = f"/api/users/{new.pk}"
        client2 = APIClient()
        client2.force_login(new)
        self.assertEqual(client2.get("/api/items").status_code, 200)
        self.assertEqual(self.client.post(url, dict(role="tax_officer"), format="json").status_code, 200)
        self.assertEqual(client2.get("/api/items").status_code, 403)
        self.assertEqual(client2.get("/api/tax-report", self.range).status_code, 200)
        off = self.client.post(url, dict(active=False), format="json")
        self.assertEqual(off.status_code, 200)
        self.assertEqual(off.json()["role"], "tax_officer")
        self.assertEqual(client2.get("/api/tax-report", self.range).status_code, 403)
        self.assertEqual(AuditEvent.objects.filter(action="user.updated", target="new").count(), 2)

    def test_unassigned_and_throttled_login(self):
        self.client.logout()
        self.assertEqual(self.client.post("/api/login", dict(username="unassigned", password=PASSWORD), format="json").status_code, 403)
        for _ in range(5):
            self.assertEqual(self.client.post("/api/login", dict(username="cashier", password="wrong"), format="json").status_code, 401)
        self.assertEqual(self.client.post("/api/login", dict(username="cashier", password=PASSWORD), format="json").status_code, 429)
        self.assertTrue(AuditEvent.objects.filter(action="login.throttled").exists())
        self.client.force_login(self.unassigned)
        self.assertEqual(self.client.get("/api/items").status_code, 403)

    def test_password_and_readiness_headers(self):
        self.login("owner")
        r = self.client.post("/api/password", dict(current_password=PASSWORD, new_password="Another-Long-Passphrase-2026!"), format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.client.get("/api/items").status_code, 200)
        self.staff["owner"].refresh_from_db()
        self.assertTrue(self.staff["owner"].check_password("Another-Long-Passphrase-2026!"))
        self.assertEqual(self.client.get("/health/live").status_code, 200)
        self.assertEqual(self.client.get("/health/ready").status_code, 200)
        with override_settings(DEBUG=False):
            r = self.client.get("/api/session")
            self.assertEqual(r["Cache-Control"], "no-store")
            self.assertIn("frame-ancestors 'none'", r["Content-Security-Policy"])

    def test_fiscal_reference_is_metadata_only(self):
        self.login("cashier")
        url=f"/api/documents/{self.sale}/fiscal-reference"
        self.assertEqual(self.client.post(url,dict(fdn="TEST-REFERENCE",reason="Test only"),format="json").status_code,403)
        self.login("owner")
        before=self.client.get("/api/reports",self.range).json()
        self.login("tax_officer")
        r=self.client.post(url,dict(fdn="TEST-REFERENCE",reason="External sandbox document"),format="json")
        self.assertEqual(r.status_code,200,r.content)
        self.assertEqual(r.json()["status"],"manually_recorded")
        self.assertEqual(self.client.post(url,dict(fdn="OTHER",reason="Overwrite"),format="json").status_code,400)
        self.login("owner")
        after=self.client.get("/api/reports",self.range).json()
        for k in ("profit","stock","vat_balance","total_assets","total_liabilities_equity"):
            self.assertEqual(before[k],after[k])
        self.assertEqual(after["missing_fdn"],before["missing_fdn"]-1)
        self.assertTrue(AuditEvent.objects.filter(action="fiscal.reference.recorded",actor=self.staff["tax_officer"]).exists())
