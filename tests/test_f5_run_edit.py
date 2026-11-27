"""
F5 tests: editing a completed run keeps it COMPLETED; FG value true-up.
(Rename to test_f5_run_edit.py when F5 code lands.)
"""

from decimal import Decimal

import pytest
from django.db.models import Sum

from apps.inventory.models import StockMovement
from apps.production import services as production_services
from apps.production.models import ProductionRun, RunOverhead
from apps.costing import services as costing_services
from apps.core.models import AuditLog
from apps.inventory.selectors import get_stock_balance


def _fg_run_value(run):
    return StockMovement.objects.filter(
        item=run.product.item,
        source_type='production_run', source_id=str(run.id),
    ).aggregate(v=Sum('value'))['v'] or Decimal('0')


def _make_run(seeded, benchmark_date, good_output='200'):
    data = seeded
    users = data['users']
    run = production_services.create_run(
        product=data['product'], bom=data['bom'],
        user=users['production'], date=benchmark_date, batches=Decimal('1'),
    )
    production_services.complete_run(
        run, users['production'],
        good_output=Decimal(good_output), rejected_output=Decimal('0'),
        actual_qty_by_item={
            data['items']['RM-FLOUR'].id: Decimal('40'),
            data['items']['RM-OIL'].id: Decimal('10'),
            data['items']['RM-SPICE'].id: Decimal('1.2'),
            data['items']['PK-POUCH'].id: Decimal('200'),
            data['items']['PK-CARTON'].id: Decimal('10'),
        },
        overheads=[{'kind': RunOverhead.Kind.LABOUR, 'amount': Decimal('1200.00')}],
    )
    run.refresh_from_db()
    return data, run


class TestEditCompletedRun:
    def test_status_stays_completed(self, seeded, benchmark_date):
        data, run = _make_run(seeded, benchmark_date)
        
        production_services.edit_posted_run(
            run, data['users']['production'],
            {data['items']['RM-FLOUR'].id: Decimal('42')},
            reason='flour remeasured',
        )
        
        run.refresh_from_db()
        assert run.status == ProductionRun.Status.COMPLETED
    
    def test_fg_value_matches_material_plus_direct_overhead(self, seeded, benchmark_date):
        data, run = _make_run(seeded, benchmark_date)
        
        # Materials: 40*42 + 10*140 + 1.2*200 + 200*2.5 + 10*15 = 1680+1400+240+500+150 = 3970
        # + direct overhead 1200 = 5170
        assert run.get_material_cost() == Decimal('3970.00')
        assert run.get_direct_overhead_cost() == Decimal('1200.00')
        assert _fg_run_value(run) == Decimal('5170.00')
    
    def test_adding_overhead_after_completion_moves_fg_value(self, seeded, benchmark_date):
        data, run = _make_run(seeded, benchmark_date)
        before = _fg_run_value(run)
        
        costing_services.add_run_overhead(
            run, RunOverhead.Kind.POWER, Decimal('600.00'), data['users']['production'],
        )
        
        run.refresh_from_db()
        after = _fg_run_value(run)
        assert after - before == Decimal('600.00')
        assert _fg_run_value(run) == Decimal('5770.00')  # 5170 + 600
    
    def test_edit_good_output_moves_fg_quantity(self, seeded, benchmark_date):
        data, run = _make_run(seeded, benchmark_date)
        fg_item = data['items']['FG-MURUKKU']
        before = get_stock_balance(fg_item)
        assert before == Decimal('250')  # 50 opening + 200 output
        
        production_services.edit_posted_run(
            run, data['users']['production'],
            {},  # no consumption change
            good_output=Decimal('190'),
            reason='output recount',
        )
        
        after = get_stock_balance(fg_item)
        assert after == Decimal('240')  # reduced by 10
    
    def test_edit_requires_reason(self, seeded, benchmark_date):
        data, run = _make_run(seeded, benchmark_date)
        
        with pytest.raises(ValueError):
            production_services.edit_posted_run(
                run, data['users']['production'],
                {data['items']['RM-FLOUR'].id: Decimal('42')},
            )
    
    def test_audit_entry_exists(self, seeded, benchmark_date):
        data, run = _make_run(seeded, benchmark_date)
        
        production_services.edit_posted_run(
            run, data['users']['production'],
            {data['items']['RM-FLOUR'].id: Decimal('42')},
            reason='flour remeasured',
        )
        
        logs = AuditLog.objects.filter(model='ProductionRun', object_id=str(run.id))
        assert logs.exists()
    
    def test_edit_view_exists(self, client, seeded, benchmark_date):
        data, run = _make_run(seeded, benchmark_date)
        client.force_login(data['users']['production'])
        resp = client.get(f'/production/runs/{run.id}/edit/')
        assert resp.status_code == 200
        # Admin cannot edit runs
        client.force_login(data['users']['admin'])
        resp = client.get(f'/production/runs/{run.id}/edit/')
        assert resp.status_code == 403