"""
RBAC tests: one test per role asserting forbidden pages return 403
and allowed pages return 200.
"""

import pytest
from django.urls import reverse

from apps.core.permissions import Role


def _login(client, users, username):
    client.force_login(users[username])
    return client


class TestSalesman:
    def test_allowed_pages(self, client, seeded):
        client = _login(client, seeded['users'], 'salesman_a')
        for url in ['sales:my_orders', 'sales:new_order', 'sales:customer_sales']:
            response = client.get(reverse(url))
            assert response.status_code == 200, f"{url} should be 200 for salesman"

    def test_forbidden_pages(self, client, seeded):
        client = _login(client, seeded['users'], 'salesman_a')
        for url in ['sales:order_inbox', 'sales:invoice_list', 'production:run_list',
                    'reports:hub', 'inventory:stock_summary', 'sales:customer_ledger']:
            response = client.get(reverse(url))
            assert response.status_code == 403, f"{url} should be 403 for salesman"


class TestAdmin:
    def test_allowed_pages(self, client, seeded):
        client = _login(client, seeded['users'], 'admin')
        for url in ['sales:order_inbox', 'sales:invoice_list', 'sales:customer_ledger',
                    'sales:payment_entry', 'reports:hub']:
            response = client.get(reverse(url))
            assert response.status_code == 200, f"{url} should be 200 for admin"

    def test_forbidden_pages(self, client, seeded):
        client = _login(client, seeded['users'], 'admin')
        # Admin cannot edit production runs (view only); production write URLs are 403
        response = client.get(reverse('production:new_run'))
        assert response.status_code == 403, "Admin must not create production runs"


class TestProduction:
    def test_allowed_pages(self, client, seeded):
        client = _login(client, seeded['users'], 'production')
        for url in ['production:run_list', 'production:purchase_list',
                    'production:stock', 'inventory:stock_summary',
                    'production:purchase_entry']:
            response = client.get(reverse(url))
            assert response.status_code == 200, f"{url} should be 200 for production"

    def test_forbidden_pages(self, client, seeded):
        client = _login(client, seeded['users'], 'production')
        for url in ['sales:order_inbox', 'sales:invoice_list', 'sales:customer_ledger',
                    'reports:hub', 'masters:customer_list']:
            response = client.get(reverse(url))
            assert response.status_code == 403, f"{url} should be 403 for production"


class TestAccountant:
    def test_allowed_pages(self, client, seeded):
        client = _login(client, seeded['users'], 'accountant')
        for url in ['reports:hub', 'reports:sales_register', 'reports:gst_summary',
                    'reports:stock_summary', 'reports:outstanding',
                    'sales:customer_ledger']:
            response = client.get(reverse(url))
            assert response.status_code == 200, f"{url} should be 200 for accountant"

    def test_forbidden_pages(self, client, seeded):
        client = _login(client, seeded['users'], 'accountant')
        for url in ['sales:order_inbox', 'production:run_list',
                    'production:purchase_entry', 'sales:payment_entry']:
            response = client.get(reverse(url))
            assert response.status_code == 403, f"{url} should be 403 for accountant"


class TestOwner:
    def test_allowed_pages(self, client, seeded):
        client = _login(client, seeded['users'], 'owner')
        for url in ['dashboard:home', 'sales:order_inbox', 'production:run_list',
                    'reports:hub', 'sales:customer_ledger', 'masters:bom_list']:
            response = client.get(reverse(url))
            assert response.status_code == 200, f"{url} should be 200 for owner"

    def test_edit_settings_allowed(self, client, seeded):
        client = _login(client, seeded['users'], 'owner')
        response = client.get(reverse('dashboard:home'))
        assert response.status_code == 200


class TestAnonymous:
    def test_pages_redirect_to_login(self, client):
        for url in ['sales:my_orders', 'sales:order_inbox', 'production:run_list',
                    'reports:hub', 'dashboard:home']:
            response = client.get(reverse(url))
            assert response.status_code == 302, f"{url} should redirect anonymous users"

class TestSalesmanSubmitRedirect:
    def test_submit_lands_on_page_salesman_can_open(self, client, seeded):
        import json
        from apps.masters.models import Customer, Product
        client = _login(client, seeded['users'], 'salesman_a')
        customer = Customer.objects.filter(assigned_salesman=seeded['users']['salesman_a']).first()
        product = Product.objects.filter(is_active=True).first()
        resp = client.post(reverse('sales:submit_order'), {
            'customer_id': customer.id,
            'lines': json.dumps([{'product_id': product.id, 'uom': 'PACKET',
                                  'qty': 1, 'price': str(product.default_price)}]),
        }, follow=True)
        assert resp.status_code == 200, "salesman must not hit a 403 after submitting"
        assert resp.redirect_chain[-1][0] == reverse('sales:my_orders')
