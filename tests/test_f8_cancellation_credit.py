"""
F8 tests: cancelling an invoice releases the stock reservation and
keeps the customer's money as credit; apply_credit reallocates it.
(Rename to test_f8_cancellation_credit.py when F8 code lands.)
"""

import datetime
from decimal import Decimal

import pytest

from apps.sales import services as sales_services
from apps.sales.models import Order, Invoice, Payment, PaymentAllocation
from apps.inventory.selectors import get_available_to_promise


def _order_invoice_dispatch(seeded, benchmark_date, qty, day_offset=0):
    data = seeded
    date = benchmark_date + datetime.timedelta(days=day_offset)
    order = sales_services.create_order(
        customer=data['customers']['retailer'],
        salesman=data['users']['salesman_a'],
        date=date,
        lines=[{'product': data['product'], 'uom': 'PACKET',
                'qty': Decimal(qty), 'price': Decimal('50.00')}],
        user=data['users']['salesman_a'],
    )
    sales_services.approve_order(order, data['users']['admin'])
    invoice = sales_services.create_invoice(order, data['users']['admin'], date=date)
    sales_services.create_dispatch(invoice, data['users']['admin'], date=date)
    return order, invoice


class TestCancellationCredit:
    def test_cancel_releases_reservation_and_keeps_credit(self, seeded, benchmark_date):
        data = seeded
        order, invoice = _order_invoice_dispatch(seeded, benchmark_date, '20')
        
        # ATP: 50 - 20 reserved = 30
        assert get_available_to_promise(data['product']) == Decimal('30')
        
        # Pay 4,000 (auto-allocated to this invoice: 1,050; rest unallocated)
        payment = sales_services.create_payment(
            customer=data['customers']['retailer'], date=benchmark_date,
            amount=Decimal('4000.00'), user=data['users']['admin'],
        )
        assert payment.get_unallocated() == Decimal('2950.00')
        
        # Cancel with credit note (no stock return)
        sales_services.cancel_invoice_with_credit_note(
            invoice, data['users']['admin'], reason='wrong order',
            return_stock=False, date=benchmark_date,
        )
        
        order.refresh_from_db()
        invoice.refresh_from_db()
        assert order.status == Order.Status.CANCELLED
        assert invoice.status == Invoice.Status.CANCELLED
        
        # Reservation released: order CANCELLED no longer counts
        assert get_available_to_promise(data['product']) == Decimal('30')
        
        # The 4,000 is now unallocated customer credit
        payment.refresh_from_db()
        assert payment.get_unallocated() == Decimal('4000.00')
        assert sales_services.get_customer_credit(data['customers']['retailer']) == Decimal('4000.00')
    
    def test_apply_credit_moves_to_next_open_invoice(self, seeded, benchmark_date):
        data = seeded
        customer = data['customers']['retailer']
        order1, invoice1 = _order_invoice_dispatch(seeded, benchmark_date, '20')
        sales_services.create_payment(
            customer=customer, date=benchmark_date,
            amount=Decimal('4000.00'), user=data['users']['admin'],
        )
        sales_services.cancel_invoice_with_credit_note(
            invoice1, data['users']['admin'], reason='wrong order',
            return_stock=False, date=benchmark_date,
        )
        
        # New invoice for 10 packets = 525.00
        order2, invoice2 = _order_invoice_dispatch(seeded, benchmark_date, '10', day_offset=1)
        assert invoice2.get_outstanding() == Decimal('525.00')
        
        applied = sales_services.apply_credit(customer, data['users']['admin'])
        
        invoice2.refresh_from_db()
        assert invoice2.get_outstanding() == Decimal('0.00')
        assert applied == Decimal('525.00')
        assert sales_services.get_customer_credit(customer) == Decimal('3475.00')
        
        # Allocation rows exist for the second invoice
        assert PaymentAllocation.objects.filter(invoice=invoice2).exists()
    
    def test_credit_shown_on_ledger(self, client, seeded, benchmark_date):
        data = seeded
        customer = data['customers']['retailer']
        _, invoice = _order_invoice_dispatch(seeded, benchmark_date, '20')
        sales_services.create_payment(
            customer=customer, date=benchmark_date,
            amount=Decimal('4000.00'), user=data['users']['admin'],
        )
        sales_services.cancel_invoice_with_credit_note(
            invoice, data['users']['admin'], reason='wrong order',
            return_stock=False, date=benchmark_date,
        )
        
        client.force_login(data['users']['admin'])
        resp = client.get('/sales/ledger/')
        assert resp.status_code == 200
        assert b'4000.00' in resp.content