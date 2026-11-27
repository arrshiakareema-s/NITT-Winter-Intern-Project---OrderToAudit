"""
F7 tests: never invoice unapproved quantity.
(Rename to test_f7_approved_qty.py when F7 code lands.)
"""

from decimal import Decimal

import pytest

from apps.sales import services as sales_services
from apps.sales.models import Order, InvoiceLine


@pytest.fixture
def two_line_order(seeded, benchmark_date):
    data = seeded
    order = sales_services.create_order(
        customer=data['customers']['retailer'],
        salesman=data['users']['salesman_a'],
        date=benchmark_date,
        lines=[
            {'product': data['product'], 'uom': 'PACKET',
             'qty': Decimal('30'), 'price': Decimal('50.00')},
            {'product': data['product'], 'uom': 'PACKET',
             'qty': Decimal('20'), 'price': Decimal('50.00')},
        ],
        user=data['users']['salesman_a'],
    )
    return data, order


class TestApprovedQuantity:
    def test_zero_approved_line_not_invoiced(self, seeded, two_line_order):
        data, order = two_line_order
        line1, line2 = order.lines.all()
        sales_services.approve_order(order, data['users']['admin'], {
            str(line1.id): Decimal('30'),
            str(line2.id): Decimal('0'),  # no stock approved for line 2
        })
        
        invoice = sales_services.create_invoice(order, data['users']['admin'])
        
        assert invoice.lines.count() == 1
        invoiced = invoice.lines.first()
        assert invoiced.qty == Decimal('30.000')
        assert invoice.taxable == Decimal('1500.00')
    
    def test_all_zero_cannot_be_invoiced(self, seeded, two_line_order):
        data, order = two_line_order
        line1, line2 = order.lines.all()
        sales_services.approve_order(order, data['users']['admin'], {
            str(line1.id): Decimal('0'),
            str(line2.id): Decimal('0'),
        })
        
        with pytest.raises(ValueError):
            sales_services.create_invoice(order, data['users']['admin'])
    
    def test_order_total_value_uses_approved_after_approval(self, seeded, two_line_order):
        data, order = two_line_order
        line1, line2 = order.lines.all()
        sales_services.approve_order(order, data['users']['admin'], {
            str(line1.id): Decimal('30'),
            str(line2.id): Decimal('0'),
        })
        
        # 30 * 50 = 1500, not 50 * 50
        assert order.get_total_value() == Decimal('1500.00')