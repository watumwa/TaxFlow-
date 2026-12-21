"""Import legacy SQLite accounting data once into a clean PostgreSQL ledger."""
import os
from pathlib import Path
from contextlib import closing
from django.core.management.base import BaseCommand,CommandError
from ledger import connect,reports
from postgres_store import PostgresStore
import sqlite3
TABLES=("items","documents","lines","journal","parties","period_locks","allocations","quotes","deliveries","reconciliations","shifts")
class Command(BaseCommand):
    help="Copy an existing TaxFlow SQLite ledger to an empty DATABASE_URL PostgreSQL ledger."
    def add_arguments(self,parser):parser.add_argument("source")
    def handle(self,*args,**options):
        source=Path(options["source"]).resolve()
        if not source.is_file():raise CommandError("SQLite source does not exist")
        if not os.environ.get("DATABASE_URL"):raise CommandError("Configure DATABASE_URL first")
        # Work on a backup copy, leaving the original database untouched.
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            copy=Path(tmp)/"ledger.sqlite3"
            with closing(sqlite3.connect(source.as_uri()+"?mode=ro",uri=True)) as original,closing(sqlite3.connect(copy)) as snapshot:original.backup(snapshot)
            with closing(connect(str(copy))) as src,closing(connect()) as dst:
                if not isinstance(dst,PostgresStore):raise CommandError("Target must be PostgreSQL")
                with dst:
                    if any(dst.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone() for t in TABLES):raise CommandError("Target ledger is not empty; import refused")
                    for table in TABLES:
                        rows=src.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()
                        if rows:
                            columns=list(rows[0].keys())
                            placeholders=",".join("%s" for _ in columns)
                            dst.conn.cursor().executemany(f"INSERT INTO {table} ({','.join(columns)}) VALUES ({placeholders})",[tuple(r[c] for c in columns) for r in rows])
                            dst.conn.execute("SELECT setval(pg_get_serial_sequence(%s,'id'),%s,true)",(table,rows[-1]["id"]))
                        if dst.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]!=len(rows):raise CommandError("Row count mismatch: "+table)
                    first,last=src.execute("SELECT MIN(day),MAX(day) FROM documents").fetchone()
                    if first:
                        a,b=reports(src,first,last),reports(dst,first,last)
                        for key in ("sales","cogs","profit","vat_balance","stock","total_assets","total_liabilities_equity","balanced"):
                            if a[key]!=b[key]:raise CommandError("Financial validation failed: "+key)
                self.stdout.write(self.style.SUCCESS("Ledger imported and row counts and financial totals verified."))
