# TaxFlow

Tax-first hardware ERP for stock, POS, VAT, and automatic double-entry financial records.

## Technology

- Django 5.2 + Django REST Framework; Django session authentication and CSRF protection.
- React 19 + TypeScript, Vite, Tailwind utilities, Lucide icons and the industrial-slate/emerald theme.
- PostgreSQL via DATABASE_URL for production-oriented storage; SQLite remains a local evaluation option for existing databases.
- Existing integer-minor-unit accounting service retained as a parameterized SQL ledger rather than rewriting historical posting rules into new ORM models. The Django ORM runs authentication and sessions.

**Evaluation release:** login is enforced, but all authenticated accounts currently have the same business permissions. Do not expose to an untrusted network or enter live customer data until role-based permissions, login throttling, operational security, backups, tax validation and EFRIS integration are completed.

## Local setup

Python 3.11+ and Node 22 recommended.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cd frontend
npm ci
npm run build
cd ..
export TAXFLOW_DEBUG=1
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver 127.0.0.1:8000
```

Open http://127.0.0.1:8000 and sign in with the superuser created above. The existing taxflow.sqlite3 is used automatically for the ledger; auth and sessions live in auth.sqlite3. Override local files with TAXFLOW_DB and TAXFLOW_AUTH_DB. Do not delete or overwrite an existing ledger. Vite hot reload is available with Django running on port 8000 and running npm run dev from frontend.

## PostgreSQL setup and existing data

Create a fresh PostgreSQL database and database user with schema/table creation rights. Set DATABASE_URL=postgresql://USER:PASSWORD@HOST:5432/DBNAME using your host's secure environment configuration (not in Git). Django uses this for authentication/session tables and the ledger uses the same connection configuration. Run python manage.py migrate, then create your administrator.

For an existing SQLite ledger, first take a backup. With the fresh PostgreSQL target configured, run:

```bash
python manage.py import_ledger /absolute/path/to/taxflow.sqlite3
```

The command creates a temporary SQLite snapshot, preserves original document IDs and relationships, refuses a nonempty target ledger, resets identity sequences, and verifies row counts and financial totals before committing. Test the import on a disposable target first. PostgreSQL uses BIGINT monetary units and a transaction-scoped advisory lock to serialize ledger writes.

For production containers, set a strong unique DJANGO_SECRET_KEY, DJANGO_ALLOWED_HOSTS, DJANGO_CSRF_TRUSTED_ORIGINS, HTTPS/proxy settings as applicable and DATABASE_URL. Build via the provided multi-stage Dockerfile; the entrypoint applies Django migrations and serves the built React application and assets. TAXFLOW_DEBUG is off by default. Production database and user-admin setup are separate deployment tasks.

## Business workflows

- Dashboard sales, VAT, profit, stock and low-stock alerts.
- Inventory with base/pack units, weighted-average cost, standard, zero-rated and exempt prototype tax classifications.
- POS with SKU lookup, keyboard checkout, inclusive/exclusive price basis, discount, customer credit, due dates and delivery destination.
- Supplier restocks, expenses, wastage, stock gain, opening stock, payments and capital.
- Customer/supplier directory, invoice-level partial payments and FIFO allocations, overdue balances.
- Quotations (no ledger posting until conversion), optional dispatch/delivery records and single-register shift opening/closing.
- Original-line sales and purchase returns; original proportional VAT reversal; purchase return WAC variance; unpaid portion offsets credit, paid portion goes to refund account.
- Tax Center includes item-line journals, manual FDN references, missing-reference review, VAT credit/payable and recorded payments. No live EFRIS integration, fiscal QR generation or statutory return submission.
- P&L, Balance Sheet, Trial Balance, General Ledger, Cash Flow and Stock Valuation aggregate reports; PDF/Excel.
- Drawings, transfers, statement balance comparison snapshots and irreversible period locks.

The tax rules are the user's supplied evaluation design, not a claim of statutory compliance. Stock posting is chronological to preserve WAC. General non-stock reversals, full bank matching, configurable account chart, complete opening balance import, role-based access, and audit identity on each posting are not yet complete.

## Verification

```bash
export TAXFLOW_DEBUG=1
python manage.py test tests -v 2
cd frontend
npm test
npm run build
```

PostgreSQL integration cases are skipped unless TAXFLOW_TEST_POSTGRES_URL points to a **disposable** database with CREATE SCHEMA privileges. Tests create and drop isolated schemas and exercise the ledger scenarios and SQLite import. Never set that variable to a live business database. The GitHub Actions workflow uses a disposable PostgreSQL service.

