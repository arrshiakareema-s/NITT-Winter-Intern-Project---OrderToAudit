"""
Reports: one module per report (section 10 of the plan).
Each module exposes build(from_date, to_date) -> (headers, rows).
"""

from decimal import Decimal
from django.db.models import Sum


# ---------- Sales register ----------

def sales_register(from_date=None, to_date=None):
    from apps.sales.models import Invoice
    qs = Invoice.objects.select_related('customer').filter(status=Invoice.Status.POSTED)
    if from_date:
        qs = qs.filter(date__gte=from_date)
    if to_date:
        qs = qs.filter(date__lte=to_date)
    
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
    inv_qs = Invoice.objects.filter(status=Invoice.Status.POSTED)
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
    
    sections['rate_wise'] = {
        'headers': ['GST Rate', 'Invoices Lines', 'Taxable', 'CGST', 'SGST', 'IGST', 'Total Tax'],
        'rows': [
            [rate, e['count'], e['taxable'], e['cgst'], e['sgst'], e['igst'],
             e['cgst'] + e['sgst'] + e['igst']]
            for rate, e in sorted(rate_map.items())
        ],
    }
    
    # B2B invoice list with GSTIN
    b2b = inv_qs.filter(customer__gstin__gt='').select_related('customer')
    sections['b2b'] = {
        'headers': ['Invoice No', 'Date', 'Customer', 'GSTIN', 'Taxable', 'CGST', 'SGST', 'IGST', 'Total'],
        'rows': [[i.number, i.date, i.customer.name, i.customer.gstin, i.taxable, i.cgst, i.sgst, i.igst, i.total] for i in b2b],
    }
    
    # B2C summary
    b2c = inv_qs.filter(customer__gstin='')
    sections['b2c'] = {
        'headers': ['Invoice No', 'Date', 'Customer', 'Taxable', 'Total'],
        'rows': [[i.number, i.date, i.customer.name, i.taxable, i.total] for i in b2c],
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

def stock_summary_report():
    from apps.inventory.selectors import get_stock_balance, get_stock_value
    from apps.inventory.models import StockMovement
    from apps.masters.models import Item
    from django.db.models import Sum
    
    headers = ['Item', 'Type', 'UOM', 'Opening', 'Receipts', 'Issues', 'Adjustments', 'Closing', 'Value']
    rows = []
    
    for item in Item.objects.filter(is_active=True).select_related('stock_uom'):
        moves = StockMovement.objects.filter(item=item)
        opening = moves.filter(movement_type=StockMovement.MovementType.OPENING).aggregate(t=Sum('qty'))['t'] or Decimal('0')
        receipts = moves.filter(movement_type=StockMovement.MovementType.PURCHASE).aggregate(t=Sum('qty'))['t'] or Decimal('0')
        issues = moves.filter(movement_type=StockMovement.MovementType.PRODUCTION_ISSUE).aggregate(t=Sum('qty'))['t'] or Decimal('0')
        adjustments = moves.filter(movement_type=StockMovement.MovementType.ADJUSTMENT).aggregate(t=Sum('qty'))['t'] or Decimal('0')
        closing = get_stock_balance(item)
        value = get_stock_value(item)
        rows.append([item.code, item.type, item.stock_uom.code, opening, receipts, issues, adjustments, closing, value])
    
    return headers, rows


def stock_ledger_report(item_id=None):
    from apps.masters.models import Item
    from apps.inventory.selectors import get_stock_ledger
    
    if not item_id:
        return ['Item', 'Date', 'Type', 'Qty In', 'Qty Out', 'Running Balance', 'Value', 'Source'], []
    
    item = Item.objects.get(pk=item_id)
    ledger = get_stock_ledger(item)
    
    headers = ['Date', 'Type', 'Qty In', 'Qty Out', 'Running Balance', 'Value', 'Source', 'Created By']
    rows = []
    for entry in ledger:
        mv = entry['movement']
        qty_in = mv.qty if mv.qty > 0 else Decimal('0')
        qty_out = abs(mv.qty) if mv.qty < 0 else Decimal('0')
        rows.append([mv.date, mv.get_movement_type_display(), qty_in, qty_out,
                     entry['running_balance'], mv.value,
                     f"{mv.get_source_type_display()}#{mv.source_id}", mv.created_by.username])
    return headers, rows


# ---------- Production report ----------

def production_report(from_date=None, to_date=None):
    from apps.production.models import ProductionRun
    runs = ProductionRun.objects.filter(status=ProductionRun.Status.COMPLETED).prefetch_related('lines__item')
    if from_date:
        runs = runs.filter(date__gte=from_date)
    if to_date:
        runs = runs.filter(date__lte=to_date)
    
    headers = ['Run', 'Date', 'Product', 'Expected Output', 'Good Output', 'Rejected',
               'Yield Var %', 'Flagged', 'Material Lines (Item: planned/actual/wastage/var%)']
    rows = []
    for run in runs:
        line_desc = '; '.join(
            f"{l.item.code}: {l.planned_qty}/{l.actual_qty}/{l.wastage_qty}/{l.variance_pct}%"
            for l in run.lines.all()
        )
        rows.append([run.code, run.date, run.product.item.name, run.expected_output,
                     run.good_output, run.rejected_output, run.get_yield_variance_pct(),
                     'YES' if (run.is_flagged or run.has_flagged_lines) else 'no', line_desc])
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