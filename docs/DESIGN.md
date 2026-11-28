# Design Note

Two pages: ER diagram, stock ledger, BOM/variance, batches/FEFO and planning, units, valuation, GST rounding, audit.

## 1. ER diagram (core entities)

```mermaid
erDiagram
    Unit ||--o{ Item : "stock_uom"
    Item ||--o| Product : "one-to-one (FG)"
    Product ||--o{ Bom : "boms"
    Bom ||--o{ BomLine : "lines"
    BomLine }o--|| Item : "item"
    Product ||--o{ OrderLine : ""
    Customer ||--o{ Order : ""
    User ||--o{ Order : "salesman"
    Order ||--o{ OrderLine : ""
    Order ||--o| Invoice : ""
    Customer ||--o{ Invoice : ""
    Invoice ||--o{ InvoiceLine : ""
    Invoice ||--o{ CreditNote : ""
    Invoice ||--o{ Dispatch : ""
    Dispatch ||--o{ DispatchLine : ""
    Customer ||--o{ Payment : ""
    Payment ||--o{ PaymentAllocation : ""
    Invoice ||--o{ PaymentAllocation : ""
    Item ||--o{ StockMovement : "item"
    User ||--o{ StockMovement : "created_by"
    Item ||--o{ Batch : ""
    Batch ||--o{ StockMovement : "nullable"
    Supplier ||--o{ Purchase : ""
    Purchase ||--o{ PurchaseLine : ""
    PurchaseLine }o--|| Item : ""
    Product ||--o{ ProductionRun : ""
    Bom ||--o{ ProductionRun : ""
    ProductionRun ||--o{ ProductionRunLine : ""
    ProductionRunLine }o--|| Item : ""
    ProductionRun ||--o{ RunOverhead : ""
    Invoice ||--o| EInvoice : "IRN"
    Customer ||--o{ Visit : "GPS check-in"
    User ||--o{ Visit : "salesman"
    AuditLog }o--|| User : ""
```

`DocSequence` (kind + financial year, row-locked) numbers every document;
`Setting` holds seller GSTIN/state and the variance tolerance.

## 2. How stock is computed from the ledger

**Balance = sum of movement quantities**, computed by query, never cached:

```
balance(item) = SUM(StockMovement.qty WHERE item=item AND date<=as_of)
value(item)   = SUM(StockMovement.value WHERE item=item AND date<=as_of)
WAC(item)     = value / balance            (rounded to 4 dp, rate precision)
```

- `StockMovement` is insert-only (indexes on item+date). Undo = a `REVERSAL`
  row via `reversal_of`; nothing is edited or deleted. Every movement stores
  `source_type`/`source_id` — the ledger report links to the source document.
  `manage.py reconcile_stock` recomputes balances from the ledger (agreement
  asserted in tests).
- Only `inventory/services.py` writes the ledger. Issue postings lock the
  item row (`select_for_update`) and require BOTH the current balance and the
  as-of-date balance to stay non-negative — a backdated issue cannot push any
  later balance negative. An invoice can be dispatched only once.

## 3. BOM consumption and variance

- `planned_qty = bom_line.qty_per_batch × batches` (converted to stock UOM);
  `expected_output = bom.expected_yield × batches`.
- Consumption variance % = (actual − planned)/planned × 100; yield variance %
  = (good − expected)/expected × 100. Flag when `abs(variance) >
  variance_tolerance_pct` (strictly greater, 3%); unplanned lines always
  flagged; negative variances flagged too. Wastage per line; rejected packets
  at product level.
- Lines post when their actual quantity is entered (two-step flow: flour/oil/
  spice first, pouches/cartons at completion). Editing a posted run posts only
  deltas vs `posted_qty`; it stays COMPLETED.

## 4. Unit conversion, batches (FEFO) and planning

- Every item has a `stock_uom`; stored quantities are always in that unit.
  Units carry `dimension` (mass/volume/count) and `to_base` (kg→1000 g,
  L→1000 ml); conversion = `qty × from.to_base ÷ to.to_base`, same dimension
  only. Order lines in cartons convert via `packs_per_carton` (20); 188
  packets = 9.4 cartons → 9 cartons consumed, FG tracked in packets.
- **Batches.** A completed run of a batch-tracked product creates `Batch`
  (no = run code, expiry = run date + shelf life) and its output movement
  carries it. Dispatch splits the issue first-expiry-first-out: unbatched
  opening stock first, then batches by expiry; expired batches are never
  picked and are excluded from available-to-promise. Batches track quantity
  only — valuation stays WAC, the split values add up exactly to qty × WAC.
  Credit-note returns go back into the batches they came from.
- **Planning.** Open demand (submitted/on-hold orders + approved, undispatched
  quantities) − sellable FG − planned/in-progress output, rounded up to whole
  BOM batches; the batches' material need is checked against stock and feeds
  the reorder report. Benchmark: 120 − 88 = 32 short → 1 batch.

## 5. Valuation and overhead rule

- **WAC perpetual.** Issues valued at ledger-value ÷ ledger-qty at issue
  time. (FIFO alternative: flour 40 kg @ ₹42 → run cost ₹5,810 ≈ ₹30.90/
  packet — see README.)
- **Material cost comes from the ledger**: the sum of the run's RAW/PACK
  issue values (issues negative, reversals positive). A later purchase cannot
  change an old run's cost; consuming an item to zero keeps its value. The
  `PRODUCTION_OUTPUT` movement posts this material cost directly as FG value
  (no per-packet rounding → 4,055.00 stays 4,055.00).
- **FG ledger = material + direct overhead.** `complete_run` and
  `add_run_overhead` run an idempotent true-up (value-only adjustment). The
  monthly pool (`MonthlyOverhead`) is allocated pro rata to each run's
  expected output weight (kg) **in the costing report only** — not posted.
- **Cost per packet = (materials + overheads) / good output** (188, not 200);
  wastage is real cost. Margin = selling price − cost per packet. Standard
  cost = BOM at current WAC / expected yield, shown beside actual. Editing a
  completed run posts only deltas and keeps it COMPLETED (reason + audit).

## 6. GST rounding rule

Seller state from `Setting` (Tamil Nadu, 33); place of supply = customer's
state. Per line: `taxable = q2(qty × rate)`, `tax = q2(taxable × rate/100)`;
intra-state `cgst = q2(tax/2)`, `sgst = tax − cgst`; inter-state `igst = tax`.
Invoice totals are the **sum of line values** — register, PDF and GST report
always agree. All rounding ROUND_HALF_UP via `money.q2`. Numbering
`INV/2026-27/0001` per financial year (April–March) from `DocSequence` under a
row lock (gapless); credit notes `CN/2026-27/0001`. Outward-supply reports
include every invoice dated in the period whatever its status; credit notes
report on their own date (Less/Net rows). Prices resolve server-side: active
`CustomerPrice` override, else `default_price` — client prices are ignored.

## 7. Audit approach

- `AuditLog(user, timestamp, model, object_id, action, before_json,
  after_json)` for create/update/cancel on orders, invoices, runs, BOMs,
  prices, purchases and all stock movements.
- Posted invoices are never deleted: cancellation creates a credit note
  (returns post one movement per invoice line), the order becomes CANCELLED
  so its stock reservation is released, and payments made become customer
  credit applicable to open invoices (oldest first).
- Public invoice share: signed token (`/sales/i/<token>/`), 7-day expiry —
  404 bad signature, 410 expired, no login.
- RBAC enforced in one `permissions.py` decorator + queryset scoping, never
  by hiding menus. One test per role asserts 403/200.
- Exports never feed back: Tally XML (vouchers net to zero), e-invoice
  INV-01 JSON with a mock IRP (IRN = SHA-256 of GSTIN + FY + type + number,
  cancelled with the invoice) and e-way bill JSON.
