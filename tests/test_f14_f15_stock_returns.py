"""
F14/F15 tests: backdated-issue locking; multi-line credit note returns.
(Rename to test_f14_f15_stock_returns.py when the code lands.)
"""

import datetime
from decimal import Decimal

import pytest

from apps.inventory.models import StockMovement
from apps.inventory import services as inv_services
from apps.inventory.selectors import get_stock_balance
from apps.sales import services as sales_services
from apps.masters.models import Item, Product


class TestBackdatedIssueLock:
    def test_backdated_issue_that_breaks_current_balance_refused(self, seeded, benchmark_date):
        """Current balance low (20), as-of-date balance high (50): a backdated
        issue that would leave TODAY's balance negative must be refused."""
        data = seeded
        fg = data['items']['FG-MURUKKU']
        users = data['users']
        
        # Dispatch 30 dated in the future: current balance now 20
        inv_services.post_movement(
            item=fg, date=benchmark_date + datetime.timedelta(days=5),
            qty=Decimal('-30'), value=Decimal('-900'),
            movement_type=StockMovement.MovementType.SALE_DISPATCH,
            source_type=StockMovement.SourceType.DISPATCH, source_id='fut-disp',
            user=users['owner'],
        )
        assert get_stock_balance(fg) == Decimal('20')
        
        # Backdated issue of 30 on the opening date: as-of that date 50 is
        # available, but today's balance would go to -10 -> refused.
        with pytest.raises(inv_services.InsufficientStockError):
            inv_services.post_movement(
                item=fg, date=benchmark_date - datetime.timedelta(days=30),
                qty=Decimal('-30'), value=Decimal('-900'),
                movement_type=StockMovement.MovementType.ADJUSTMENT,
                source_type=StockMovement.SourceType.ADJUSTMENT, source_id='backdated',
                user=users['owner'],
            )
        
        assert get_stock_balance(fg) == Decimal('20')
    
    def test_ordinary_backdated_issue_allowed(self, seeded, benchmark_date):
        """A backdated issue that keeps both balances non-negative is fine."""
        data = seeded
        flour = data['items']['RM-FLOUR']
        inv_services.post_movement(
            item=flour, date=benchmark_date - datetime.timedelta(days=10),
            qty=Decimal('-10'), value=Decimal('-420'),
            movement_type=StockMovement.MovementType.ADJUSTMENT,
            source_type=StockMovement.SourceType.ADJUSTMENT, source_id='backdated-ok',
            user=data['users']['owner'],
        )
        assert get_stock_balance(flour) == Decimal('90')


class TestMultiLineReturns:
    @pytest.fixture
    def two_product_seed(self, seeded):
        data = seeded
        users = data['users']
        # Second FG product with its own opening stock
        item2 = Item.objects.create(
            code='FG-MURUKKU-500', name='Murukku 500g', type=Item.Type.FG,
            stock_uom=data['units']['packet'],
        )
        product2 = Product.objects.create(
            item=item2, family='Murukku', pack_size_g=Decimal('500'),
            hsn='21069099', gst_rate=Decimal('5.00'),
            packs_per_carton=10, default_price=Decimal('100.00'),
        )
        inv_services.post_opening_stock(
            item2, Decimal('20'), Decimal('60.00'), users['owner'],
            date=data['items']['FG-MURUKKU'].movements.first().date,
        )
        return data, product2
    
    def test_cancel_with_return_restores_both_products(self, seeded, benchmark_date, two_product_seed):
        data, product2 = two_product_seed
        order = sales_services.create_order(
            customer=data['customers']['retailer'],
            salesman=data['users']['salesman_a'],
            date=benchmark_date,
            lines=[
                {'product': data['product'], 'uom': 'PACKET', 'qty': Decimal('10'),
                 'price': Decimal('50.00')},
                {'product': product2, 'uom': 'PACKET', 'qty': Decimal('5'),
                 'price': Decimal('100.00')},
            ],
            user=data['users']['salesman_a'],
        )
        sales_services.approve_order(order, data['users']['admin'])
        invoice = sales_services.create_invoice(order, data['users']['admin'], date=benchmark_date)
        sales_services.create_dispatch(invoice, data['users']['admin'], date=benchmark_date)
        
        fg1 = data['items']['FG-MURUKKU']
        assert get_stock_balance(fg1) == Decimal('40')  # 50 - 10
        assert get_stock_balance(product2.item) == Decimal('15')  # 20 - 5
        
        sales_services.cancel_invoice_with_credit_note(
            invoice, data['users']['admin'], reason='returned goods',
            return_stock=True, date=benchmark_date,
        )
        
        assert get_stock_balance(fg1) == Decimal('50')
        assert get_stock_balance(product2.item) == Decimal('20')
    
    def test_cancel_without_dispatch_returns_nothing(self, seeded, benchmark_date, two_product_seed):
        data, product2 = two_product_seed
        order = sales_services.create_order(
            customer=data['customers']['retailer'],
            salesman=data['users']['salesman_a'],
            date=benchmark_date,
            lines=[{'product': data['product'], 'uom': 'PACKET', 'qty': Decimal('10'),
                    'price': Decimal('50.00')}],
            user=data['users']['salesman_a'],
        )
        sales_services.approve_order(order, data['users']['admin'])
        invoice = sales_services.create_invoice(order, data['users']['admin'], date=benchmark_date)
        
        before = get_stock_balance(data['items']['FG-MURUKKU'])
        sales_services.cancel_invoice_with_credit_note(
            invoice, data['users']['admin'], reason='not dispatched',
            return_stock=True, date=benchmark_date,
        )
        assert get_stock_balance(data['items']['FG-MURUKKU']) == before