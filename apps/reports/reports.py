"""
Reports: one module per report (section 10 of the plan).
Each module exposes build(from_date, to_date) -> (headers, rows).
"""

from decimal import Decimal
from django.db.models import Sum


# ---------- Sales register ----------

def sales_register(from_date=None, to_date=None):
    from apps.sales.models import Invoice
    # Every invoice dated in the period, whatever its status — cancellations
    # don't rewrite history; the Status column carries the outcome.
    qs = Invoice.objects.select_related('customer')
    if from_date:
        qs = qs.filter(date__gte=from_date)
    if to_date:
        qs = qs.filter(date__lte=to_date)
    qs = qs.order_by('date', 'id')
    
    headers = ['Invoice No', 'Date', 'Customer', 'GSTIN', 'Taxable', 'CGST', 'SGST', 'IGST', 'Total', 'Status']
    rows = [[i.number, i.date, i.customer.name, i.customer.gstin, i.taxable, i.cgst, i.sgst, i.igst, i.total, i.status] for i in qs]
    return headers, rows


def customer_wise_sales(from_date=None, to_date=None):
    from apps.sales.models import Invoice
    qs = Invoice.objects.select_related('customer').filter(status=Invoice.Status.POSTED)
    if from_date:
        qs = qs.filter(date__gte=from_date)
    if to_date:
        qs = qs.filter(date__lte=to_date)
    
    by_customer = {}
    for inv in qs:
        entry = by_customer.setdefault(inv.customer.id, {
            'customer': inv.customer, 'value': Decimal('0'), 'qty': Decimal('0'), 'count': 0,
        })
        entry['value'] += inv.total
        entry['qty'] += sum((line.qty for line in inv.lines.all()), Decimal('0'))
        entry['count'] += 1
    
    headers = ['Customer', 'Invoices', 'Quantity', 'Value']
    rows = [[e['customer'].name, e['count'], e['qty'], e['value']] for e in by_customer.values()]
    rows.sort(key=lambda r: -r[3])
    return headers, rows


def product_wise_sales(from_date=None, to_date=None):
    from apps.sales.models import Invoice, InvoiceLine
    lines = InvoiceLine.objects.select_related('product__item', 'invoice').filter(
        invoice__status=Invoice.Status.POSTED,
    )
    if from_date:
        lines = lines.filter(invoice__date__gte=from_date)
    if to_date:
        lines = lines.filter(invoice__date__lte=to_date)
    
    by_product = {}
    for line in lines:
        entry = by_product.setdefault(line.product.id, {
            'product': line.product, 'qty': Decimal('0'), 'value': Decimal('0'),
        })
        entry['qty'] += line.qty
        entry['value'] += line.taxable
    
    headers = ['Product', 'Quantity', 'Taxable Value']
    rows = [[e['product'].item.name, e['qty'], e['value']] for e in by_product.values()]
    rows.sort(key=lambda r: -r[2])
    return headers, rows


# ---------- GST summary ----------

def gst_summary(from_date=None, to_date=None):
    from apps.sales.models import Invoice, CreditNote
    # Outward supplies: EVERY invoice dated in the period, whatever its
    # status (cancellations don't rewrite history). Credit notes are
    # reported on their own date.
    inv_qs = Invoice.objects.select_related('customer')
    cn_qs = CreditNote.objects.filter(status=CreditNote.Status.POSTED)
    if from_date:
        inv_qs = inv_qs.filter(date__gte=from_date)
        cn_qs = cn_qs.filter(date__gte=from_date)
    if to_date:
        inv_qs = inv_qs.filter(date__lte=to_date)
        cn_qs = cn_qs.filter(date__lte=to_date)
    
    sections = {}
    
    # Outward taxable and tax by rate (GSTR-3B 3.1(a) map)
    rate_map = {}
    for inv in inv_qs:
        for line in inv.lines.all():
            key = f"{line.gst_rate}%"
            entry = rate_map.setdefault(key, {
                'taxable': Decimal('0'), 'cgst': Decimal('0'),
                'sgst': Decimal('0'), 'igst': Decimal('0'), 'count': 0,
            })
            entry['taxable'] += line.taxable
            entry['cgst'] += line.cgst
            entry['sgst'] += line.sgst
            entry['igst'] += line.igst
            entry['count'] += 1
    
    rate_rows = [
        [rate, e['count'], e['taxable'], e['cgst'], e['sgst'], e['igst'],
         e['cgst'] + e['sgst'] + e['igst']]
        for rate, e in sorted(rate_map.items())
    ]
    
    # Less: credit notes (own date, all posted), then Net
    cn_total = cn_qs.aggregate(
        taxable=Sum('taxable'), cgst=Sum('cgst'), sgst=Sum('sgst'), igst=Sum('igst'),
    )
    cn_taxable = -(cn_total['taxable'] or Decimal('0'))
    cn_cgst = -(cn_total['cgst'] or Decimal('0'))
    cn_sgst = -(cn_total['sgst'] or Decimal('0'))
    cn_igst = -(cn_total['igst'] or Decimal('0'))
    
    less_row = ['Credit notes', cn_qs.count(), cn_taxable, cn_cgst, cn_sgst,
                cn_igst, cn_cgst + cn_sgst + cn_igst]
    
    net_taxable = sum((r[2] for r in rate_rows), Decimal('0')) + cn_taxable
    net_cgst = sum((r[3] for r in rate_rows), Decimal('0')) + cn_cgst
    net_sgst = sum((r[4] for r in rate_rows), Decimal('0')) + cn_sgst
    net_igst = sum((r[5] for r in rate_rows), Decimal('0')) + cn_igst
    net_row = ['Net', '', net_taxable, net_cgst, net_sgst, net_igst,
               net_cgst + net_sgst + net_igst]
    
    sections['rate_wise'] = {
        'headers': ['GST Rate', 'Invoices Lines', 'Taxable', 'CGST', 'SGST', 'IGST', 'Total Tax'],
        'rows': rate_rows + [less_row, net_row],
    }
    
    # B2B invoice list with GSTIN
    b2b = inv_qs.filter(customer__gstin__gt='')
    sections['b2b'] = {
        'headers': ['Invoice No', 'Date', 'Customer', 'GSTIN', 'Taxable', 'CGST', 'SGST', 'IGST', 'Total', 'Status'],
        'rows': [[i.number, i.date, i.customer.name, i.customer.gstin, i.taxable,
                  i.cgst, i.sgst, i.igst, i.total, i.status] for i in b2b],
    }
    
    # B2C summary
    b2c = inv_qs.filter(customer__gstin='')
    sections['b2c'] = {
        'headers': ['Invoice No', 'Date', 'Customer', 'Taxable', 'Total', 'Status'],
        'rows': [[i.number, i.date, i.customer.name, i.taxable, i.total, i.status] for i in b2c],
    }
    
    # HSN-wise summary
    hsn_map = {}
    for inv in inv_qs:
        for line in inv.lines.all():
            entry = hsn_map.setdefault(line.hsn, {'taxable': Decimal('0'), 'qty': Decimal('0')})
            entry['taxable'] += line.taxable
            entry['qty'] += line.qty
    sections['hsn'] = {
        'headers': ['HSN', 'Quantity', 'Taxable Value'],
        'rows': [[hsn, e['qty'], e['taxable']] for hsn, e in sorted(hsn_map.items())],
    }
    
    # Credit notes
    sections['credit_notes'] = {
        'headers': ['CN No', 'Date', 'Invoice', 'Customer', 'Reason', 'Taxable', 'CGST', 'SGST', 'IGST', 'Total'],
        'rows': [[cn.number, cn.date, cn.invoice.number, cn.invoice.customer.name, cn.reason,
                  cn.taxable, cn.cgst, cn.sgst, cn.igst, cn.total] for cn in cn_qs],
    }
    
    # Document counts
    sections['counts'] = {
        'headers': ['Document', 'Count'],
        'rows': [
            ['B2B Invoices', b2b.count()],
            ['B2C Invoices', b2c.count()],
            ['Credit Notes', cn_qs.count()],
            ['Total Invoices', inv_qs.count()],
        ],
    }
    
    return sections


# ---------- Purchase register ----------

def purchase_register(from_date=None, to_date=None):
    from apps.purchasing.models import Purchase, PurchaseLine
    lines = PurchaseLine.objects.select_related('purchase__supplier', 'item', 'uom')
    if from_date:
        lines = lines.filter(purchase__date__gte=from_date)
    if to_date:
        lines = lines.filter(purchase__date__lte=to_date)
    
    headers = ['Purchase No', 'Date', 'Supplier', 'Bill No', 'Item', 'Qty', 'UOM', 'Rate', 'Value']
    rows = [[l.purchase.number, l.purchase.date, l.purchase.supplier.name, l.purchase.bill_no,
             l.item.code, l.qty, l.uom.code, l.rate, l.get_value()] for l in lines]
    return headers, rows


# ---------- Stock summary / ledger ----------

def stock_summary_report(from_date=None, to_date=None):
    from apps.inventory.models import StockMovement
    from apps.masters.models import Item
    
    EXCLUDED = [StockMovement.MovementType.ADJUSTMENT, StockMovement.MovementType.REVERSAL]
    
    headers = ['Item', 'Type', 'UOM', 'Opening', 'Receipts', 'Issues',
               'Adjustments', 'Closing', 'Value', 'Check']
    rows = []
    
    for item in Item.objects.filter(is_active=True).select_related('stock_uom'):
        upto = StockMovement.objects.filter(item=item)
        if to_date:
            upto = upto.filter(date__lte=to_date)
        
        period = upto
        if from_date:
            period = period.filter(date__gte=from_date)
        
        opening = Decimal('0')
        if from_date:
            opening = upto.filter(date__lt=from_date).aggregate(t=Sum('qty'))['t'] or Decimal('0')
        
        receipts = period.exclude(movement_type__in=EXCLUDED).filter(qty__gt=0).aggregate(t=Sum('qty'))['t'] or Decimal('0')
        issues = period.exclude(movement_type__in=EXCLUDED).filter(qty__lt=0).aggregate(t=Sum('qty'))['t'] or Decimal('0')
        issues = -issues  # shown as positive numbers
        adjustments = period.filter(movement_type__in=EXCLUDED).aggregate(t=Sum('qty'))['t'] or Decimal('0')
        
        closing = upto.aggregate(t=Sum('qty'))['t'] or Decimal('0')
        value = upto.aggregate(t=Sum('value'))['t'] or Decimal('0')
        
        # Identity: opening + receipts - issues +/- adjustments = closing
        check = opening + receipts - issues + adjustments - closing
        
        rows.append([item.code, item.type, item.stock_uom.code,
                     opening, receipts, issues, adjustments, closing, value, check])
    
    return headers, rows


def stock_ledger_report(item_id=None, from_date=None, to_date=None):
    """
    Every movement with its running balance and source document.
    One item when ``item_id`` is given, otherwise every item (grouped by
    item, each with its own opening line and running balance).
    """
    from apps.inventory.models import StockMovement
    from apps.masters.models import Item
    
    headers = ['Item', 'Date', 'Type', 'Batch', 'Qty In', 'Qty Out', 'Running Balance',
               'Value', 'Source', 'Created By']
    items = Item.objects.filter(pk=item_id) if item_id else Item.objects.filter(is_active=True)
    rows = []
    for item in items.order_by('type', 'code'):
        qs = StockMovement.objects.filter(item=item).select_related('created_by', 'batch')
        if from_date:
            qs = qs.filter(date__gte=from_date)
        if to_date:
            qs = qs.filter(date__lte=to_date)
        qs = qs.order_by('date', 'created_at', 'id')
        
        opening = Decimal('0')
        if from_date:
            opening = StockMovement.objects.filter(item=item, date__lt=from_date).aggregate(
                t=Sum('qty'))['t'] or Decimal('0')
        if opening != 0:
            rows.append([item.code, '', 'Opening balance', '', opening, Decimal('0'), opening,
                         '', '', ''])
        running = opening
        for mv in qs:
            running += mv.qty
            qty_in = mv.qty if mv.qty > 0 else Decimal('0')
            qty_out = abs(mv.qty) if mv.qty < 0 else Decimal('0')
            rows.append([item.code, mv.date, mv.get_movement_type_display(),
                         mv.batch.batch_no if mv.batch else '', qty_in, qty_out,
                         running, mv.value,
                         f"{mv.get_source_type_display()}#{mv.source_id}", mv.created_by.username])
    return headers, rows


# ---------- Batch & expiry ----------

def batch_stock_report(from_date=None, to_date=None):
    """Batch-wise FG stock with mfg/expiry dates and FEFO status, as of ``to_date``."""
    from apps.inventory.selectors import get_batch_stock_report
    headers = ['Item', 'Batch', 'Mfg Date', 'Expiry', 'Days Left', 'Qty', 'Status']
    rows = []
    for r in get_batch_stock_report(as_of_date=to_date):
        b = r['batch']
        rows.append([r['item'].code, b.batch_no if b else '(opening, no batch)',
                     b.mfg_date if b else '', b.expiry_date if b else '',
                     r['days_left'] if r['days_left'] is not None else '',
                     r['qty'], r['status']])
    return headers, rows


# ---------- Reorder / low stock ----------

def reorder_report(from_date=None, to_date=None):
    """
    Raw and packaging items at or below reorder level, plus what the open
    production plan still needs. Suggested purchase = (reorder level x 2)
    + planned requirement - on hand, never negative.
    """
    from apps.inventory.selectors import get_stock_balance
    from apps.masters.models import Item
    from apps.production.planning import get_material_requirements
    planned = {r['item'].id: r['required'] for r in get_material_requirements()}
    headers = ['Item', 'Name', 'UOM', 'On Hand', 'Reorder Level', 'Planned Need',
               'Suggested Purchase', 'Status']
    rows = []
    for item in Item.objects.filter(is_active=True).exclude(type=Item.Type.FG).select_related('stock_uom'):
        on_hand = get_stock_balance(item, to_date)
        need = planned.get(item.id, Decimal('0'))
        low = item.reorder_level > 0 and on_hand < item.reorder_level
        short_for_plan = need > on_hand
        suggested = max(item.reorder_level * 2 + need - on_hand, Decimal('0')) if (low or short_for_plan) else Decimal('0')
        status = 'SHORT FOR PLAN' if short_for_plan else ('REORDER' if low else 'OK')
        rows.append([item.code, item.name, item.stock_uom.code, on_hand, item.reorder_level,
                     need, suggested, status])
    return headers, rows


# ---------- Production report ----------

def production_report(from_date=None, to_date=None):
    from apps.production.models import ProductionRun
    runs = ProductionRun.objects.filter(status=ProductionRun.Status.COMPLETED).prefetch_related('lines__item')
    if from_date:
        runs = runs.filter(date__gte=from_date)
    if to_date:
        runs = runs.filter(date__lte=to_date)
    
    headers = ['Run', 'Date', 'Product', 'Item', 'Planned', 'Actual', 'Wastage',
               'Variance %', 'Flag', 'Expected output', 'Good output', 'Rejected',
               'Yield variance %', 'Yield flag']
    rows = []
    for run in runs:
        yield_var = run.get_yield_variance_pct()
        yield_flagged = 'YES' if run.is_flagged else 'no'
        for line in run.lines.all():
            rows.append([
                run.code, run.date, run.product.item.name,
                f"{line.item.code} - {line.item.name}",
                line.planned_qty, line.actual_qty, line.wastage_qty,
                line.variance_pct,
                'YES' if line.flagged else 'no',
                run.expected_output, run.good_output, run.rejected_output,
                yield_var, yield_flagged,
            ])
        if not run.lines.exists():
            rows.append([run.code, run.date, run.product.item.name, '',
                         0, 0, 0, 0, 'no',
                         run.expected_output, run.good_output, run.rejected_output,
                         yield_var, yield_flagged])
    return headers, rows


# ---------- Cost per packet ----------

def cost_report(from_date=None, to_date=None):
    from apps.costing.services import get_run_cost_breakdown
    from apps.production.models import ProductionRun
    runs = ProductionRun.objects.filter(status=ProductionRun.Status.COMPLETED)
    if from_date:
        runs = runs.filter(date__gte=from_date)
    if to_date:
        runs = runs.filter(date__lte=to_date)
    
    headers = ['Run', 'Product', 'Materials', 'Direct Overheads', 'Pool Share', 'Total Cost',
               'Good Output', 'Cost/Packet', 'Selling Price', 'Margin', 'Margin %']
    rows = []
    for run in runs:
        b = get_run_cost_breakdown(run)
        rows.append([run.code, run.product.item.name, b['materials'], b['direct_overheads'],
                     b['pool_share'], b['total'], run.good_output, b['cost_per_packet'],
                     b['selling_price'], b['margin'], b['margin_pct']])
    return headers, rows


# ---------- Collections and outstanding ----------

def collections_report(from_date=None, to_date=None):
    from apps.sales.models import Payment
    payments = Payment.objects.select_related('customer').prefetch_related('allocations__invoice')
    if from_date:
        payments = payments.filter(date__gte=from_date)
    if to_date:
        payments = payments.filter(date__lte=to_date)
    
    headers = ['Payment No', 'Date', 'Customer', 'Mode', 'Reference', 'Amount',
               'Allocated To', 'Unallocated']
    rows = []
    for p in payments:
        allocs = '; '.join(f"{a.invoice.number}: {a.amount}" for a in p.allocations.all())
        rows.append([p.number, p.date, p.customer.name, p.get_mode_display(), p.reference,
                     p.amount, allocs, p.get_unallocated()])
    return headers, rows


def outstanding_report():
    from apps.masters.models import Customer
    from apps.sales.services import (get_customer_outstanding, get_customer_ageing,
                                     get_customer_credit)
    
    headers = ['Customer', 'Type', 'Outstanding', 'Credit', '0-30', '31-60', '61-90', '90+']
    rows = []
    for customer in Customer.objects.filter(is_active=True):
        ageing = get_customer_ageing(customer)
        rows.append([customer.name, customer.get_type_display(), get_customer_outstanding(customer),
                     get_customer_credit(customer),
                     ageing['0-30'], ageing['31-60'], ageing['61-90'], ageing['90+']])
    rows.sort(key=lambda r: -r[2])
    return headers, rows