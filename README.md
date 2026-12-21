# TaxFlow

Tax-first hardware inventory and accounting application, designed for a single hardware store and local evaluation. The interface uses industrial slate, emerald and fiscal cobalt, with UGX-formatted, tabular numbers.

## Run locally

Python 3.11+.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. SQLite creates a persistent database (`taxflow.sqlite3`, override using `TAXFLOW_DB`).

**Do not expose this evaluation release to the public internet or enter real customer data.** This single-workstation version has no authentication, access roles, encryption, backup automation or multi-tenant isolation. Financial and tax outputs are for evaluation until verified against applicable accounting and tax requirements.

## Workflow

1. Record capital in Dashboard → Record opening capital.
2. Add an item in Inventory and Items, specifying its SKU, tax category, base unit, pack conversion, base-unit selling price and reorder level.
3. Record a supplier restock in Purchases & Expenses. Select the pack/base unit, inclusive/exclusive basis and mark input tax eligible only where supported by appropriate evidence.
4. Sell stock in POS. Switch units, enter quantities, choose price basis and settle via cash, mobile money, bank or named credit customer.
5. Enter expenses, wastage and customer/supplier settlements.
6. Examine Tax Center, including transaction-line journal entries and manually recorded FDNs, and export statements to PDF or Excel.

## Accounting

Every transaction posts atomically to a double-entry journal. Amounts use integer hundredths of UGX and decimal tax calculations, rounded half-up. Weighted-average costs are calculated in base inventory units. Eligible input VAT is tracked separately; ineligible purchase VAT forms part of cost. The balance sheet is cumulative to the end date, whereas P&L uses the selected period. Cash accounts represent posted records, not actual bank or mobile money integrations. Customer and supplier directory entries carry contact/TIN details and credit invoices have due dates. Settlements may target one invoice or allocate FIFO across outstanding invoices. Existing name-based transactions are retained and legacy settlements allocated FIFO on migration. Historical posting is chronological; backdating is rejected to preserve WAC.

Configured tax categories follow the supplied prototype design (18%, zero-rated, exempt). No claim of statutory compliance is made. Live URA EFRIS integration, fiscal QR generation, statutory return submission, general non-stock transaction reversals, full line-by-line bank reconciliation, a configurable chart of accounts, complete opening-balance import, permission controls and production deployment are future release requirements. The UI explicitly displays EFRIS as not connected. The FDN field stores manual references only. Stock report provides aggregate historical valuation and period wastage, not a separate historical item-by-item valuation schedule.

## Business operations and accounting (phase 2/3)

- Register customers and suppliers, view invoice balances and overdue amounts, and settle partially by invoice or FIFO.
- Create quotations in POS without posting inventory or accounting; convert a valid quote exactly once. Optional delivery records progress pending → dispatched → delivered; stock is deducted at sale posting, not dispatch.
- Return sale/purchase quantities against original invoice lines, using original proportional VAT and original sale cost. Purchase returns reduce inventory at current WAC; differences versus invoice cost post to purchase-return variance. Credits reduce outstanding original invoices first and paid portions use the selected refund account. Returns are for saleable goods; record wastage separately for damaged stock.
- Apply a percentage discount in POS or per purchase/expense line. Enter opening inventory before trading against owner capital; stock gains use an adjustment account.
- Create cashier shifts with counted opening and closing cash. Expected cash is opening float plus all journal cash movement during the shift; this is a single register evaluation, not independent concurrent cashier sessions.
- Record owner drawings, money transfers, and VAT payment; period VAT output excludes payments, while outstanding recorded VAT liability reflects settlements. Manually enter FDN/credit note references; missing FDN is flagged for review, not asserted to be unlawful.
- View trial balance, general ledger and direct cash-flow summary with PDF/Excel exports. Cash account reconciliation records a statement balance comparison snapshot (not automatic bank feed or transaction matching).
- Close a reconciled past accounting period; postings in locked periods are blocked. No unlock or general reversal UI yet. Backdating is still disabled.
- SQLite upgrades existing databases additively when opened; back up the database before upgrading.

## Verification

```bash
pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
node --check static/app.js
```

Tests reproduce the supplied cement month-end example, including net profit UGX 150,000, VAT credit UGX 36,000, closing cash UGX 514,000 and balanced assets/equity UGX 1,150,000. Tests also cover conversions, WAC, rollback for insufficient stock, credit settlement, VAT eligibility, rounding, repeated request IDs, linked returns, partial invoice balances, quote conversion, delivery, shifts, VAT settlement, financial reports, opening stock, reconciliation snapshots, period locks and PDF/Excel format signatures.

