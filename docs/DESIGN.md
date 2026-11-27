# Design Note

Two pages: ER diagram, stock ledger, BOM/variance, units, valuation, GST rounding, audit.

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
    DocSequence ||--o{ DocSequence : "kind + FY"
    AuditLog }o--|| User : ""
```

## 2. How stock is computed from the ledger

**Balance = sum of movement quantities**, computed by query, never cached:

```
balance(item) = SUM(StockMovement.qty WHERE item=item AND date<=as_of)
value(item)   = SUM(StockMovement.value WHERE item=item AND date<=as_of)
WAC(item)     = value / balance            (rounded to 4 dp, rate precision)
```

- `StockMovement` is insert-only. Indexes on `(item, date)`.
- **Immutability:** undo = a `REVERSAL` movement pointing at the original via
  `reversal_of`. Nothing is ever deleted or edited.
- **Traceability:** every movement stores `source_type`/`source_id`
  (purchase, production_run, dispatch, credit_note, adjustment, opening) and
  the stock ledger report links to the source document.
- `manage.py reconcile_stock` recomputes balances from the ledger and prints
  them — agreement with the query sums is asserted in tests.
- Views and other apps never write the ledger directly; only
  `inventory/services.py` creates movements (posting services wrap in
  `transaction.atomic()`; issues check for negative stock under lock).

## 3. BOM consumption and variance

- `planned_qty = bom_line.qty_per_batch × batches`, converted to the item's
  stock UOM.
- `expected_output = bom.expected_yield × batches`.
- Consumption variance % = `(actual − planned) / planned × 100`.
- Yield variance % = `(good_output − expected) / expected × 100`.
- Flag when `abs(variance) > variance_tolerance_pct` (strictly greater, 3%).
  A line with no planned quantity (unplanned item) is always flagged.
- Wastage is recorded per line; rejected packets at product level.
- Run lines are posted when their actual quantity is entered (two-step flow:
  issue flour/oil/spice first, pouches and cartons at completion — no special
  case). Editing a posted run posts only the delta vs `posted_qty`.

## 4. Unit conversion

- Every item has a `stock_uom`; stored quantities are always in that unit
  (flour kg, oil L, pouches pieces, FG packets).
- Units carry `dimension` (mass/volume/count) and `to_base` (kg→1000 g,
  L→1000 ml). Conversion = `qty × from.to_base ÷ to.to_base`, same dimension
  only.
- Cartons: `Product.packs_per_carton` (20). Order lines may be entered in
  packets or cartons; converted to packets on save. 188 packets = 9.4 cartons
  → 9 cartons consumed, 8 loose packets tracked as packets.

## 5. Valuation and overhead allocation rule

- **WAC perpetual.** Raw/pack issues are valued at ledger-value ÷ ledger-qty
  at issue time. Purchase price changes are smoothed; no lot tracking.
  (FIFO alternative: flour 40 kg @ ₹42 = ₹1,680 → run cost ₹5,810, ≈₹30.90/
  packet — explained in README.)
- **Run material cost comes from the ledger issue values** — the sum of the
  run's RAW/PACK issue movements (issues negative, reversals positive), never
  `actual_qty × today's WAC`. A later purchase cannot change an old run's
  cost, and consuming an item to zero keeps the right value. The
  `PRODUCTION_OUTPUT` movement posts this material cost directly as the FG
  value (no per-packet rounding, so 4,055.00 stays 4,055.00).
- **FG ledger carries material plus direct overhead.** `complete_run` and
  `add_run_overhead` true the run's FG ledger value up to
  `material + direct overhead` with an idempotent value-only adjustment. The
  monthly pool (`MonthlyOverhead`) is allocated pro rata to each run's
  expected output weight in kg **in the costing report only** and is NOT
  posted to the ledger.
- **Cost per packet = (materials + overheads) / good packets** (188, not 200).
  Margin = selling price (pre-tax) − cost per packet. Standard cost per packet
  = BOM at current WAC / expected yield, shown beside actual cost.
- Editing a completed run stays COMPLETED: consumption deltas post only the
  difference vs `posted_qty`, output corrections post a value-0 quantity
  movement, and the FG value true-up runs afterwards (reason + audit entry
  required).

## 6. GST rounding rule

- Seller state from `Setting` (Tamil Nadu, 33). Place of supply = customer's
  state.
- Per line: `taxable = q2(qty × rate)`; `tax = q2(taxable × gst_rate/100)`.
- Intra-state: `cgst = q2(tax/2)`, `sgst = tax − cgst`. Inter-state: `igst = tax`.
- Invoice totals are the **sum of line values** — register, PDF and GST report
  always agree. Round-off to the nearest rupee is optional and shown
  separately. All rounding is ROUND_HALF_UP via one helper (`money.q2`).
- Numbering `INV/2026-27/0001` per financial year (April–March) from
  `DocSequence` under `select_for_update()` row lock — gapless. Credit notes
  `CN/2026-27/0001`.

## 7. Audit approach

- `AuditLog(user, timestamp, model, object_id, action, before_json,
  after_json)` written for create/update/cancel on orders, invoices, runs,
  BOMs, prices, purchases and all stock movements — via the model/services
  layer, not the DB.
- Posted invoices are never deleted; cancellation creates a credit note
  (optionally returning stock, one return movement per invoice line), the
  order is CANCELLED so its stock reservation is released, and payments
  already made become customer credit that can be applied to open invoices.
- An invoice can be dispatched only once (row lock + check), and every issue
  posting locks the item row and requires both the current balance and the
  as-of-date balance to stay non-negative.
- Outward-supply reports include every invoice dated in the period whatever
  its status — cancellations don't rewrite history; credit notes report on
  their own date (Less/Net rows in the GST summary).
- Client-supplied prices are ignored: the price always resolves server-side
  from the active `CustomerPrice` override or the product's `default_price`.
- Role access enforced in a single `permissions.py` decorator and queryset
  scoping — never by hiding menu items alone. One test per role asserts
  403/200 behaviour.
