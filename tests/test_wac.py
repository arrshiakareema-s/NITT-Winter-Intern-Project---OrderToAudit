"""
WAC (weighted average cost) tests.
"""

import datetime
from decimal import Decimal

import pytest

from apps.inventory.models import StockMovement
from apps.inventory import services as inv_services
from apps.inventory.selectors import get_stock_balance, get_stock_value, get_item_wac


class TestWAC:
    def test_benchmark_flour_wac(self, seeded, benchmark_date):
        """The 43.125 case: (4200 + 2700) / 160 kg."""
        data = seeded
        users = data['users']
        flour = data['items']['RM-FLOUR']
        
        # Purchase 60 kg @ 45
        inv_services.post_movement(
            item=flour, date=benchmark_date, qty=Decimal('60'), value=Decimal('2700'),
            movement_type=StockMovement.MovementType.PURCHASE,
            source_type=StockMovement.SourceType.PURCHASE, source_id='test-pur',
            user=users['owner'],
        )
        
        wac = get_item_wac(flour, as_of_date=benchmark_date)
        assert wac == Decimal('43.1250')
    
    def test_wac_after_issue_stays_same(self, seeded, benchmark_date):
        """Issuing at WAC keeps the WAC unchanged."""
        data = seeded
        users = data['users']
        flour = data['items']['RM-FLOUR']
        
        inv_services.post_movement(
            item=flour, date=benchmark_date, qty=Decimal('60'), value=Decimal('2700'),
            movement_type=StockMovement.MovementType.PURCHASE,
            source_type=StockMovement.SourceType.PURCHASE, source_id='test-pur',
            user=users['owner'],
        )
        
        wac_before = get_item_wac(flour, as_of_date=benchmark_date)
        
        # Issue 40 kg at WAC
        inv_services.post_movement(
            item=flour, date=benchmark_date, qty=Decimal('-40'),
            value=-(wac_before * Decimal('40')),
            movement_type=StockMovement.MovementType.PRODUCTION_ISSUE,
            source_type=StockMovement.SourceType.PRODUCTION_RUN, source_id='test-run',
            user=users['owner'],
        )
        
        wac_after = get_item_wac(flour, as_of_date=benchmark_date)
        assert wac_after == wac_before == Decimal('43.1250')
        assert get_stock_balance(flour) == Decimal('120')
    
    def test_wac_changes_after_second_purchase_at_new_rate(self, seeded, benchmark_date):
        """Second purchase at a different rate changes WAC."""
        data = seeded
        users = data['users']
        flour = data['items']['RM-FLOUR']
        
        # First purchase: 60 @ 45 → WAC 43.125
        inv_services.post_movement(
            item=flour, date=benchmark_date, qty=Decimal('60'), value=Decimal('2700'),
            movement_type=StockMovement.MovementType.PURCHASE,
            source_type=StockMovement.SourceType.PURCHASE, source_id='test-pur-1',
            user=users['owner'],
        )
        
        # Second purchase: 40 @ 50 → (6900 + 2000) / 200 = 44.50
        inv_services.post_movement(
            item=flour, date=benchmark_date + datetime.timedelta(days=1),
            qty=Decimal('40'), value=Decimal('2000'),
            movement_type=StockMovement.MovementType.PURCHASE,
            source_type=StockMovement.SourceType.PURCHASE, source_id='test-pur-2',
            user=users['owner'],
        )
        
        wac = get_item_wac(flour, as_of_date=benchmark_date + datetime.timedelta(days=1))
        assert wac == Decimal('44.5000')
    
    def test_value_only_adjustment_changes_fg_valuation_not_quantity(self, seeded, benchmark_date):
        """COST_ADJUSTMENT changes FG value but not quantity."""
        data = seeded
        users = data['users']
        murukku = data['items']['FG-MURUKKU']
        
        qty_before = get_stock_balance(murukku)
        wac_before = get_item_wac(murukku)
        assert wac_before == Decimal('30.0000')  # 1500 / 50
        
        inv_services.post_cost_adjustment(
            item=murukku, value=Decimal('1800'),
            source_type='production_run', source_id='test-run',
            user=users['owner'], date=benchmark_date,
        )
        
        qty_after = get_stock_balance(murukku)
        wac_after = get_item_wac(murukku)
        
        assert qty_after == qty_before == Decimal('50')
        assert wac_after == Decimal('66.0000')  # (1500 + 1800) / 50
    
    def test_wac_zero_balance(self, items):
        item = items['RM-FLOUR']
        assert get_item_wac(item) == Decimal('0')