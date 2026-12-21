"""Run the very same accounting cases against an isolated PostgreSQL schema.

Set TAXFLOW_TEST_POSTGRES_URL to a disposable database account with CREATE SCHEMA
permission. Never point this variable at live customer data.
"""
import os,unittest,uuid,tempfile
from unittest.mock import patch
from pathlib import Path
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from ledger import SCHEMA,migrate,connect,add_item,post,reports,today
from postgres_store import PostgresStore
from tests import test_ledger,test_operations

URL=os.environ.get("TAXFLOW_TEST_POSTGRES_URL")
class PostgresMixin:
    def setUp(self):
        self.schema="taxflow_test_"+uuid.uuid4().hex
        with psycopg.connect(URL,autocommit=True) as admin:
            admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.drop_schema)
        self.dsn=make_conninfo(URL,options="-c search_path="+self.schema)
        def pg_connect(_=None):
            db=PostgresStore(self.dsn);db.executescript(SCHEMA);migrate(db);return db
        with patch(self.module+".connect",pg_connect):super().setUp()
    def drop_schema(self):
        with psycopg.connect(URL,autocommit=True) as admin:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))

@unittest.skipUnless(URL,"Set TAXFLOW_TEST_POSTGRES_URL to run PostgreSQL integration tests")
class PostgreSQLLedgerTests(PostgresMixin,test_ledger.LedgerTests):
    module="tests.test_ledger"

@unittest.skipUnless(URL,"Set TAXFLOW_TEST_POSTGRES_URL to run PostgreSQL integration tests")
class PostgreSQLOperationsTests(PostgresMixin,test_operations.OperationsTests):
    module="tests.test_operations"

@unittest.skipUnless(URL,"Set TAXFLOW_TEST_POSTGRES_URL to test legacy import")
class PostgreSQLImportTests(unittest.TestCase):
    def test_copy_existing_ledger(self):
        from django.core.management import call_command
        from contextlib import closing
        schema="taxflow_test_"+uuid.uuid4().hex
        with psycopg.connect(URL,autocommit=True) as admin:
            admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            dsn=make_conninfo(URL,options="-c search_path="+schema)
            with tempfile.TemporaryDirectory() as tmp:
                path=str(Path(tmp)/"legacy.sqlite3")
                with closing(connect(path)) as source:
                    item=add_item(source,dict(sku="A",name="Cement",unit="bag",pack="pallet",factor=50,price=41300,category="standard"))
                    post(source,dict(kind="purchase",day=today(),request_id="buy",lines=[dict(item=item,qty=10,price=35400,eligible=True)]))
                    post(source,dict(kind="sale",day=today(),request_id="sale",lines=[dict(item=item,qty=5,price=41300)]))
                    expected=reports(source,today(),today())
                with patch.dict(os.environ,{"DATABASE_URL":dsn}):
                    call_command("import_ledger",path)
                    with closing(connect()) as target:
                        self.assertEqual(reports(target,today(),today())["profit"],expected["profit"])
                        new=post(target,dict(kind="capital",request_id="after",day=today(),lines=[dict(price=10)]))
                        self.assertEqual(new,3)
        finally:
            with psycopg.connect(URL,autocommit=True) as admin:admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))

@unittest.skipUnless(URL,"Set TAXFLOW_TEST_POSTGRES_URL to verify complete demo month")
class PostgreSQLMonthAcceptanceTests(unittest.TestCase):
    def test_full_month(self):
        from contextlib import closing
        from taxflow_core.demo import exact_month
        schema="taxflow_test_"+uuid.uuid4().hex
        with psycopg.connect(URL,autocommit=True) as admin:
            admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            with closing(PostgresStore(make_conninfo(URL,options="-c search_path="+schema))) as db:
                db.executescript(SCHEMA)
                migrate(db)
                r=exact_month(db)
                self.assertEqual(r["profit"],150000)
                self.assertEqual(r["vat_balance"],-36000)
                self.assertEqual(r["total_assets"],1150000)
                self.assertTrue(r["balanced"])
        finally:
            with psycopg.connect(URL,autocommit=True) as admin:
                admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
