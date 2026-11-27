"""
F18: HTTP-level end-to-end test through the Django test client.
"""

import json
import uuid
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.urls import reverse

from apps.sales.models import Order, Invoice
from apps.inventory.selectors import get_stock_balance, get_available_to_promise


@pytest.fixture
def benchmark_http_state(django_db_setup, db):
    call_command('seed_benchmark')
    from apps.core.management.commands.run_benchmark import run_benchmark
    results = run_benchmark()
    return results


def _submit_order_over_http(client, qty=10):
    from apps.masters.models import Product, Customer
    client.login(username='salesman_a', password='salesman_a')
    product = Product.objects.get(item__code='FG-MURUKKU')
    retailer = Customer.objects.get(name='Retailer A')
    resp = client.post('/sales/orders/submit/', {
        'customer_id': retailer.id,
        'lines': json.dumps([{'product_id': product.id, 'uom': 'PACKET',
                              'qty': qty, 'price': '50.00'}]),
        'client_uuid': str(uuid.uuid4()),
    })
    assert resp.status_code == 302
    return Order.objects.filter(customer=retailer).order_by('-id').first()


class TestE2EHttp:
    def test_salesman_submits_order_over_http(self, client, benchmark_http_state):
        order = _submit_order_over_http(client)
        assert order.lines.first().qty == Decimal('10.000')
    
    def test_admin_approves_invoices_and_pdf(self, client, benchmark_http_state):
        order = _submit_order_over_http(client)
        client.login(username='admin', password='admin')
        
        resp = client.post(f'/sales/orders/{order.id}/action/', {'action': 'approve'})
        assert resp.status_code == 302
        resp = client.get(f'/sales/orders/{order.id}/invoice/')
        assert resp.status_code == 302
        invoice = Invoice.objects.get(order=order)
        
        # Admin PDF endpoint
        resp = client.get(f'/sales/invoices/{invoice.id}/pdf/')
        assert resp.status_code == 200
        assert resp.content[:4] == b'%PDF'
        
        # Public share link (F9) also serves the PDF
        from django.core import signing
        token = signing.dumps({'invoice': invoice.id}, salt='invoice-share')
        resp = client.get(f'/sales/i/{token}/')
        assert resp.status_code == 200
        assert resp.content[:4] == b'%PDF'
    
    def test_dispatch_moves_stock(self, client, benchmark_http_state):
        from apps.masters.models import Product
        order = _submit_order_over_http(client)
        client.login(username='admin', password='admin')
        client.post(f'/sales/orders/{order.id}/action/', {'action': 'approve'})
        client.get(f'/sales/orders/{order.id}/invoice/')
        invoice = Invoice.objects.get(order=order)
        product = Product.objects.get(item__code='FG-MURUKKU')
        
        before = get_stock_balance(product.item)
        resp = client.post(f'/sales/invoices/{invoice.id}/dispatch/create/',
                           {'vehicle_no': 'TN45ZZ0001'})
        assert resp.status_code == 302
        assert get_stock_balance(product.item) == before - Decimal('10')
        
        # Second dispatch refused (F6)
        resp = client.post(f'/sales/invoices/{invoice.id}/dispatch/create/',
                           {'vehicle_no': 'TN45ZZ0002'})
        assert resp.status_code == 302
        assert get_stock_balance(product.item) == before - Decimal('10')
    
    def test_payment_and_outstanding(self, client, benchmark_http_state):
        from apps.masters.models import Customer
        from apps.sales import services as sales_services
        order = _submit_order_over_http(client)
        client.login(username='admin', password='admin')
        client.post(f'/sales/orders/{order.id}/action/', {'action': 'approve'})
        client.get(f'/sales/orders/{order.id}/invoice/')
        invoice = Invoice.objects.get(order=order)
        
        # The 10-packet invoice is 525.00
        assert invoice.total == Decimal('525.00')
        retailer = Customer.objects.get(name='Retailer A')
        resp = client.post('/sales/payments/create/', {
            'customer_id': retailer.id,
            'amount': '1000.00',
            'mode': 'UPI',
            'reference': 'E2E-2',
        })
        assert resp.status_code == 302
        # Benchmark outstanding 3,875 plus this 525, paid down 1,000 -> 3,400
        outstanding = sales_services.get_customer_outstanding(retailer)
        assert outstanding == Decimal('3400.00')
    
    def test_inbox_shows_shortage_and_igst_preview(self, client, benchmark_http_state):
        client.login(username='admin', password='admin')
        resp = client.get('/sales/inbox/')
        assert resp.status_code == 200
        content = resp.content.decode()
        assert 'Distributor B' in content
        
        # Order B detail shows shortage 32 and IGST 300
        from apps.sales.models import Order as OrderModel
        order_b = OrderModel.objects.filter(
            customer__name='Distributor B').first()
        resp = client.get(f'/sales/orders/{order_b.id}/')
        assert resp.status_code == 200
        content = resp.content.decode()
        assert '32' in content          # shortage
        assert '300.00' in content      # IGST preview
    
    def test_reports_download_all_formats(self, client, benchmark_http_state):
        client.login(username='accountant', password='accountant')
        for report in ['sales-register', 'gst-summary', 'stock-summary', 'production', 'outstanding']:
            resp = client.get(f'/reports/{report}/')
            assert resp.status_code == 200, report
        
        # csv
        resp = client.get('/reports/sales-register/?format=csv')
        assert resp.status_code == 200
        assert b'Invoice No' in resp.content
        
        # xlsx (parse with openpyxl)
        import io
        from openpyxl import load_workbook
        resp = client.get('/reports/stock-summary/?format=xlsx')
        assert resp.status_code == 200
        wb = load_workbook(io.BytesIO(resp.content))
        ws = wb.active
        assert ws['A1'].value == 'Item'
        
        # pdf
        resp = client.get('/reports/outstanding/?format=pdf')
        assert resp.status_code == 200
        assert resp.content[:4] == b'%PDF'
    
    def test_forbidden_posts_return_403(self, client, benchmark_http_state):
        from apps.masters.models import Product, Customer
        product = Product.objects.get(item__code='FG-MURUKKU')
        retailer = Customer.objects.get(name='Retailer A')
        
        # sync_order as accountant
        client.login(username='accountant', password='accountant')
        resp = client.post('/sales/api/sync-order/', json.dumps({
            'client_uuid': str(uuid.uuid4()), 'customer_id': retailer.id,
            'lines': [{'product_id': product.id, 'qty': 1, 'price': '50.00'}],
        }), content_type='application/json')
        assert resp.status_code == 403
        
        # create_dispatch as salesman
        client.login(username='salesman_a', password='salesman_a')
        invoice = Invoice.objects.filter(status='POSTED').first()
        resp = client.post(f'/sales/invoices/{invoice.id}/dispatch/create/',
                           {'vehicle_no': 'X'})
        assert resp.status_code == 403
        
        # create_payment as production
        client.login(username='production', password='production')
        resp = client.post('/sales/payments/create/', {
            'customer_id': retailer.id, 'amount': '10.00',
        })
        assert resp.status_code == 403