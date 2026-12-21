"""Safe demo seed: only an explicitly designated, empty staging ledger."""
import json, os
from contextlib import closing
from datetime import date
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from ledger import connect, today, reports
from postgres_store import PostgresStore
from taxflow.access import ROLE_LABELS, set_role
from taxflow_core.demo import populate
from taxflow_core.management.commands.import_ledger import TABLES

class Command(BaseCommand):
    help="Create fictional demo accounts and month-to-date hardware activity in an empty staging ledger."
    def add_arguments(self,parser):
        parser.add_argument("--confirm-empty",action="store_true")
        parser.add_argument("--end",default=today(),help="Demo period end (ISO date; defaults to today).")
    def handle(self,*args,**options):
        if os.environ.get("TAXFLOW_DEMO")!="1" or not options["confirm_empty"]:
            raise CommandError("Requires TAXFLOW_DEMO=1 and --confirm-empty. Never use a live business database.")
        password=os.environ.get("TAXFLOW_DEMO_PASSWORD","")
        try:
            validate_password(password)
            end=date.fromisoformat(options["end"])
            if end>date.fromisoformat(today()):raise ValueError("Future dates not allowed")
        except (ValueError,ValidationError) as e:raise CommandError(str(e)) from e
        User=get_user_model()
        if User.objects.filter(username__startswith="demo-").exists():raise CommandError("Demo account names already exist; refusing to overwrite them.")
        with closing(connect()) as target, closing(connect(":memory:")) as source:
            if any(target.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() for table in TABLES):
                raise CommandError("Target ledger is not empty; seed refused.")
            with transaction.atomic():
                accounts={}
                for role in ROLE_LABELS:
                    user=User.objects.create_user(username=f"demo-{role}",password=password,first_name="Demo",last_name=ROLE_LABELS[role])
                    set_role(user,role);accounts[role]=user
                summary=populate(source,end,accounts)
                # Copy the fully tested, already-balanced staging ledger in one transaction.
                with target:
                    target.execute("BEGIN IMMEDIATE")
                    if any(target.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() for table in TABLES):
                        raise CommandError("Target ledger changed while preparing the seed.")
                    for table in TABLES:
                        rows=source.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()
                        if not rows:continue
                        cols=list(rows[0].keys())
                        query=f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})"
                        target.executemany(query,[tuple(row[c] for c in cols) for row in rows])
                        if isinstance(target,PostgresStore):
                            target.conn.execute("SELECT setval(pg_get_serial_sequence(%s,'id'),%s,true)",(table,rows[-1]["id"]))
                        if target.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]!=len(rows):raise CommandError("Copy row count mismatch")
                    result=reports(target,summary["start"],summary["end"])
                    if not result["balanced"] or result["profit"]!=summary["profit"] or result["vat_balance"]!=summary["vat_balance"]:
                        raise CommandError("Copy financial check failed")
        self.stdout.write(json.dumps(summary,indent=2))
        self.stdout.write(self.style.SUCCESS("Created eight demo accounts. Usernames: "+", ".join(f"demo-{r}" for r in ROLE_LABELS)))
