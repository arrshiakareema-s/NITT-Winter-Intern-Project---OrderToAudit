# Demo Script (8 minutes, benchmark order)

Video walkthrough: `docker compose up`, log in as each role.

| Time | Content |
| --- | --- |
| 0:00 | **20s architecture + roles.** One Django app, ledger-based stock, service layer, 6 role logins on screen. |
| 0:20 | **Production.** Login `production`. Purchase entry: 60 kg flour @ ₹45 (Supplier S1). New run: Murukku 200g, 1 batch → planned figures appear from BOM. Start run. Issue materials: flour 40, oil 10.5, spice 1.2. Complete: good 188, rejected 12, pouches 194 (wastage 6), cartons 9, labour 1200 + power 600. Show run detail: −6% yield flagged, oil +5% flagged, pouch −3.0% not flagged, carton −10% flagged. Show stock: flour 120, oil 19.5, spice 3.8, pouches 306, cartons 21, FG 238. |
| 2:30 | **Mobile.** Login `salesman_a` (narrow the window to phone width). New order: Retailer A, 150 packets, steppers + running total, submit in under a minute. My Orders shows status SUBMITTED. |
| 3:15 | **Admin.** Login `admin`. Inbox → order detail: on hand 238, reserved, available, shortage badge. Approve. Create GST invoice: 7,500 + 187.50 CGST + 187.50 SGST = 7,875. Open the PDF (HSN, tax columns, amount in words, bank details, signature). Dispatch with vehicle no → FG now 88. WhatsApp share button. |
| 4:15 | **Mobile.** Login `salesman_b`. Order 120 packets for Distributor B (Karnataka). Admin inbox shows shortage 32 and IGST preview ₹300. Put on hold with reason. |
| 5:00 | **Payments.** Admin → payment entry: ₹4,000 UPI for Retailer A (auto-allocated). Customer ledger: outstanding ₹3,875 with ageing buckets. |
| 5:30 | **Overheads & costing.** Production → overhead entry (or completed-run overheads). Costing screens: materials 4,055 + 1,800 overheads = 5,855; cost/packet ₹31.14; margin ₹18.86 (37.7%); standard cost beside actual. State the allocation rule (pool pro rata by output kg). |
| 6:00 | **Reports.** Login `accountant`. Stock ledger (running balance, source links), GST summary (rate-wise, B2B, HSN, credit notes, counts), production report (planned/actual/wastage/variance), cost per packet. Export one report as XLSX/CSV/PDF. |
| 6:50 | **Stretch (fast).** Invoice page: batches picked FEFO (opening 50, then run batch). Plan screen: 32 short → make 1 batch. Generate IRN (mock IRP). Hub: download the month's audit pack and Tally XML. Production screen in தமிழ். Salesman Visits: GPS check-in. |
| 7:15 | **Audit & controls.** Audit log page (every create/update/cancel). Cancel the invoice → credit note CN/2026-27/0001, stock returned. Attempt the same page as `production` → 403. Close. |
