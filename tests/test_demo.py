from contextlib import closing
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from datetime import date
from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.test import TestCase, SimpleTestCase
from ledger import connect, reports, get_items, operations
from taxflow.access import ROLE_LABELS, role_of
from taxflow_core.demo import exact_month, populate

class MonthAcceptanceTests(SimpleTestCase):
    def test_owner_worked_example(self):
        with closing(connect(":memory:")) as db:
            r=exact_month(db)
            expected={"sales":2800000,"cogs":2400000,"expenses":250000,"profit":150000,"input_vat":540000,"output_vat":504000,"vat_balance":-36000,"stock":600000,"total_assets":1150000,"total_liabilities_equity":1150000}
            for key,value in expected.items():self.assertEqual(r[key],value,key)
            self.assertEqual(r["assets"]["Cash"],514000)
            self.assertEqual(get_items(db)[0]["qty"],"20")
            self.assertTrue(r["balanced"])
            self.assertEqual(sum(x["closing_debit"] for x in r["trial_balance"]),sum(x["closing_credit"] for x in r["trial_balance"]))
    def test_complete_month(self):
        accounts={role:SimpleNamespace(pk=i,username="demo-"+role) for i,role in enumerate(ROLE_LABELS,1)}
        with closing(connect(":memory:")) as db:
            result=populate(db,date(2026,1,31),accounts)
            self.assertTrue(result["balanced"])
            self.assertEqual(result["items"],18)
            self.assertGreater(result["documents"],140)
            self.assertGreater(result["profit"],0)
            self.assertGreaterEqual(result["low_stock"],3)
            self.assertEqual(result["credit_customers"],3)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM documents WHERE actor_id IS NULL").fetchone()[0],0)

class SeedCommandTests(TestCase):
    def test_requires_explicit_opt_in_refuses_reseed(self):
        with TemporaryDirectory() as tmp, patch.dict("os.environ",{"TAXFLOW_DB":str(Path(tmp)/"ledger.sqlite3"),"TAXFLOW_DEMO":"0","TAXFLOW_DEMO_PASSWORD":"Fictional-Demo-Long-2026!"}):
            with self.assertRaises(CommandError):call_command("seed_demo",confirm_empty=True,end="2026-01-15",stdout=StringIO())
            with patch.dict("os.environ",{"TAXFLOW_DEMO":"1"}):
                with self.assertRaises(CommandError):call_command("seed_demo",end="2026-01-15",stdout=StringIO())
                call_command("seed_demo",confirm_empty=True,end="2026-01-15",stdout=StringIO())
                for role in ROLE_LABELS:
                    u=get_user_model().objects.get(username="demo-"+role)
                    self.assertEqual(role_of(u),role)
                    self.assertTrue(u.check_password("Fictional-Demo-Long-2026!"))
                with closing(connect()) as db:
                    count=db.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
                    self.assertTrue(reports(db,"2026-01-01","2026-01-15")["balanced"])
                with self.assertRaises(CommandError):call_command("seed_demo",confirm_empty=True,end="2026-01-15",stdout=StringIO())
                with closing(connect()) as db:self.assertEqual(db.execute("SELECT COUNT(*) FROM documents").fetchone()[0],count)
