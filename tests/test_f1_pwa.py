"""
F1 tests: offline order sync robustness, PWA service worker scope, manifest icons.
"""

import json
import uuid
from decimal import Decimal

import pytest
from django.urls import reverse

from apps.sales.models import Order


@pytest.fixture
def sync_payload(seeded):
    data = seeded
    product = data['product']
    customer = data['customers']['retailer']
    return {
        'client_uuid': str(uuid.uuid4()),
        'customer_id': customer.id,
        'lines': [{'product_id': product.id, 'uom': 'PACKET', 'qty': 10, 'price': '50.00'}],
    }


def _post_sync(client, payload):
    return client.post(
        reverse('sales:sync_order'),
        data=json.dumps(payload),
        content_type='application/json',
    )


class TestSyncOrderPayloads:
    def test_lines_as_list(self, client, seeded, sync_payload):
        client.force_login(seeded['users']['salesman_a'])
        resp = _post_sync(client, sync_payload)
        assert resp.status_code == 200
        assert json.loads(resp.content)['ok'] is True
        assert Order.objects.filter(client_uuid=sync_payload['client_uuid']).count() == 1

    def test_lines_as_json_string(self, client, seeded, sync_payload):
        """Legacy queued payloads have lines as a JSON string."""
        client.force_login(seeded['users']['salesman_a'])
        payload = dict(sync_payload)
        payload['lines'] = json.dumps(payload['lines'])
        resp = _post_sync(client, payload)
        assert resp.status_code == 200
        assert json.loads(resp.content)['ok'] is True

    def test_duplicate_uuid_returns_duplicate_flag(self, client, seeded, sync_payload):
        client.force_login(seeded['users']['salesman_a'])
        first = _post_sync(client, sync_payload)
        assert first.status_code == 200
        second = _post_sync(client, sync_payload)
        assert second.status_code == 200
        data = json.loads(second.content)
        assert data['duplicate'] is True
        assert Order.objects.filter(client_uuid=sync_payload['client_uuid']).count() == 1


class TestSyncOrderAuth:
    def test_accountant_forbidden(self, client, seeded, sync_payload):
        client.force_login(seeded['users']['accountant'])
        resp = _post_sync(client, sync_payload)
        assert resp.status_code == 403

    def test_salesman_cannot_order_for_other_salesmans_customer(self, client, seeded):
        """salesman_a posting for Distributor B (assigned to salesman_b) -> 403."""
        data = seeded
        payload = {
            'client_uuid': str(uuid.uuid4()),
            'customer_id': data['customers']['distributor'].id,
            'lines': [{'product_id': data['product'].id, 'uom': 'PACKET',
                       'qty': 5, 'price': '50.00'}],
        }
        client.force_login(data['users']['salesman_a'])
        resp = _post_sync(client, payload)
        assert resp.status_code == 403
        assert Order.objects.filter(client_uuid=payload['client_uuid']).count() == 0

    def test_admin_allowed(self, client, seeded, sync_payload):
        client.force_login(seeded['users']['admin'])
        resp = _post_sync(client, sync_payload)
        assert resp.status_code == 200


class TestSyncOrderBadPayloads:
    def test_bad_lines_returns_400_not_500(self, client, seeded, sync_payload):
        client.force_login(seeded['users']['salesman_a'])
        payload = dict(sync_payload)
        payload['lines'] = 12345  # neither list nor string
        resp = _post_sync(client, payload)
        assert resp.status_code == 400
        assert json.loads(resp.content)['ok'] is False

    def test_missing_fields_400(self, client, seeded):
        client.force_login(seeded['users']['salesman_a'])
        resp = _post_sync(client, {'client_uuid': str(uuid.uuid4())})
        assert resp.status_code == 400

    def test_unknown_product_400(self, client, seeded, sync_payload):
        client.force_login(seeded['users']['salesman_a'])
        payload = dict(sync_payload)
        payload['lines'] = [{'product_id': 999999, 'uom': 'PACKET', 'qty': 1, 'price': '50.00'}]
        resp = _post_sync(client, payload)
        assert resp.status_code == 400


class TestPWA:
    def test_sw_scope_header(self, client):
        resp = client.get(reverse('pwa:service_worker'))
        assert resp.status_code == 200
        assert resp['Service-Worker-Allowed'] == '/'

    def test_manifest_has_icons(self, client):
        resp = client.get(reverse('pwa:manifest'))
        assert resp.status_code == 200
        data = json.loads(resp.content)
        assert len(data['icons']) >= 2
        for icon in data['icons']:
            assert icon['src']
            assert icon['sizes']
            assert icon['type'] == 'image/png'
            assert 'purpose' in icon
        # Icon files exist on disk (static)
        import os
        from django.conf import settings
        for icon in data['icons']:
            path = os.path.join(settings.BASE_DIR, icon['src'].lstrip('/'))
            assert os.path.exists(path), f"icon missing: {path}"
            assert os.path.getsize(path) > 100, f"icon too small: {path}"