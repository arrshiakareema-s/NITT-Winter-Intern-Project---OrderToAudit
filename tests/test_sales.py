"""
Sales tests: stock check, approval, dispatch, credit note, payments, ageing.
"""

import datetime
from decimal import Decimal

import pytest

from apps.sales.models import Order, OrderLine, Invoice, CreditNote, Payment
from apps.sales import services as sales_services
from apps.inventory.selectors import get_stock_balance, get_available_to_promise


def _create_and_approve_order(customer, salesman, admin, product, qty, date, uom='PACKET'):
    order = sales_services.create_order(
        customer=customer, salesman=salesman, date=date,
        lines=[{'product': product, 'uom': uom, 'qty': qty, 'price': Decimal('50.00')}],
        user=salesman,
    )
    sales_services.approve_order(order, admin)
    return order


class TestStockCheck:
    def test_available_to_promise_no_orders(self, seeded):
        data = seeded
        atp = get_available_to_promise(data['product'])
        assert atp == Decimal('50')  # 50 opening FG
    
    def test_available_to_promise_reserves_approved(self, seeded, benchmark_date):
        data = seeded
        users = data['users']
        product = data['product']
        customer = data['customers']['retailer']
        
        order = _create_and_approve_order(customer, users['salesman_a'], users['admin'],
                                          product, Decimal('40'), benchmark_date)
        
        atp = get_available_to_promise(product)
        assert atp == Decimal('10')  # 50 - 40 reserved
    
    def test_approve_available_only(self, seeded, benchmark_date):
        """Order 150 when only 50 available → approve 50, note shortage."""
        data = seeded
        users = data['users']
        product = data['product']
        customer = data['customers']['retailer']
        
        order = sales_services.create_order(
            customer=customer, salesman=users['salesman_a'], date=benchmark_date,
            lines=[{'product': product, 'uom': 'PACKET', 'qty': Decimal('150'),
                    'price': Decimal('50.00')}],
            user=users['salesman_a'],
        )
        
        sales_services.approve_available_only(order, users['admin'])
        
        order.refresh_from_db()
        line = order.lines.first()
        assert order.status == Order.Status.APPROVED
        assert line.approved_qty == Decimal('50')
        assert '150' in order.shortage_note
        assert '50' in order.shortage_note
    
    def test_dispatch_blocked_without_stock(self, seeded, benchmark_date):
        """Dispatch of 200 packets when only 50 exist must fail."""
        data = seeded
        users = data['users']
        product = data['product']
        customer = data['customers']['retailer']
        
        order = _create_and_approve_order(customer, users['salesman_a'], users['admin'],
                                          product, Decimal('200'), benchmark_date)
        invoice = sales_services.create_invoice(order, users['admin'], date=benchmark_date)
        
        with pytest.raises(sales_services.InsufficientStockError):
            sales_services.create_dispatch(invoice, users['admin'], date=benchmark_date)
        
        # No stock moved
        assert get_stock_balance(data['items']['FG-MURUKKU']) == Decimal('50')
        assert invoice.order.status == Order.Status.INVOICED  # not dispatched
    
    def test_full_flow_invoice_dispatch(self, seeded, benchmark_date):
        """Full flow: 30 of 50 available → approve, invoice, dispatch."""
        data = seeded
        users = data['users']
        product = data['product']
        customer = data['customers']['retailer']
        
        order = _create_and_approve_order(customer, users['salesman_a'], users['admin'],
                                          product, Decimal('30'), benchmark_date)
        invoice = sales_services.create_invoice(order, users['admin'], date=benchmark_date)
        dispatch = sales_services.create_dispatch(invoice, users['admin'], 
                                                   date=benchmark_date, vehicle_no='TN45AB1234')
        
        assert get_stock_balance(data['items']['FG-MURUKKU']) == Decimal('20')
        order.refresh_from_db()
        assert order.status == Order.Status.DISPATCHED
        assert dispatch.number.startswith('DSP/')
        
        # Invoice numbers
        assert invoice.number.startswith('INV/2026-27/')
        assert invoice.taxable == Decimal('1500.00')  # 30 x 50
        assert invoice.cgst == Decimal('37.50')
        assert invoice.sgst == Decimal('37.50')
        assert invoice.total == Decimal('1575.00')


class TestCreditNote:
    def test_cancel_creates_credit_note(self, seeded, benchmark_date):
        data = seeded
        users = data['users']
        product = data['product']
        customer = data['customers']['retailer']
        
        order = _create_and_approve_order(customer, users['salesman_a'], users['admin'],
                                          product, Decimal('20'), benchmark_date)
        invoice = sales_services.create_invoice(order, users['admin'], date=benchmark_date)
        sales_services.create_dispatch(invoice, users['admin'], date=benchmark_date)
        
        fg_after_dispatch = get_stock_balance(data['items']['FG-MURUKKU'])
        assert fg_after_dispatch == Decimal('30')
        
        credit_note = sales_services.cancel_invoice_with_credit_note(
            invoice, users['admin'], reason='Wrong quantity',
            return_stock=True, date=benchmark_date,
        )
        
        invoice.refresh_from_db()
        assert invoice.status == Invoice.Status.CANCELLED
        assert credit_note.number.startswith('CN/2026-27/')
        assert credit_note.total == invoice.total
        assert credit_note.return_stock is True
        
        # Stock returned
        assert get_stock_balance(data['items']['FG-MURUKKU']) == Decimal('50')
    
    def test_cancel_without_return_stock(self, seeded, benchmark_date):
        data = seeded
        users = data['users']
        product = data['product']
        customer = data['customers']['retailer']
        
        order = _create_and_approve_order(customer, users['salesman_a'], users['admin'],
                                          product, Decimal('20'), benchmark_date)
        invoice = sales_services.create_invoice(order, users['admin'], date=benchmark_date)
        sales_services.create_dispatch(invoice, users['admin'], date=benchmark_date)
        
        credit_note = sales_services.cancel_invoice_with_credit_note(
            invoice, users['admin'], reason='Returned without goods',
            return_stock=False, date=benchmark_date,
        )
        
        # Stock NOT returned
        assert get_stock_balance(data['items']['FG-MURUKKU']) == Decimal('30')


class TestPayments:
    def test_payment_allocation_oldest_first(self, seeded, benchmark_date):
        data = seeded
        users = data['users']
        product = data['product']
        customer = data['customers']['retailer']
        
        # Two invoices on different dates
        order1 = _create_and_approve_order(customer, users['salesman_a'], users['admin'],
                                           product, Decimal('10'), benchmark_date)
        invoice1 = sales_services.create_invoice(order1, users['admin'], date=benchmark_date)
        
        order2 = _create_and_approve_order(customer, users['salesman_a'], users['admin'],
                                           product, Decimal('10'), 
                                           benchmark_date + datetime.timedelta(days=1))
        invoice2 = sales_services.create_invoice(order2, users['admin'],
                                                 date=benchmark_date + datetime.timedelta(days=1))
        
        # Pay 600 (invoice1 total = 525)
        payment = sales_services.create_payment(
            customer=customer, date=benchmark_date + datetime.timedelta(days=2),
            amount=Decimal('600.00'), user=users['admin'],
        )
        
        invoice1.refresh_from_db()
        invoice2.refresh_from_db()
        
        alloc1 = payment.allocations.get(invoice=invoice1)
        alloc2 = payment.allocations.get(invoice=invoice2)
        
        assert alloc1.amount == Decimal('525.00')  # fully paid first
        assert alloc2.amount == Decimal('75.00')   # remainder to second
        assert invoice1.get_outstanding() == Decimal('0.00')
        assert invoice2.get_outstanding() == Decimal('450.00')  # 525 - 75
    
    def test_outstanding_with_credit_note(self, seeded, benchmark_date):
        data = seeded
        users = data['users']
        product = data['product']
        customer = data['customers']['retailer']
        
        order = _create_and_approve_order(customer, users['salesman_a'], users['admin'],
                                          product, Decimal('10'), benchmark_date)
        invoice = sales_services.create_invoice(order, users['admin'], date=benchmark_date)
        
        assert sales_services.get_customer_outstanding(customer) == Decimal('525.00')
        
        # Credit note for half
        credit_note = sales_services.cancel_invoice_with_credit_note(
            invoice, users['admin'], reason='Half wrong', return_stock=False,
            date=benchmark_date,
        )
        
        # Credit note covers full invoice → outstanding 0
        assert sales_services.get_customer_outstanding(customer) == Decimal('0.00')
    
    def test_ageing_buckets(self, seeded, benchmark_date):
        data = seeded
        users = data['users']
        product = data['product']
        customer = data['customers']['retailer']
        
        # Invoice 45 days old (relative to today so buckets are stable)
        from django.utils import timezone
        old_date = timezone.now().date() - datetime.timedelta(days=45)
        # Need FG stock from before - just create order and invoice without dispatch
        order = sales_services.create_order(
            customer=customer, salesman=users['salesman_a'], date=old_date,
            lines=[{'product': product, 'uom': 'PACKET', 'qty': Decimal('10'),
                    'price': Decimal('50.00')}],
            user=users['salesman_a'],
        )
        sales_services.approve_order(order, users['admin'])
        invoice = sales_services.create_invoice(order, users['admin'], date=old_date)
        
        ageing = sales_services.get_customer_ageing(customer)
        assert ageing['31-60'] == Decimal('525.00')
        assert ageing['0-30'] == Decimal('0.00')
        assert ageing['61-90'] == Decimal('0.00')
        assert ageing['90+'] == Decimal('0.00')