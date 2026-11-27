"""
F6 tests: an invoice can be dispatched only once.
(Rename to test_f6_double_dispatch.py when F6 code lands.)
"""

from decimal import Decimal

import pytest

from apps.sales import services as sales_services
from apps.sales.models import Dispatch
from apps.inventory.selectors import get_stock_balance


@pytest.fixture
def dispatched_invoice(seeded, benchmark_date):
    data = seeded
    order = sales_services.create_order(
        customer=data['customers']['retailer'],
        salesman=data['users']['salesman_a'],
        date=benchmark_date,
        lines=[{'product': data['product'], 'uom': 'PACKET',
                'qty': Decimal('40'), 'price': Decimal('50.00')}],
        user=data['users']['salesman_a'],
    )
    sales_services.approve_order(order, data['users']['admin'])
    invoice = sales_services.create_invoice(order, data['users']['admin'], date=benchmark_date)
    sales_services.create_dispatch(invoice, data['users']['admin'], date=benchmark_date)
    return data, invoice


class TestDoubleDispatch:
    def test_second_dispatch_raises(self, seeded, benchmark_date, dispatched_invoice):
        data, invoice = dispatched_invoice
        with pytest.raises(ValueError) as exc:
            sales_services.create_dispatch(invoice, data['users']['admin'], date=benchmark_date)
        assert 'dispatched' in str(exc.value).lower()
    
    def test_fg_stock_unchanged_after_refused_second_dispatch(self, seeded, dispatched_invoice):
        data, invoice = dispatched_invoice
        fg = data['items']['FG-MURUKKU']
        before = get_stock_balance(fg)
        assert before == Decimal('10')  # 50 - 40
        
        with pytest.raises(ValueError):
            sales_services.create_dispatch(invoice, data['users']['admin'])
        
        assert get_stock_balance(fg) == Decimal('10')
        assert Dispatch.objects.filter(invoice=invoice).count() == 1
    
    def test_dispatch_button_hidden_after_dispatch(self, client, dispatched_invoice):
        data, invoice = dispatched_invoice
        client.force_login(data['users']['admin'])
        resp = client.get(f'/sales/invoices/{invoice.id}/')
        assert resp.status_code == 200
        content = resp.content.decode()
        # The Dispatch link must not be offered once dispatched
        assert 'dispatch_form' not in content or 'Dispatch' not in content