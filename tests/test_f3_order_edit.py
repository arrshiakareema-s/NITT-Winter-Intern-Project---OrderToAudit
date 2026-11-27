"""
F3 tests: admin edits order lines before approval.
(Rename to test_f3_order_edit.py when F3 code lands.)
"""

import datetime
from decimal import Decimal

import pytest

from apps.sales import services as sales_services
from apps.sales.models import Order, OrderLine
from apps.core.models import AuditLog


@pytest.fixture
def submitted_order(seeded, benchmark_date):
    data = seeded
    order = sales_services.create_order(
        customer=data['customers']['retailer'],
        salesman=data['users']['salesman_a'],
        date=benchmark_date,
        lines=[{'product': data['product'], 'uom': 'PACKET',
                'qty': Decimal('150'), 'price': Decimal('50.00')}],
        user=data['users']['salesman_a'],
    )
    return data, order


class TestUpdateOrderLines:
    def test_edit_qty_and_price(self, seeded, benchmark_date, submitted_order):
        data, order = submitted_order
        line = order.lines.first()
        
        sales_services.update_order_lines(order, data['users']['admin'], {
            str(line.id): {'qty': Decimal('100'), 'price': Decimal('48.00')},
        })
        
        line.refresh_from_db()
        assert line.qty == Decimal('100.000')
        assert line.price == Decimal('48.00')
        assert order.status == Order.Status.SUBMITTED
    
    def test_audit_log_written(self, seeded, submitted_order):
        data, order = submitted_order
        line = order.lines.first()
        
        sales_services.update_order_lines(order, data['users']['admin'], {
            str(line.id): {'qty': Decimal('100'), 'price': Decimal('48.00')},
        })
        
        logs = AuditLog.objects.filter(model='Order', object_id=str(order.id), action='UPDATE')
        assert logs.exists()
        entry = logs.first()
        assert entry.before_json is not None
        assert entry.after_json is not None
        assert str(line.id) in str(entry.after_json)
    
    def test_edit_blocked_once_approved(self, seeded, submitted_order):
        data, order = submitted_order
        sales_services.approve_order(order, data['users']['admin'])
        line = order.lines.first()
        
        with pytest.raises(ValueError):
            sales_services.update_order_lines(order, data['users']['admin'], {
                str(line.id): {'qty': Decimal('100')},
            })
    
    def test_qty_zero_removes_line_but_not_all(self, seeded, submitted_order):
        data, order = submitted_order
        # Single-line order: zeroing the only line would leave none -> refused
        line = order.lines.first()
        with pytest.raises(ValueError):
            sales_services.update_order_lines(order, data['users']['admin'], {
                str(line.id): {'qty': Decimal('0')},
            })
        assert order.lines.count() == 1
        
        # Add a second line; zeroing one of two is allowed
        OrderLine.objects.create(
            order=order, product=data['product'], uom='PACKET',
            qty=Decimal('10'), price=Decimal('50.00'),
        )
        sales_services.update_order_lines(order, data['users']['admin'], {
            str(line.id): {'qty': Decimal('0')},
        })
        assert order.lines.count() == 1
        assert not order.lines.filter(id=line.id).exists()
    
    def test_cannot_remove_all_lines(self, seeded, submitted_order):
        data, order = submitted_order
        # Add a second line, then try to zero both
        line2 = OrderLine.objects.create(
            order=order, product=data['product'], uom='PACKET',
            qty=Decimal('10'), price=Decimal('50.00'),
        )
        line1 = order.lines.first()
        
        with pytest.raises(ValueError):
            sales_services.update_order_lines(order, data['users']['admin'], {
                str(line1.id): {'qty': Decimal('0')},
                str(line2.id): {'qty': Decimal('0')},
            })
        assert order.lines.count() == 2
    
    def test_salesman_cannot_call_view(self, client, seeded, submitted_order):
        data, order = submitted_order
        line = order.lines.first()
        client.force_login(data['users']['salesman_a'])
        resp = client.post(
            f'/sales/orders/{order.id}/edit-lines/',
            {'line_{}_qty'.format(line.id): '100'},
        )
        assert resp.status_code == 403
    
    def test_admin_can_call_view(self, client, seeded, submitted_order):
        data, order = submitted_order
        line = order.lines.first()
        client.force_login(data['users']['admin'])
        resp = client.post(
            f'/sales/orders/{order.id}/edit-lines/',
            {f'line_{line.id}_qty': '100', f'line_{line.id}_price': '48.00'},
        )
        assert resp.status_code == 302
        line.refresh_from_db()
        assert line.qty == Decimal('100.000')
        assert line.price == Decimal('48.00')