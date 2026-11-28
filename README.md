# OrderAudit — Order-to-Audit System

One web app that carries an order from a salesman's phone to the auditor's
monthly reports, with every transaction entered once. Built for the NIT
Tiruchirappalli internship task.

## Quick start
LIVE LINK: https://orderaudit.onrender.com/  
DEMO VIDEO: https://drive.google.com/drive/folders/1L11zEcWu-b776jgrmzeLztxP6MGGvOIM?usp=sharing

```bash
docker compose up          # one command: builds, migrates, seeds, serves
# open http://localhost:8000
```

Make targets: `make up` · `make test` · `make seed` · `make benchmark` ·
`make shell`.

### Test logins (password = username)

| User | Role | Can do |
| --- | --- | --- |
| `salesman_a` | Salesman | Orders for Retailer A (TN) |
| `salesman_b` | Salesman | Orders for Distributor B (KA) |
| `admin` | Admin | Approve orders, invoice, dispatch, payments, masters |
| `production` | Production | Purchases, runs, issues, output, stock |
| `accountant` | Accountant | Read-only reports and exports |
| `owner` | Owner | Dashboard + read everything, edit settings |

## Stack and justification

Django 5 (Python 3.12) + PostgreSQL 16 in Docker Compose, SQLite fallback via
`DATABASE_URL`. Server-rendered templates + mobile-first CSS (vendored, no
CDN), PWA manifest + service worker with an offline outbox. WeasyPrint for
PDF, openpyxl/csv for exports, num2words (`en_IN`) for amounts in words,
pytest + pytest-django + factory-boy for tests.

Django gives auth, role groups, migrations and a transactional ORM out of the
box, so effort goes into the stock, BOM and tax logic that is evaluated.
Server-rendered pages with a small PWA layer keep the salesman screen fast on
weak networks and avoid a separate API/front-end build. PostgreSQL gives row
locking and exact decimals. Weighted average valuation is simple to audit,
smooths price changes between purchases, and requires no lot tracking (FIFO
alternative: flour 40 kg would be valued at ₹42 → run cost ₹5,810, ≈₹30.90/
packet instead of ₹31.14 — see the benchmark table).

## Features

### Must have
- [x] Ledger-based stock: balance = sum of movements, computed by query
- [x] Stock movements with source traceability + `reconcile_stock` command
- [x] Purchases post +qty at rate; weighted average valuation (perpetual)
- [x] BOM-driven production runs: planned quantities, two-step issue flow,
      output posting, variance % and flags (tolerance strictly > 3%)
- [x] Cost per packet = (materials + overheads) / good output; margin
- [x] Mobile order entry (steppers, running total, one-tap submit, 44px targets)
- [x] Admin order inbox with stock check (on hand/reserved/available/shortage)
- [x] Approve / approve-available-only / hold / reject with reasons
- [x] GST invoice: intra-state CGST+SGST, inter-state IGST, line-level q2
      rounding, sum-of-lines totals, gapless `INV/2026-27/0001` numbering
- [x] Invoice PDF (HSN table, tax columns, amount in words, bank details,
      signature block) + WhatsApp/email share links and a public signed,
      expiring PDF link the customer can open
- [x] Dispatch posts -qty FG at WAC; blocked on insufficient stock
- [x] Invoice cancellation only via credit note (never delete), optional
      stock return
- [x] Payments with allocation (oldest first), outstanding and ageing buckets
- [x] Reports with date filters and XLSX/CSV/PDF export: sales register,
      customer/product-wise, GST summary (GSTR-1/3B map), purchase register,
      stock summary (identity check), stock ledger, production, cost per
      packet, collections and outstanding
- [x] Owner dashboard: today's orders, low-stock marks, variance alerts,
      cost/margin, top debtors
- [x] RBAC by Django groups with one test per role (403/200)
- [x] Audit log for create/update/cancel; immutability + reversals
- [x] No `float` in money/tax/stock code (enforced by test)

### Should have
- [x] Idempotent order sync via `client_uuid`
- [x] IGST preview for inter-state customers on the order screen
- [x] Carton display unit (20 packets/carton) converted on save
- [x] Standard cost per packet beside actual cost
- [x] Clone BOM action for a 500 g pack sharing the Murukku recipe (master
      data only + scale factor)

### Stretch (all eight built)
- [x] **Offline order capture**: service worker + IndexedDB outbox, sync on
      `online` event and retry, idempotent by `client_uuid`
- [x] **Batch & expiry, FEFO dispatch**: each run creates an FG batch
      (expiry = run date + shelf life); dispatch picks first-expiry-first-out,
      never ships expired stock, shows the batches picked on the invoice;
      batch & expiry report and near-expiry alerts
- [x] **Reorder levels & low-stock alerts**: dashboard alerts and a Reorder
      report with the production plan's material need and a suggested purchase
- [x] **Production planning from pending orders**: *Plan* screen — "to fulfil
      open orders, make 1 batch" (benchmark: 32 short → 1 batch), material
      check, one click to create the planned run
- [x] **Salesman visit log with GPS check-in**: learns the shop location on the
      first good fix, flags check-ins > 300 m away, day route on a map,
      "check in & take order"
- [x] **Tally-compatible export**: Tally Prime/ERP 9 XML — ledger masters,
      Sales, Credit Note, Receipt (bill-wise) and Purchase vouchers
- [x] **e-Invoice / e-Way Bill (mocked government API)**: INV-01 v1.1 JSON,
      mock IRP computing the real IRN formula, IRN on the PDF, e-way bill JSON
- [x] **Tamil interface for floor staff**: one-tap English/தமிழ் switch;
      production screens and navigation translated

### Reports & audit extras
- [x] **Month-end audit pack**: one XLSX with a cover sheet (period, stock
      identity check) and every report as a sheet — one click from the hub
- [x] Every report filters by month or date range and exports XLSX/CSV/PDF
      (GST summary included, one sheet per GSTR-1/3B section)
- [x] CI on GitHub Actions against PostgreSQL 16: migrations check, the full
      test suite and the benchmark run

## Benchmark results (actual)

Run `make benchmark` or `pytest tests/test_benchmark.py`. `test_benchmark.py`
asserts every row.

| Check | Expected | Actual |
| --- | --- | --- |
| Flour closing | 120 kg | 120.000 |
| Oil closing | 19.5 L | 19.500 |
| Spice mix closing | 3.8 kg | 3.800 |
| Pouches closing | 306 (188 used + 6 damaged) | 306.000 |
| Cartons closing | 21 | 21.000 |
| FG after run | 238 packets | 238.000 |
| FG after Retailer A dispatch | 88 packets | 88.000 |
| Yield variance | 188 vs 200 → −6%, flagged | −6.00%, flagged |
| Oil variance | +5%, flagged | 5.00%, flagged |
| Flour / spice variance | 0%, not flagged | 0.00%, not flagged |
| Pouch variance | 194 vs 200 → −3.0%, not flagged | −3.00%, not flagged |
| Carton variance | 9 vs 10 → −10%, flagged | −10.00%, flagged |
| Retailer A invoice | 7,500 + 187.50 + 187.50 = 7,875.00 | 7,875.00 |
| Retailer A outstanding after ₹4,000 | 3,875.00 | 3,875.00 |
| Distributor B | 120 ordered, 88 available, shortage 32; on hold; IGST 300 | matches |
| Weighted average flour rate | 43.125/kg (6,900 ÷ 160) | 43.1250 |
| Run material cost | 1,725+1,470+240+485+135 = 4,055.00 | 4,055.00 |
| Run total cost | 4,055 + 1,200 labour + 600 gas/power = 5,855.00 | 5,855.00 |
| Cost per packet | 5,855 ÷ 188 = 31.14 (31.1436) | 31.1436 → 31.14 |
| Margin per packet | 50 − 31.14 = 18.86 (≈37.7%) | 18.86 |
| FEFO picks for Retailer A (stretch) | opening 50 first, then run batch 100 | OPENING 50, PRN/2026-27/0001 100 |
| Plan for Distributor B (stretch) | 32 short → 1 batch (200 packets) | 32 → 1 batch |

### Differences explained
- **FIFO vs WAC:** FIFO would value 40 kg flour at ₹42 (₹1,680) → run cost
  ₹5,810, ≈₹30.90/packet. WAC (43.125) → ₹31.14. WAC is chosen: simpler to
  audit, no lot tracking.
- **Costing on expected vs good output:** on 200 expected → ₹29.28/packet; on
  188 good → ₹31.14. Good output is correct — rejected packets are cost.
- **188 packets = 9.4 cartons:** 9 cartons consumed, 8 loose packets; FG is
  tracked in packets.
- **Carton variance −10% is flagged although cartons are cheap:** tolerance
  rule applies to all lines uniformly.

## Known gaps

- Partial dispatch not built (approve-available-only covers shortages);
  returns only via credit notes.
- No advance (unallocated) receipts — but credit from cancelled invoices is
  held as customer credit and can be applied to open invoices.
- Share links are signed and expire after 7 days; no email backend is
  configured (the mailto link opens the customer's mail client).
- e-Invoice/e-Way Bill talk to a mock IRP (no government credentials); the
  JSON follows the NIC schemas and the IRN formula is the portal's.
- Tamil covers the production-floor screens and navigation; office screens
  (invoices, reports) stay in English. Item names are master data.
- Opening FG stock has no batch details (none given); it is picked first and
  never expires.
- Batches carry quantity only; valuation stays weighted average.
- Dummy GSTINs, HSN 21069099, 5% GST are for this exercise only.

## Fix log (review handover)

| Fix | Area |
| --- | --- |
| F1 | Offline sync payload/role checks, SW scope `/`, install icons, logout cache clear |
| F2 | Server-side pricing (`CustomerPrice` override); client prices ignored |
| F3 | Admin edit of order qty/price before approval with audit |
| F4 | Run material cost from ledger issues (4,055.00 exact; immune to later purchases) |
| F5 | Edit completed runs, FG value true-up to material + direct overhead |
| F6 | Double dispatch blocked with row lock |
| F7 | Only approved quantities are invoiced |
| F8 | Cancellation releases reservation; payments become customer credit; apply-credit |
| F9 | Public signed invoice PDF link (`/sales/i/<token>/`), 7-day expiry, wa.me/mailto |
| F10 | Stock summary/ledger date ranges + identity Check column |
| F11 | Production report: one row per material line |
| F12 | GST summary/sales register honour cancellations; Less/Net rows |
| F13 | Paisa drift — covered by F4 (direct material posting) and F5 (true-up) |
| F14 | Item row lock + current-and-as-of negative stock checks |
| F15 | Multi-line credit note stock returns |
| F16 | Per-product tax preview, dashboard counts, audit before-values, parse_decimal |
| F17 | In-app masters screens (customer, supplier, product, BOM lines, prices) |
| F18 | HTTP-level end-to-end test suite |
| S1 | Batch & expiry with FEFO dispatch, batch-level overdraw check, returns into source batches |
| S2 | Production planning from open orders + material requirement |
| S3 | Tally XML, e-Invoice (mock IRP) and e-Way Bill JSON |
| S4 | Audit pack workbook, GST summary exports, batch and reorder reports, month filter, all-items stock ledger |
| S5 | Dashboard cost/margin per product and planning / low-stock / expiry alerts |
| S6 | Tamil floor UI (stdlib .mo compiler), visit log with GPS check-in |
| S7 | CI on PostgreSQL; DESIGN.pdf renders the ER diagram and formatting properly |

## Development

```bash
python -m venv .venv && source .venv/bin/activate   # or .venv\Scripts\activate
pip install -e .
python manage.py migrate
python manage.py seed_benchmark
pytest            # 227 tests incl. no-float rule and benchmark acceptance
python manage.py runserver
```

Without Docker, set `DATABASE_URL` (default SQLite). `make test` runs inside
the compose stack.

## Documentation

- `docs/DESIGN.md` / `docs/DESIGN.pdf` — ER diagram, ledger computation,
  BOM/variance, batches/FEFO and planning, units, valuation/overhead rule,
  GST rounding, audit approach
- `docs/ASSUMPTIONS.md` — every decision where the brief was silent
- `docs/DEMO_SCRIPT.md` — 8-minute walkthrough in benchmark order
