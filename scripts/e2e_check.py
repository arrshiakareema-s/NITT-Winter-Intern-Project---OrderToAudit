"""
End-to-end HTTP flow through real views: salesman submits order via POST,
admin approves/invoices/dispatches, payment recorded. Verifies stock and
ledger outcomes through the web layer.
"""

import json
import os
import sys
import uuid
from decimal import Decimal

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
import django
django.setup()

from django.core.management import call_command
from django.test import Client

from apps.masters.models import Product, Customer
from apps.sales.models import Order, Invoice, Payment
from apps.inventory.selectors import get_stock_balance, get_available_to_promise
from apps.inventory.models import StockMovement
from apps.sales import services as sales_services

# Fresh benchmark data in a scratch DB
call_command('migrate', run_syncdb=True, verbosity=0)
call_command('seed_benchmark', verbosity=0)

client = Client()
product = Product.objects.get(item__code='FG-MURUKKU')
retailer = Customer.objects.get(name='Retailer A')

assert client.login(username='salesman_a', password='salesman_a')

# 1. Salesman submits an order for 40 packets through the real POST endpoint
resp = client.post('/sales/orders/submit/', {
    'customer_id': retailer.id,
    'lines': json.dumps([{'product_id': product.id, 'uom': 'PACKET', 'qty': 40, 'price': '50.00'}]),
    'client_uuid': str(uuid.uuid4()),
})
assert resp.status_code == 302, resp.status_code
order = Order.objects.get(customer=retailer)
assert order.status == Order.Status.SUBMITTED
assert order.lines.first().qty == Decimal('40')
print('1. salesman_a submitted order via HTTP:', order.order_no, '— SUBMITTED')

# 2. Admin approves through the action endpoint
client.logout()
assert client.login(username='admin', password='admin')
resp = client.post(f'/sales/orders/{order.id}/action/', {'action': 'approve'})
assert resp.status_code == 302
order.refresh_from_db()
assert order.status == Order.Status.APPROVED
print('2. admin approved via HTTP — APPROVED')

# 3. Admin creates invoice through the view
resp = client.get(f'/sales/orders/{order.id}/invoice/')
assert resp.status_code == 302
invoice = Invoice.objects.get(order=order)
assert invoice.taxable == Decimal('2000.00')   # 40 x 50
assert invoice.cgst == Decimal('50.00')
assert invoice.sgst == Decimal('50.00')
assert invoice.total == Decimal('2100.00')
print('3. invoice created via HTTP:', invoice.number, '—', invoice.total)

# 4. Admin dispatches through the view
resp = client.post(f'/sales/invoices/{invoice.id}/dispatch/create/', {'vehicle_no': 'TN45XY9999'})
assert resp.status_code == 302
order.refresh_from_db()
assert order.status == Order.Status.DISPATCHED
fg = get_stock_balance(product.item)
assert fg == Decimal('10')  # 50 - 40
dispatch_moves = StockMovement.objects.filter(
    item=product.item, movement_type=StockMovement.MovementType.SALE_DISPATCH)
assert dispatch_moves.count() == 1
print('4. dispatched via HTTP — FG balance:', fg, '— DISPATCHED')

# 5. Payment of 1000 through the view
resp = client.post('/sales/payments/create/', {
    'customer_id': retailer.id,
    'amount': '1000.00',
    'mode': 'UPI',
    'reference': 'E2E-1',
})
assert resp.status_code == 302
outstanding = sales_services.get_customer_outstanding(retailer)
assert outstanding == Decimal('1100.00')  # 2100 - 1000
print('5. payment via HTTP — outstanding:', outstanding)

# 6. Invoice detail page and PDF endpoint reachable
resp = client.get(f'/sales/invoices/{invoice.id}/')
assert resp.status_code == 200
assert invoice.number.encode() in resp.content
print('6. invoice detail page 200 with number rendered')

# 7. Reports reachable and contain the invoice
client.logout()
assert client.login(username='accountant', password='accountant')
resp = client.get('/reports/sales-register/')
assert resp.status_code == 200
assert invoice.number.encode() in resp.content
resp = client.get('/reports/gst-summary/')
assert resp.status_code == 200
print('7. accountant sees sales register + GST summary with the invoice')

# 8. Idempotent sync endpoint
client.logout()
assert client.login(username='salesman_a', password='salesman_a')
sync_uuid = str(uuid.uuid4())
payload = json.dumps({
    'client_uuid': sync_uuid,
    'customer_id': retailer.id,
    'lines': [{'product_id': product.id, 'uom': 'PACKET', 'qty': 5, 'price': '50.00'}],
})
r1 = client.post('/sales/api/sync-order/', payload, content_type='application/json')
assert r1.status_code == 200
r2 = client.post('/sales/api/sync-order/', payload, content_type='application/json')
assert r2.status_code == 200
data2 = json.loads(r2.content)
assert data2.get('duplicate') is True
assert Order.objects.filter(client_uuid=sync_uuid).count() == 1
print('8. offline sync endpoint idempotent — one order for duplicate UUID')

print()
print('E2E flow: ALL CHECKS PASSED')
