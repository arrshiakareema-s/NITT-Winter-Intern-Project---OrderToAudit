"""
F16 tests: smaller bug fixes — per-product tax preview, dashboard
pending-dispatch count, audit before values, parse_decimal.
(Rename to test_f16_smaller_bugs.py when F16 code lands.)
"""

import datetime
from decimal import Decimal

import pytest

from apps.core.models import AuditLog
from apps.sales import services as sales_services
from apps.sales.models import Order
from apps.sales.tax import compute_order_tax_preview
from apps.core.money import parse_decimal


class TestOrderTaxPreview:
    def test_preview_uses_product_rate(self, seeded, benchmark_date):
        data = seeded
        # Product GST is 5% (default); a customer price doesn't change rate
        order = sales_services.create_order(
            customer=data['customers']['retailer'],
            salesman=data['users']['salesman_a'],
            date=benchmark_date,
            lines=[{'product': data['product'], 'uom': 'PACKET',
                    'qty': Decimal('100'), 'price': Decimal('50.00')}],
            user=data['users']['salesman_a'],
        )
        preview = compute_order_tax_preview(order)
        assert preview['taxable'] == Decimal('5000.00')
        assert preview['cgst'] == Decimal('125.00')  # 2.5% each at 5% GST
        assert preview['sgst'] == Decimal('125.00')
        assert preview['rates'] == ['5.00']
    
    def test_preview_inter_state_igst(self, seeded, benchmark_date):
        data = seeded
        order = sales_services.create_order(
            customer=data['customers']['distributor'],
            salesman=data['users']['salesman_b'],
            date=benchmark_date,
            lines=[{'product': data['product'], 'uom': 'PACKET',
                    'qty': Decimal('120'), 'price': Decimal('50.00')}],
            user=data['users']['salesman_b'],
        )
        preview = compute_order_tax_preview(order)
        assert preview['igst'] == Decimal('300.00')
        assert preview['cgst'] == Decimal('0.00')


class TestDashboardCounts:
    def test_pending_dispatch_counts_undispatched_only(self, client, seeded, benchmark_date):
        data = seeded
        order = sales_services.create_order(
            customer=data['customers']['retailer'],
            salesman=data['users']['salesman_a'],
            date=benchmark_date,
            lines=[{'product': data['product'], 'uom': 'PACKET',
                    'qty': Decimal('10'), 'price': Decimal('50.00')}],
            user=data['users']['salesman_a'],
        )
        sales_services.approve_order(order, data['users']['admin'])
        invoice = sales_services.create_invoice(order, data['users']['admin'], date=benchmark_date)
        
        from apps.dashboard.views import get_pending_dispatch_count
        assert get_pending_dispatch_count() == 1
        
        sales_services.create_dispatch(invoice, data['users']['admin'], date=benchmark_date)
        assert get_pending_dispatch_count() == 0


class TestAuditBeforeValues:
    def test_reject_logs_old_status(self, seeded, benchmark_date):
        data = seeded
        order = sales_services.create_order(
            customer=data['customers']['retailer'],
            salesman=data['users']['salesman_a'],
            date=benchmark_date,
            lines=[{'product': data['product'], 'uom': 'PACKET',
                    'qty': Decimal('10'), 'price': Decimal('50.00')}],
            user=data['users']['salesman_a'],
        )
        sales_services.reject_order(order, data['users']['admin'], 'too late')
        log = AuditLog.objects.filter(model='Order', object_id=str(order.id),
                                      action='UPDATE').order_by('-timestamp').first()
        assert log.before_json['status'] == 'SUBMITTED'
        assert log.after_json['status'] == 'REJECTED'
    
    def test_cancel_order_logs_old_status(self, seeded, benchmark_date):
        data = seeded
        order = sales_services.create_order(
            customer=data['customers']['retailer'],
            salesman=data['users']['salesman_a'],
            date=benchmark_date,
            lines=[{'product': data['product'], 'uom': 'PACKET',
                    'qty': Decimal('10'), 'price': Decimal('50.00')}],
            user=data['users']['salesman_a'],
        )
        sales_services.cancel_order(order, data['users']['admin'], 'customer called')
        log = AuditLog.objects.filter(model='Order', object_id=str(order.id),
                                      action='CANCEL').order_by('-timestamp').first()
        assert log.before_json['status'] == 'SUBMITTED'


class TestParseDecimal:
    def test_valid(self):
        assert parse_decimal('42.50', 'amount') == Decimal('42.50')
    
    def test_invalid_raises_readable_valueerror(self):
        with pytest.raises(ValueError) as exc:
            parse_decimal('abc', 'quantity')
        assert 'quantity' in str(exc.value)
        assert 'abc' in str(exc.value)
    
    def test_empty_string_invalid(self):
        with pytest.raises(ValueError):
            parse_decimal('', 'rate')