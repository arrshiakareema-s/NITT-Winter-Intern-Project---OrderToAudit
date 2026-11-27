# Assumptions

Recorded per the build plan rule: where the brief is silent, the simplest
reasonable option was chosen and documented here.

## Valuation and costing
- **Weighted average, perpetual.** Raw and packaging items are valued at the
  moving weighted average cost computed from ledger value ÷ ledger quantity at
  the time of each issue. FG uses weighted average of run output value plus
  cost adjustments.
- **Run material cost is the sum of the run's ledger issue values** (never
  `actual × today's WAC`).
- **Overhead allocation.** Direct overheads are entered against a run. The
  monthly pool (`MonthlyOverhead`) is allocated pro rata to each run's
  expected output weight in kg (`expected_output × pack_size_g / 1000`) **in
  the costing report only**; the FG ledger carries material plus direct
  overhead.
- **Opening FG cost ₹30/packet is an assumption** — the brief gives none.
- **Cost per packet divides by good output** (188), not expected output (200).
  Damaged/rejected output and wastage are real cost and included in material
  cost.

## Units and packaging
- Finished goods are tracked in **packets**; cartons are packaging consumed in
  production and a display unit for order entry (converted to packets on save).
- All stored quantities are in the item's `stock_uom`; entry in other units of
  the same dimension is converted through `core/units.py`.

## Tolerance
- Variance flagging uses **strictly greater than** the tolerance (default 3%):
  exactly 3.00% is NOT flagged. Negative variances are flagged too.

## Sales flow
- **Dispatch moves stock, invoicing does not.** Stock is reserved on approval
  (available-to-promise = FG on hand − approved undispatched quantities).
- **Client-supplied prices are ignored.** The price always resolves
  server-side: an active `CustomerPrice` (price list active and in its
  effective window) wins, otherwise the product's `default_price`.
  `PriceList` has no per-product lines, so customer prices are the only
  override.
- **An invoice cannot be dispatched twice** (row lock + existing-dispatch
  check).
- **Credit from cancelled invoices is held as customer credit**: payments
  allocated to a cancelled invoice become unallocated and can be applied to
  the customer's open invoices (oldest first).
- **The public share link expires after 7 days** (signed token; 404 for a
  bad signature, 410 when expired).
- **Partial dispatch is not built** — the approve-available-only flow covers
  the shortage case; returns are supported only through credit notes.
- Payments are allocated to invoices (default oldest first). Unallocated
  advance receipts are not supported.
- The WhatsApp share link is a `wa.me` text link (URL-encoded, with the
  customer's phone as `91XXXXXXXXXX` when present) pointing at the signed,
  expiring invoice PDF; a `mailto:` link is also provided.

## GST / statutory data
- Dummy GSTINs (`33AAAAA0000A1Z5` seller etc.), HSN `21069099` and 5% GST are
  **for this exercise only** and must be verified for real use.
- Invoice totals are the exact sum of line values; an optional round-off line
  to the nearest rupee is shown separately (not applied by default).

## Seed
- Benchmark opening stock is dated 30 days before the benchmark date
  (2026-11-01) so ageing buckets are sane.
- `seed_benchmark` is idempotent: it skips opening-stock posting if OPENING
  movements already exist.
