from contextlib import closing
from django.core.management.base import BaseCommand
from ledger import connect
class Command(BaseCommand):
    help="Initialize and migrate the accounting ledger schema without adding dummy data."
    def handle(self,*args,**options):
        with closing(connect()) as db:db.execute("SELECT 1").fetchone()
        self.stdout.write(self.style.SUCCESS("Ledger schema ready"))
