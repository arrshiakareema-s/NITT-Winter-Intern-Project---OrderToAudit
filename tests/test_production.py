"""
Production tests: planned quantities, variance/flags, delta posting.
"""

import datetime
from decimal import Decimal

import pytest

from apps.core.models import Setting
from apps.production.models import ProductionRun, ProductionRunLine, RunOverhead
from apps.production import services as production_services
from apps.inventory.selectors import get_stock_balance


class TestPlannedQuantities:
    def test_planned_scales_with_batches(self, product, bom, users, benchmark_date):
        run = production_services.create_run(
            product=product, bom=bom, user=users['production'],
            date=benchmark_date, batches=Decimal('2'),
        )
        
        lines = {line.item.code: line for line in run.lines.all()}
        assert lines['RM-FLOUR'].planned_qty == Decimal('80')      # 40 x 2
        assert lines['RM-OIL'].planned_qty == Decimal('20')        # 10 x 2
        assert lines['RM-SPICE'].planned_qty == Decimal('2.4')     # 1.2 x 2
        assert lines['PK-POUCH'].planned_qty == Decimal('400')     # 200 x 2
        assert lines['PK-CARTON'].planned_qty == Decimal('20')     # 10 x 2
        assert run.expected_output == Decimal('400')               # 200 x 2
    
    def test_half_batch(self, product, bom, users, benchmark_date):
        run = production_services.create_run(
            product=product, bom=bom, user=users['production'],
            date=benchmark_date, batches=Decimal('0.5'),
        )
        
        lines = {line.item.code: line for line in run.lines.all()}
        assert lines['RM-FLOUR'].planned_qty == Decimal('20')
        assert run.expected_output == Decimal('100')


class TestVariance:
    def test_variance_computation(self, product, bom, users, benchmark_date):
        run = production_services.create_run(
            product=product, bom=bom, user=users['production'],
            date=benchmark_date, batches=Decimal('1'),
        )
        
        line = run.lines.get(item__code='RM-FLOUR')
        line.actual_qty = Decimal('40')  # 0% variance
        line.compute_variance()
        assert line.variance_pct == Decimal('0.00')
        assert not line.flagged
    
    def test_oil_variance_positive_flagged(self, product, bom, users, benchmark_date):
        run = production_services.create_run(
            product=product, bom=bom, user=users['production'],
            date=benchmark_date, batches=Decimal('1'),
        )
        
        line = run.lines.get(item__code='RM-OIL')
        line.actual_qty = Decimal('10.5')  # +5%
        line.compute_variance()
        assert line.variance_pct == Decimal('5.00')
        assert line.flagged
    
    def test_negative_variance_flagged(self, product, bom, users, benchmark_date):
        run = production_services.create_run(
            product=product, bom=bom, user=users['production'],
            date=benchmark_date, batches=Decimal('1'),
        )
        
        line = run.lines.get(item__code='PK-CARTON')
        line.actual_qty = Decimal('9')  # -10%
        line.compute_variance()
        assert line.variance_pct == Decimal('-10.00')
        assert line.flagged  # negative variances flagged too
    
    def test_exact_3_percent_boundary_not_flagged(self, product, bom, users, benchmark_date):
        """Tolerance is strictly greater than 3% - exactly 3% is NOT flagged."""
        run = production_services.create_run(
            product=product, bom=bom, user=users['production'],
            date=benchmark_date, batches=Decimal('1'),
        )
        
        # Pouch: planned 200, actual 194 → -3.0% exactly
        line = run.lines.get(item__code='PK-POUCH')
        line.actual_qty = Decimal('194')
        line.compute_variance()
        assert line.variance_pct == Decimal('-3.00')
        assert not line.flagged, "Exactly 3% must NOT be flagged (strictly greater rule)"
    
    def test_unplanned_item_always_flagged(self, product, bom, users, benchmark_date):
        run = production_services.create_run(
            product=product, bom=bom, user=users['production'],
            date=benchmark_date, batches=Decimal('1'),
        )
        
        line = run.lines.get(item__code='RM-FLOUR')
        line.planned_qty = Decimal('0')  # no planned quantity
        line.actual_qty = Decimal('1')
        line.save(update_fields=['planned_qty'])
        line.compute_variance()
        assert line.flagged


class TestRunFlow:
    def test_two_step_issue_flow(self, seeded, benchmark_date):
        """Issue flour, oil, spice first; pouches and cartons at completion."""
        data = seeded
        users = data['users']
        product = data['product']
        bom = data['bom']
        
        run = production_services.create_run(
            product=product, bom=bom, user=users['production'],
            date=benchmark_date, batches=Decimal('1'),
        )
        production_services.start_run(run, users['production'])
        
        # Step 1: issue flour, oil, spice only
        production_services.issue_materials(run, users['production'], {
            data['items']['RM-FLOUR'].id: Decimal('40'),
            data['items']['RM-OIL'].id: Decimal('10.5'),
            data['items']['RM-SPICE'].id: Decimal('1.2'),
        })
        
        # Only 3 lines posted
        flour_line = run.lines.get(item__code='RM-FLOUR')
        pouch_line = run.lines.get(item__code='PK-POUCH')
        assert flour_line.posted_qty == Decimal('40')
        assert pouch_line.posted_qty == Decimal('0')
        
        # Step 2: complete with packaging
        production_services.complete_run(
            run, users['production'],
            good_output=Decimal('188'),
            rejected_output=Decimal('12'),
            actual_qty_by_item={
                data['items']['RM-FLOUR'].id: Decimal('40'),
                data['items']['RM-OIL'].id: Decimal('10.5'),
                data['items']['RM-SPICE'].id: Decimal('1.2'),
                data['items']['PK-POUCH'].id: Decimal('194'),
                data['items']['PK-CARTON'].id: Decimal('9'),
            },
            wastage_by_item={data['items']['PK-POUCH'].id: Decimal('6')},
        )
        
        run.refresh_from_db()
        assert run.status == ProductionRun.Status.COMPLETED
        
        pouch_line.refresh_from_db()
        assert pouch_line.posted_qty == Decimal('194')
        assert pouch_line.wastage_qty == Decimal('6')
        
        # FG: 50 + 188 = 238
        assert get_stock_balance(data['items']['FG-MURUKKU']) == Decimal('238')
    
    def test_delta_posting_on_edit(self, seeded, benchmark_date):
        """Editing a posted run posts only the delta."""
        from apps.inventory.models import StockMovement
        from django.db.models import Sum
        
        data = seeded
        users = data['users']
        product = data['product']
        bom = data['bom']
        flour = data['items']['RM-FLOUR']
        
        run = production_services.create_run(
            product=product, bom=bom, user=users['production'],
            date=benchmark_date, batches=Decimal('1'),
        )
        production_services.complete_run(
            run, users['production'],
            good_output=Decimal('200'),
            rejected_output=Decimal('0'),
            actual_qty_by_item={
                flour.id: Decimal('40'),
                data['items']['RM-OIL'].id: Decimal('10'),
                data['items']['RM-SPICE'].id: Decimal('1.2'),
                data['items']['PK-POUCH'].id: Decimal('200'),
                data['items']['PK-CARTON'].id: Decimal('10'),
            },
        )
        
        flour_issues_before = StockMovement.objects.filter(
            item=flour, movement_type=StockMovement.MovementType.PRODUCTION_ISSUE,
        ).aggregate(total=Sum('qty'))['total']
        assert flour_issues_before == Decimal('-40')
        
        # Edit: flour actually consumed 42 kg
        production_services.edit_posted_run(run, users['production'], {
            flour.id: Decimal('42'),
        }, reason='flour remeasured')
        
        flour_issues_after = StockMovement.objects.filter(
            item=flour, movement_type=StockMovement.MovementType.PRODUCTION_ISSUE,
        ).aggregate(total=Sum('qty'))['total']
        assert flour_issues_after == Decimal('-42')  # only +2 delta posted
        
        flour_line = run.lines.get(item=flour)
        assert flour_line.posted_qty == Decimal('42')
        assert flour_line.actual_qty == Decimal('42')
        assert flour_line.variance_pct == Decimal('5.00')
        assert flour_line.flagged
    
    def test_run_costs(self, seeded, benchmark_date):
        """Full benchmark run cost calculation."""
        data = seeded
        users = data['users']
        product = data['product']
        bom = data['bom']
        
        # Purchase 60 kg flour @ 45 first
        from apps.inventory.models import StockMovement
        from apps.inventory import services as inv_services
        inv_services.post_movement(
            item=data['items']['RM-FLOUR'], date=benchmark_date,
            qty=Decimal('60'), value=Decimal('2700'),
            movement_type=StockMovement.MovementType.PURCHASE,
            source_type=StockMovement.SourceType.PURCHASE, source_id='test-pur',
            user=users['owner'],
        )
        
        run = production_services.create_run(
            product=product, bom=bom, user=users['production'],
            date=benchmark_date, batches=Decimal('1'),
        )
        production_services.complete_run(
            run, users['production'],
            good_output=Decimal('188'),
            rejected_output=Decimal('12'),
            actual_qty_by_item={
                data['items']['RM-FLOUR'].id: Decimal('40'),
                data['items']['RM-OIL'].id: Decimal('10.5'),
                data['items']['RM-SPICE'].id: Decimal('1.2'),
                data['items']['PK-POUCH'].id: Decimal('194'),
                data['items']['PK-CARTON'].id: Decimal('9'),
            },
            overheads=[
                {'kind': RunOverhead.Kind.LABOUR, 'amount': Decimal('1200.00')},
                {'kind': RunOverhead.Kind.POWER, 'amount': Decimal('600.00')},
            ],
        )
        
        run.refresh_from_db()
        assert run.get_material_cost() == Decimal('4055.00')
        assert run.get_overhead_cost() == Decimal('1800.00')
        assert run.get_total_cost() == Decimal('5855.00')
        assert run.get_cost_per_packet() == Decimal('31.1436')
        assert run.get_margin_per_packet() == Decimal('18.86')
        
        # Yield variance: 188 vs 200 = -6%
        assert run.get_yield_variance_pct() == Decimal('-6.00')
        assert run.is_flagged