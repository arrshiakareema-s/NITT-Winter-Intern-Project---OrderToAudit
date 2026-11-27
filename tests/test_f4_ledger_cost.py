"""
F4 tests: run material cost comes from ledger issue values, not today's WAC.
(Rename to test_f4_ledger_cost.py when F4 code lands.)
"""

import datetime
from decimal import Decimal

import pytest
from django.db.models import Sum

from apps.inventory.models import StockMovement
from apps.inventory import services as inv_services
from apps.production.models import ProductionRun
from apps.core.management.commands.run_benchmark import run_benchmark


@pytest.fixture
def benchmark_ready(seeded):
    """Partial seeded fixture plus the Supplier the benchmark needs."""
    from apps.masters.models import Supplier
    Supplier.objects.get_or_create(
        name='Supplier S1',
        defaults={'gstin': '33DDDDD3333D1Z8', 'state_code': '33'},
    )
    return seeded


def _fg_run_value(run):
    """Total FG ledger value posted for a run (output + adjustments)."""
    from apps.inventory.models import StockMovement as SM
    total = SM.objects.filter(
        item=run.product.item,
        source_type='production_run',
        source_id=str(run.id),
    ).aggregate(v=Sum('value'))['v'] or Decimal('0')
    return total


class TestMaterialCostFromLedger:
    def test_later_purchase_does_not_change_run_cost(self, benchmark_ready, benchmark_date):
        """Benchmark run, then buy flour at 60/kg: run cost stays 4,055.00."""
        seeded = benchmark_ready
        run_benchmark()
        run = ProductionRun.objects.order_by('-id').first()
        assert run.get_material_cost() == Decimal('4055.00')
        
        # Later purchase at a different rate
        from apps.masters.models import Unit, Item
        from apps.inventory import services as inv_services
        flour = Item.objects.get(code='RM-FLOUR')
        inv_services.post_movement(
            item=flour,
            date=benchmark_date + datetime.timedelta(days=5),
            qty=Decimal('60'), value=Decimal('3600'),  # 60 @ 60
            movement_type=StockMovement.MovementType.PURCHASE,
            source_type=StockMovement.SourceType.PURCHASE,
            source_id='late-pur',
            user=seeded['users']['owner'],
        )
        
        # Cost unchanged; today's WAC has moved
        run.refresh_from_db()
        assert run.get_material_cost() == Decimal('4055.00')
        from apps.inventory.selectors import get_item_wac
        assert get_item_wac(flour) != Decimal('43.1250')
    
    def test_item_consumed_to_zero_still_costs_right(self, seeded, benchmark_date):
        """Consuming an item to zero stock keeps the correct issue value."""
        data = seeded
        users = data['users']
        from apps.production import services as production_services
        
        run = production_services.create_run(
            product=data['product'], bom=data['bom'],
            user=users['production'], date=benchmark_date, batches=Decimal('1'),
        )
        production_services.complete_run(
            run, users['production'],
            good_output=Decimal('200'), rejected_output=Decimal('0'),
            actual_qty_by_item={
                data['items']['RM-FLOUR'].id: Decimal('40'),
                data['items']['RM-OIL'].id: Decimal('10'),
                data['items']['RM-SPICE'].id: Decimal('5'),   # consumes ALL spice
                data['items']['PK-POUCH'].id: Decimal('200'),
                data['items']['PK-CARTON'].id: Decimal('10'),
            },
        )
        
        from apps.inventory.selectors import get_stock_balance
        spice = data['items']['RM-SPICE']
        assert get_stock_balance(spice) == Decimal('0')
        
        # 40*42 + 10*140 + 5*200 + 200*2.50 + 10*15 = 1680+1400+1000+500+150
        assert run.get_material_cost() == Decimal('4730.00')
    
    def test_fg_ledger_value_exact(self, benchmark_ready, benchmark_date):
        """FG value for the benchmark run: 4,055.00 output + 1,800 overheads."""
        run_benchmark()
        run = ProductionRun.objects.order_by('-id').first()
        
        output_value = StockMovement.objects.filter(
            item=run.product.item,
            source_type='production_run', source_id=str(run.id),
            movement_type=StockMovement.MovementType.PRODUCTION_OUTPUT,
        ).aggregate(v=Sum('value'))['v'] or Decimal('0')
        assert output_value == Decimal('4055.00')
        
        # Overheads posted as COST_ADJUSTMENT on top
        assert _fg_run_value(run) == Decimal('5855.00')