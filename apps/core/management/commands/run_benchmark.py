"""
Run benchmark steps 1-8 through the services and print results table.
"""

import datetime
from decimal import Decimal
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.core.models import Setting
from apps.masters.models import Unit, Item, Product, Customer, Supplier, Bom
from apps.core.management.commands.seed_benchmark import BENCHMARK_DATE
from apps.purchasing import services as purchasing_services
from apps.production import services as production_services
from apps.sales import services as sales_services
from apps.inventory.selectors import get_stock_balance, get_item_wac
from apps.costing import services as costing_services
from apps.production.models import ProductionRun, RunOverhead


class Command(BaseCommand):
    help = 'Execute benchmark steps 1-8 and print results table'

    def add_arguments(self, parser):
        parser.add_argument('--fresh', action='store_true',
                            help='Delete benchmark-created documents (purchases, runs, orders, '
                                 'invoices, dispatches, payments, credit notes and all non-opening '
                                 'movements) before running.')

    def handle(self, *args, **options):
        if options['fresh']:
            reset_benchmark()
        results = run_benchmark()
        print_results(results)


def reset_benchmark():
    """Remove benchmark-generated documents, keeping masters and opening stock."""
    from apps.sales.models import (Order, Invoice, CreditNote, Dispatch, Payment, PaymentAllocation)
    from apps.production.models import ProductionRun, ProductionRunLine, RunOverhead, MonthlyOverhead
    from apps.purchasing.models import Purchase, PurchaseLine
    from apps.inventory.models import StockMovement
    from apps.core.models import DocSequence, AuditLog

    from apps.integrations.models import EInvoice
    from apps.inventory.models import Batch

    EInvoice.objects.all().delete()
    PaymentAllocation.objects.all().delete()
    Payment.objects.all().delete()
    CreditNote.objects.all().delete()
    Dispatch.objects.all().delete()
    Invoice.objects.all().delete()
    Order.objects.all().delete()
    RunOverhead.objects.all().delete()
    ProductionRunLine.objects.all().delete()
    ProductionRun.objects.all().delete()
    MonthlyOverhead.objects.all().delete()
    PurchaseLine.objects.all().delete()
    Purchase.objects.all().delete()
    # Keep OPENING movements; delete the rest (ledger stays consistent)
    StockMovement.objects.exclude(movement_type=StockMovement.MovementType.OPENING).delete()
    Batch.objects.filter(movements__isnull=True).delete()
    DocSequence.objects.all().delete()
    AuditLog.objects.all().delete()
    from django.db import connection
    if connection.vendor == 'sqlite':
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM sqlite_sequence;")


def run_benchmark() -> dict:
    """Execute benchmark steps and return results. Used by command and tests."""
    from apps.core.management.commands.seed_benchmark import get_benchmark_users
    
    users = get_benchmark_users()
    owner = users['owner']
    admin = users['admin']
    production_user = users['production']
    salesman_a = users['salesman_a']
    salesman_b = users['salesman_b']
    
    date = BENCHMARK_DATE
    
    flour = Item.objects.get(code='RM-FLOUR')
    oil = Item.objects.get(code='RM-OIL')
    spice = Item.objects.get(code='RM-SPICE')
    pouch = Item.objects.get(code='PK-POUCH')
    carton = Item.objects.get(code='PK-CARTON')
    murukku_item = Item.objects.get(code='FG-MURUKKU')
    murukku = Product.objects.get(item=murukku_item)
    retailer_a = Customer.objects.get(name='Retailer A')
    distributor_b = Customer.objects.get(name='Distributor B')
    supplier = Supplier.objects.get(name='Supplier S1')
    bom = Bom.objects.get(product=murukku, version=1, is_active=True)
    
    kg = Unit.objects.get(code='kg')
    litre = Unit.objects.get(code='L')
    piece = Unit.objects.get(code='piece')
    
    results = {}
    
    # ---- Step 1: Purchase 60 kg flour @ 45 ----
    purchase = purchasing_services.create_purchase(
        supplier=supplier,
        date=date,
        user=production_user,
        bill_no='BILL-001',
        lines=[{'item': flour, 'qty': Decimal('60'), 'uom': kg, 'rate': Decimal('45.00')}],
    )
    flour_wac = get_item_wac(flour, as_of_date=date)
    results['flour_wac'] = flour_wac
    results['flour_wac_expected'] = Decimal('43.125')
    
    # ---- Step 2: Create production run ----
    run = production_services.create_run(
        product=murukku,
        bom=bom,
        user=production_user,
        date=date,
        batches=Decimal('1'),
    )
    run = production_services.start_run(run, production_user)
    
    # ---- Step 3: Issue materials (flour, oil, spice first) ----
    production_services.issue_materials(run, production_user, {
        flour.id: Decimal('40'),
        oil.id: Decimal('10.5'),  # +5% variance
        spice.id: Decimal('1.2'),
    })
    
    # ---- Step 4: Complete run (pouches and cartons at completion) ----
    production_services.complete_run(
        run, production_user,
        good_output=Decimal('188'),
        rejected_output=Decimal('12'),
        actual_qty_by_item={
            flour.id: Decimal('40'),
            oil.id: Decimal('10.5'),
            spice.id: Decimal('1.2'),
            pouch.id: Decimal('194'),  # 188 + 6 damaged
            carton.id: Decimal('9'),   # 9.4 → 9 cartons
        },
        overheads=[
            {'kind': RunOverhead.Kind.LABOUR, 'amount': Decimal('1200.00')},
            {'kind': RunOverhead.Kind.POWER, 'amount': Decimal('600.00')},
        ],
        wastage_by_item={pouch.id: Decimal('6')},
    )
    
    run.refresh_from_db()
    
    # Closing balances
    results['flour_closing'] = get_stock_balance(flour, as_of_date=date)
    results['oil_closing'] = get_stock_balance(oil, as_of_date=date)
    results['spice_closing'] = get_stock_balance(spice, as_of_date=date)
    results['pouch_closing'] = get_stock_balance(pouch, as_of_date=date)
    results['carton_closing'] = get_stock_balance(carton, as_of_date=date)
    results['fg_after_run'] = get_stock_balance(murukku_item, as_of_date=date)
    
    # Variances
    yield_var = run.get_yield_variance_pct()
    results['yield_variance'] = yield_var
    results['yield_flagged'] = abs(yield_var) > Setting.get_solo().variance_tolerance_pct
    
    line_variances = {}
    for line in run.lines.all():
        line_variances[line.item.code] = (line.variance_pct, line.flagged)
    results['line_variances'] = line_variances
    
    # ---- Step 5: Salesman A order 150 packets ----
    order_a = sales_services.create_order(
        customer=retailer_a,
        salesman=salesman_a,
        date=date,
        lines=[{'product': murukku, 'uom': 'PACKET', 'qty': Decimal('150'), 'price': Decimal('50.00')}],
        user=salesman_a,
    )
    sales_services.approve_order(order_a, admin)
    
    # ---- Step 6: Invoice and dispatch ----
    invoice_a = sales_services.create_invoice(order_a, admin, date=date)
    dispatch_a = sales_services.create_dispatch(invoice_a, admin, date=date, vehicle_no='TN45AB1234')
    
    results['fg_after_dispatch'] = get_stock_balance(murukku_item, as_of_date=date)
    results['invoice_a_number'] = invoice_a.number
    results['invoice_a_taxable'] = invoice_a.taxable
    results['invoice_a_cgst'] = invoice_a.cgst
    results['invoice_a_sgst'] = invoice_a.sgst
    results['invoice_a_total'] = invoice_a.total
    
    # ---- Step 7: Payment 4,000 ----
    payment = sales_services.create_payment(
        customer=retailer_a,
        date=date,
        amount=Decimal('4000.00'),
        user=admin,
        mode='UPI',
        reference='UPI-123',
    )
    results['retailer_a_outstanding'] = sales_services.get_customer_outstanding(retailer_a)
    
    # ---- Step 8: Salesman B order 120 for Distributor B (shortage) ----
    order_b = sales_services.create_order(
        customer=distributor_b,
        salesman=salesman_b,
        date=date,
        lines=[{'product': murukku, 'uom': 'PACKET', 'qty': Decimal('120'), 'price': Decimal('50.00')}],
        user=salesman_b,
    )
    
    from apps.inventory.selectors import get_available_to_promise
    available_b = get_available_to_promise(murukku)
    results['distributor_b_available'] = available_b
    results['distributor_b_ordered'] = Decimal('120')
    results['distributor_b_shortage'] = Decimal('120') - available_b
    
    # Tax preview (IGST for Karnataka)
    from apps.sales.tax import compute_tax_preview
    preview = compute_tax_preview(distributor_b, Decimal('6000.00'))
    results['distributor_b_igst_preview'] = preview
    
    # Hold the order due to shortage
    sales_services.hold_order(order_b, admin, f'Shortage: 32 packets')
    results['order_b_status'] = order_b.status
    
    # ---- Step 9: Costing ----
    cost_breakdown = costing_services.get_run_cost_breakdown(run)
    results['run_material_cost'] = run.get_material_cost()
    results['run_overhead_cost'] = run.get_overhead_cost()
    results['run_total_cost'] = run.get_total_cost()
    results['cost_per_packet'] = run.get_cost_per_packet()
    results['margin_per_packet'] = run.get_margin_per_packet()
    
    # ---- Stretch: FEFO batch picks and production plan ----
    from apps.inventory.models import StockMovement
    picks = StockMovement.objects.filter(
        movement_type=StockMovement.MovementType.SALE_DISPATCH, item=murukku.item,
    ).select_related('batch').order_by('id')
    results['dispatch_batches'] = [
        (m.batch.batch_no if m.batch else 'OPENING', -m.qty) for m in picks
    ]
    from apps.production.planning import get_production_plan
    plan = next(r for r in get_production_plan() if r['product'] == murukku)
    results['plan_shortfall'] = plan['shortfall']
    results['plan_batches'] = plan['batches']
    
    return results


def print_results(results: dict):
    """Print results table to stdout."""
    from django.core.management.base import OutputWrapper
    from apps.core.money import q2
    import sys
    
    out = OutputWrapper(sys.stdout)
    
    table = [
        ('Check', 'Expected', 'Actual', 'Pass'),
        ('Flour closing', '120 kg', f"{results['flour_closing']} kg", 
         results['flour_closing'] == Decimal('120')),
        ('Oil closing', '19.5 L', f"{results['oil_closing']} L",
         results['oil_closing'] == Decimal('19.5')),
        ('Spice mix closing', '3.8 kg', f"{results['spice_closing']} kg",
         results['spice_closing'] == Decimal('3.8')),
        ('Pouches closing', '306', f"{results['pouch_closing']}",
         results['pouch_closing'] == Decimal('306')),
        ('Cartons closing', '21', f"{results['carton_closing']}",
         results['carton_closing'] == Decimal('21')),
        ('FG after run', '238', f"{results['fg_after_run']}",
         results['fg_after_run'] == Decimal('238')),
        ('FG after Retailer A dispatch', '88', f"{results['fg_after_dispatch']}",
         results['fg_after_dispatch'] == Decimal('88')),
        ('Yield variance', '-6% flagged', f"{results['yield_variance']}% flagged={results['yield_flagged']}",
         results['yield_variance'] == Decimal('-6.00') and results['yield_flagged']),
        ('Retailer A invoice', '7875.00', f"{results['invoice_a_total']}",
         results['invoice_a_total'] == Decimal('7875.00')),
        ('Retailer A outstanding after 4000', '3875.00', f"{results['retailer_a_outstanding']}",
         results['retailer_a_outstanding'] == Decimal('3875.00')),
        ('Distributor B shortage', '32', f"{results['distributor_b_shortage']}",
         results['distributor_b_shortage'] == Decimal('32')),
        ('WAC flour', '43.125', f"{results['flour_wac']}",
         results['flour_wac'] == Decimal('43.125')),
        ('Run material cost', '4055.00', f"{results['run_material_cost']}",
         results['run_material_cost'] == Decimal('4055.00')),
        ('Run total cost', '5855.00', f"{results['run_total_cost']}",
         results['run_total_cost'] == Decimal('5855.00')),
        ('Cost per packet', '31.14', f"{results['cost_per_packet']}",
         q2(results['cost_per_packet']) == Decimal('31.14')),
        ('Margin per packet', '18.86', f"{results['margin_per_packet']}",
         results['margin_per_packet'] == Decimal('18.86')),
        ('FEFO picks for Retailer A', 'opening 50, then run batch 100',
         ', '.join(f"{b}:{q}" for b, q in results['dispatch_batches']),
         [q for _, q in results['dispatch_batches']] == [Decimal('50'), Decimal('100')]),
        ('Plan for Distributor B shortfall', '32 short -> 1 batch',
         f"{results['plan_shortfall']} short -> {results['plan_batches']} batch",
         results['plan_batches'] == Decimal('1')),
    ]
    
    for row in table:
        out.write(f"{row[0]:<35} {row[1]:<20} {row[2]:<25} {'✓' if row[3] else '✗'}")
    
    passes = sum(1 for row in table if row[3])
    out.write(f"\n{passes}/{len(table)} checks passed")