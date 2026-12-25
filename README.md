# TaxFlow

Tax-first hardware ERP for stock, POS, VAT, and automatic double-entry financial records.

## Repository overview

| Area | Path |
| --- | --- |
| Web interface | [frontend](frontend/) |
| Django API and settings | [taxflow](taxflow/), [taxflow_core](taxflow_core/) |
| Accounting ledger and PostgreSQL storage | [ledger.py](ledger.py), [postgres_store.py](postgres_store.py) |
| Reports and exports | [report_exports.py](report_exports.py) |
| Verification | [tests](tests/), [GitHub Actions](.github/workflows/test.yml) |

**Quick links:** [Local setup](#local-setup) · [Business workflows](#business-workflows) · [Role permissions](#roles-and-account-administration) · [Production staging](#production-staging-checklist) · [Verification](#verification) · [EFRIS preparation](#efris-preparation)

## Technology

- Django 5.2 + Django REST Framework; Django session authentication and CSRF protection.
- React 19 + TypeScript, Vite, Tailwind utilities, Lucide icons and the industrial navy/emerald theme.
- PostgreSQL via DATABASE_URL for production-oriented storage; SQLite remains a local evaluation option for existing databases.
- Existing integer-minor-unit accounting service retained as a parameterized SQL ledger rather than rewriting historical posting rules into new ORM models. The Django ORM runs authentication, sessions, throttling and security events.

**Pre-production release:** role-based permissions and login throttling are enforced on the server, not merely in the interface. A controlled staging deployment, backup/restore rehearsal, PostgreSQL integration verification and accountant-led tax acceptance are required before processing live business data.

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
python manage.py init_ledger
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

The tax rules are the user's supplied evaluation design, not a claim of statutory compliance. Stock posting is chronological to preserve WAC. General non-stock reversals, full bank matching, configurable account chart and complete opening balance import are not yet complete. Historical transactions created before the security upgrade retain their original unknown actor; new API postings record the authenticated actor.

## Roles and account administration

Create the initial superuser with `python manage.py createsuperuser`, then use **Security Centre** in the application to create named users, assign roles, reset passwords and deactivate accounts. Existing non-superuser accounts must be assigned exactly one recognized role before they can sign in. The owner cannot administer user accounts unless assigned Administrator; only the initial superuser can appoint an Administrator. Roles take effect on subsequent API requests.

| Role | Access |
| --- | --- |
| Administrator | All business operations, security audit, user management |
| Business Owner | All business operations, financial reporting, security audit |
| Accountant | Financial reporting, sales/purchases/settlement, reconciliation and period closure |
| Cashier | Sales, customer collections, quotes, own shift; catalog prices only, no costs or financial reports |
| Tax Officer | VAT ledger, tax exports and recorded VAT payments; no full financial statements |
| Storekeeper | Quantities, write-offs with reason, dispatch tracking; no WAC or financial reports |
| Procurement Officer | Supplier directory, catalog costs, purchases and purchase returns |
| Internal Auditor | Read-only records, exports and audit events |

Django CSRF protection, secure session cookies under HTTPS, 8-hour browser sessions, strong password validation and persistent account/source login throttling (5 attempts per account and 30 per server-observed source per 15 minutes). A shared reverse-proxy source may impose a shared limit; configure the platform and monitor legitimate traffic. Audit security events include sign-ins, denied actions, role changes, exports and postings. Transaction actor attribution is recorded in the ledger transaction; the separate application audit event is not a tamper-proof or atomic substitute for that ledger. No application API edits/deletes audit events.

## Production staging checklist

1. Provision PostgreSQL and configure secret environment values. Use a unique secret (generate with `python -c "import secrets; print(secrets.token_urlsafe(64))"`); never commit secrets or database URLs.
2. Set `TAXFLOW_DEBUG=0`, `DATABASE_URL`, `DJANGO_ALLOWED_HOSTS` (domain plus 127.0.0.1 for container readiness), `DJANGO_CSRF_TRUSTED_ORIGINS` (exact HTTPS origin), and `TAXFLOW_HTTPS=1`. Set `TAXFLOW_TRUST_PROXY=1` only behind a trusted proxy that strips/replaces forwarded protocol headers. Production settings require PostgreSQL and default to HTTPS, HSTS and secure cookies.
3. Build the Docker image, deploy behind HTTPS and configure health checks at `/health/live` and `/health/ready`. Startup runs Django migrations and initializes the ledger. Create the initial superuser from a private container shell.
4. Set up automated encrypted database backups with retention and test a restore to an isolated database. Restrict database network access and credentials. Collect application/server logs and set up alerting.
5. Run the PostgreSQL and UI acceptance suites, test role permissions, check keyboard and touch POS interactions on real devices, and have the owner/accountant reconcile the sample period. Validate EFRIS workflow separately before relying on tax filing.

## Verification

```bash
export TAXFLOW_DEBUG=1
python manage.py test tests -v 2
cd frontend
npm test
npm run build
```

PostgreSQL integration cases are skipped unless TAXFLOW_TEST_POSTGRES_URL points to a **disposable** database with CREATE SCHEMA privileges. Tests create and drop isolated schemas and exercise the ledger scenarios and SQLite import. Never set that variable to a live business database. The GitHub Actions workflow uses a disposable PostgreSQL service.


## Fictional staging workspace

On an empty, isolated staging database, set `TAXFLOW_DEMO=1` and inject a private, strong `TAXFLOW_DEMO_PASSWORD` as a hosting secret. Run:

```bash
python manage.py migrate
python manage.py seed_demo --confirm-empty
```

The command creates 18 fictional hardware catalog entries and month-to-date activity, eight named role accounts (`demo-administrator`, `demo-owner`, `demo-accountant`, `demo-cashier`, `demo-tax_officer`, `demo-storekeeper`, `demo-procurement`, `demo-auditor`) using the private staging password, and reconciles the financial statements. It refuses a nonempty ledger or colliding demo usernames. Never seed a live business database or share the staging password publicly. The application visibly labels demo mode. Remove the demo password environment variable after seeding; keep demo mode enabled for that environment. Use a new database and unique user passwords for the actual business.

Run `python manage.py test tests.test_demo` to verify the specified 100-bag cement purchase/80-bag sale example (UGX 150,000 profit, UGX 36,000 VAT credit, UGX 1,150,000 balanced closing assets and equity).

## EFRIS preparation

The Tax Center allows an authorized tax officer, accountant, owner or administrator to attach an externally received fiscal document number to an existing transaction with a reason/source. This records metadata only and does not alter the original journal. It does not validate the reference, issue a fiscal receipt, generate a URA QR code or transmit a transaction. Existing recorded references cannot be silently overwritten. No fake FDNs are generated for the demo.

For real system-to-system integration, obtain the approved taxpayer registration, technical integration documentation, test credentials/certificates and URA acceptance requirements. See the official [URA registration guide](https://ura.go.ug/en/how-to-register-for-efris/) and [EFRIS handbook](https://ura.go.ug/en/efris-handbook/). Do not enter live tax data or claim fiscalization until sandbox and live acceptance are completed.
