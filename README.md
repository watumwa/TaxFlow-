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

**Do not expose this initial release to the public internet or enter real customer data.** This initial single-workstation version has no authentication, access roles, encryption, backup automation or multi-tenant isolation. Financial and tax outputs are for evaluation until verified against applicable accounting and tax requirements.

## Workflow

1. Record capital in Dashboard → Record opening capital.
2. Add an item in Inventory and Items, specifying its SKU, tax category, base unit, pack conversion, base-unit selling price and reorder level.
3. Record a supplier restock in Purchases & Expenses. Select the pack/base unit, inclusive/exclusive basis and mark input tax eligible only where supported by appropriate evidence.
4. Sell stock in POS. Switch units, enter quantities, choose price basis and settle via cash, mobile money, bank or named credit customer.
5. Enter expenses, wastage and customer/supplier settlements.
6. Examine Tax Center, including transaction-line journal entries and manually recorded FDNs, and export statements to PDF or Excel.

## Accounting

Every transaction posts atomically to a double-entry journal. Amounts use integer hundredths of UGX and decimal tax calculations, rounded half-up. Weighted-average costs are calculated in base inventory units. Eligible input VAT is tracked separately; ineligible purchase VAT forms part of cost. The balance sheet is cumulative to the end date, whereas P&L uses the selected period. Cash accounts represent posted records, not actual bank or mobile money integrations. Credit parties are currently identified by exact name. Historical posting is chronological; backdating is rejected to preserve WAC.

Configured tax categories follow the supplied prototype design (18%, zero-rated, exempt). No claim of statutory compliance is made. Live URA EFRIS integration, fiscal QR generation, statutory return submission, VAT settlement/period-close workflow, returns and reversals, formal customer and supplier accounts, invoice due dates, permission controls and production deployment are future release requirements. The UI explicitly displays EFRIS as not connected. The FDN field stores manual references only. Stock report provides aggregate historical valuation and period wastage, not a separate historical item-by-item valuation schedule.

## Verification

```bash
pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
node --check static/app.js
```

Tests reproduce the supplied cement month-end example, including net profit UGX 150,000, VAT credit UGX 36,000, closing cash UGX 514,000 and balanced assets/equity UGX 1,150,000. Tests also cover conversions, WAC, rollback for insufficient stock, credit settlement, VAT eligibility, rounding, repeated request IDs and PDF/Excel format signatures.

