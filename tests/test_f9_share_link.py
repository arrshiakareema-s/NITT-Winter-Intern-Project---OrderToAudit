"""
F9 tests: public shareable invoice PDF link with signed, expiring token.
(Rename to test_f9_share_link.py when F9 code lands.)
"""

import datetime
from decimal import Decimal

import pytest
from django.core import signing
from django.urls import reverse

from apps.sales import services as sales_services


@pytest.fixture
def shared_invoice(seeded, benchmark_date):
    data = seeded
    order = sales_services.create_order(
        customer=data['customers']['retailer'],
        salesman=data['users']['salesman_a'],
        date=benchmark_date,
        lines=[{'product': data['product'], 'uom': 'PACKET',
                'qty': Decimal('20'), 'price': Decimal('50.00')}],
        user=data['users']['salesman_a'],
    )
    sales_services.approve_order(order, data['users']['admin'])
    invoice = sales_services.create_invoice(order, data['users']['admin'], date=benchmark_date)
    return data, invoice


def _token(invoice):
    return signing.dumps({'invoice': invoice.id}, salt='invoice-share')


class TestPublicShareLink:
    def test_valid_token_returns_pdf(self, client, seeded, benchmark_date, shared_invoice):
        data, invoice = shared_invoice
        resp = client.get(f"/sales/i/{_token(invoice)}/")
        assert resp.status_code == 200
        assert resp.content[:4] == b'%PDF'
    
    def test_tampered_token_404(self, client, shared_invoice):
        _, invoice = shared_invoice
        resp = client.get(f"/sales/i/{_token(invoice)}x/")
        assert resp.status_code == 404
    
    def test_expired_token_410(self, client, shared_invoice, monkeypatch):
        _, invoice = shared_invoice
        import apps.sales.views as sales_views
        monkeypatch.setattr(sales_views, 'INVOICE_SHARE_MAX_AGE', -1)
        resp = client.get(f"/sales/i/{_token(invoice)}/")
        assert resp.status_code == 410
    
    def test_whatsapp_link_is_encoded(self, client, seeded, shared_invoice):
        data, invoice = shared_invoice
        client.force_login(data['users']['admin'])
        resp = client.get(f"/sales/invoices/{invoice.id}/")
        assert resp.status_code == 200
        content = resp.content.decode()
        assert 'wa.me' in content
        # Encoded: no raw spaces in the query part
        assert '%20' in content
        link = content.split('href="https://wa.me')[1].split('"')[0]
        assert ' ' not in link.split('?text=')[1].split('"')[0]
    
    def test_mailto_link_present(self, client, seeded, shared_invoice):
        data, invoice = shared_invoice
        client.force_login(data['users']['admin'])
        resp = client.get(f"/sales/invoices/{invoice.id}/")
        content = resp.content.decode()
        assert 'mailto:' in content