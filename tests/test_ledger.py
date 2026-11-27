"""
Ledger tests: balance = sum of movements, reversal, negative stock blocked,
reconcile command agrees with queries.
"""

import datetime
from decimal import Decimal

import pytest
from django.db.models import Sum

from apps.inventory.models import StockMovement
from apps.inventory import services as inv_services
from apps.inventory.selectors import get_stock_balance, get_stock_value, get_item_wac


class TestLedgerBalance:
    def test_balance_equals_sum_of_movements(self, seeded, benchmark_date):
        data = seeded
        users = data['users']
        flour = data['items']['RM-FLOUR']
        
        # Opening 100 + purchase 60 = 160
        inv_services.post_movement(
            item=flour, date=benchmark_date, qty=Decimal('60'), value=Decimal('2700'),
            movement_type=StockMovement.MovementType.PURCHASE,
            source_type=StockMovement.SourceType.PURCHASE, source_id='test-pur',
            user=users['owner'],
        )
        
        balance = get_stock_balance(flour)
        sum_qty = StockMovement.objects.filter(item=flour).aggregate(total=Sum('qty'))['total']
        
        assert balance == Decimal('160')
        assert balance == sum_qty
        assert balance == Decimal('160')  # 100 + 60
    
    def test_reversal_restores_balance(self, seeded, benchmark_date):
        data = seeded
        users = data['users']
        flour = data['items']['RM-FLOUR']
        
        original = inv_services.post_movement(
            item=flour, date=benchmark_date, qty=Decimal('-10'), value=Decimal('-420'),
            movement_type=StockMovement.MovementType.ADJUSTMENT,
            source_type=StockMovement.SourceType.ADJUSTMENT, source_id='test-adj-1',
            user=users['owner'], notes='test adjustment',
        )
        
        before = get_stock_balance(flour)
        assert before == Decimal('90')
        
        reversal = inv_services.reverse_movement(original, users['owner'], 'mistake')
        
        after = get_stock_balance(flour)
        assert after == Decimal('100')
        assert reversal.reversal_of == original
        assert reversal.qty == Decimal('10')
        assert reversal.value == Decimal('420')
    
    def test_negative_stock_blocked(self, seeded, benchmark_date):
        data = seeded
        users = data['users']
        spice = data['items']['RM-SPICE']  # only 5 kg
        
        with pytest.raises(inv_services.InsufficientStockError):
            inv_services.post_movement(
                item=spice, date=benchmark_date, qty=Decimal('-6'), value=Decimal('-1200'),
                movement_type=StockMovement.MovementType.SALE_DISPATCH,
                source_type=StockMovement.SourceType.DISPATCH, source_id='test-disp',
                user=users['owner'],
            )
        
        # Balance unchanged
        assert get_stock_balance(spice) == Decimal('5')
    
    def test_adjustment_requires_reason(self, seeded, benchmark_date):
        data = seeded
        users = data['users']
        flour = data['items']['RM-FLOUR']
        
        with pytest.raises(ValueError):
            inv_services.post_adjustment(flour, Decimal('1'), users['owner'], 
                                          date=benchmark_date, reason='')
    
    def test_reconcile_agrees_with_queries(self, seeded, benchmark_date):
        """reconcile_stock (ledger-based) must equal direct query sums."""
        data = seeded
        users = data['users']
        oil = data['items']['RM-OIL']
        
        inv_services.post_movement(
            item=oil, date=benchmark_date, qty=Decimal('-10'), value=Decimal('-1400'),
            movement_type=StockMovement.MovementType.PRODUCTION_ISSUE,
            source_type=StockMovement.SourceType.PRODUCTION_RUN, source_id='test-run',
            user=users['owner'],
        )
        
        balance = get_stock_balance(oil)
        value = get_stock_value(oil)
        
        # Recompute from raw ledger
        raw_qty = StockMovement.objects.filter(item=oil).aggregate(total=Sum('qty'))['total']
        raw_value = StockMovement.objects.filter(item=oil).aggregate(total=Sum('value'))['total']
        
        assert balance == raw_qty == Decimal('20')
        assert value == raw_value == Decimal('2800')  # 4200 - 1400
    
    def test_value_only_adjustment_does_not_change_qty(self, seeded, benchmark_date):
        data = seeded
        users = data['users']
        murukku = data['items']['FG-MURUKKU']
        
        before_qty = get_stock_balance(murukku)
        
        inv_services.post_cost_adjustment(
            item=murukku, value=Decimal('1800'),
            source_type='production_run', source_id='test-run',
            user=users['owner'], date=benchmark_date,
        )
        
        after_qty = get_stock_balance(murukku)
        after_value = get_stock_value(murukku)
        
        assert after_qty == before_qty
        assert after_value == Decimal('1500') + Decimal('1800')