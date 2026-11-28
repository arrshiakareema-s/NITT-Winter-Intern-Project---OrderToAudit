"""Salesman visit log with GPS check-in."""

from decimal import Decimal

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command

from apps.field import services
from apps.field.models import Visit
from apps.masters.models import Customer

SHOP = ('10.805000', '78.685000')         # Trichy
NEAR = ('10.805500', '78.685000')         # ~56 m north
FAR = ('10.815000', '78.685000')          # ~1.1 km north


@pytest.fixture
def seeded(db):
    call_command('seed_benchmark')
    return {
        'a': User.objects.get(username='salesman_a'),
        'retailer': Customer.objects.get(name='Retailer A'),
        'distributor': Customer.objects.get(name='Distributor B'),
    }


def test_haversine():
    assert services.haversine_m(*SHOP, *NEAR) == 56
    assert 1100 <= services.haversine_m(*SHOP, *FAR) <= 1120


def test_first_good_fix_learns_shop_location(seeded):
    v = services.check_in(seeded['a'], seeded['retailer'], latitude=SHOP[0], longitude=SHOP[1],
                          accuracy_m=20)
    seeded['retailer'].refresh_from_db()
    assert seeded['retailer'].latitude == Decimal(SHOP[0])
    assert v.distance_m == 0 and not v.off_site


def test_poor_fix_does_not_learn_location(seeded):
    services.check_in(seeded['a'], seeded['retailer'], latitude=SHOP[0], longitude=SHOP[1],
                      accuracy_m=500)
    seeded['retailer'].refresh_from_db()
    assert seeded['retailer'].latitude is None


def test_later_checkins_measured_and_flagged(seeded):
    services.check_in(seeded['a'], seeded['retailer'], latitude=SHOP[0], longitude=SHOP[1], accuracy_m=10)
    near = services.check_in(seeded['a'], seeded['retailer'], latitude=NEAR[0], longitude=NEAR[1], accuracy_m=10)
    far = services.check_in(seeded['a'], seeded['retailer'], latitude=FAR[0], longitude=FAR[1], accuracy_m=10)
    assert near.distance_m == 56 and not near.off_site
    assert far.off_site


def test_checkin_without_gps_is_kept(seeded):
    v = services.check_in(seeded['a'], seeded['retailer'])
    assert not v.has_gps and v.distance_m is None


def test_bad_coordinates_rejected(seeded):
    with pytest.raises(ValueError):
        services.check_in(seeded['a'], seeded['retailer'], latitude='95', longitude='78')
    with pytest.raises(ValueError):
        services.check_in(seeded['a'], seeded['retailer'], latitude='10.8')


def test_salesman_sees_only_own_customers_and_visits(seeded, client):
    client.force_login(seeded['a'])
    resp = client.post('/field/visits/check-in/', {
        'customer_id': seeded['distributor'].id, 'latitude': SHOP[0], 'longitude': SHOP[1]})
    assert resp.status_code == 404           # Distributor B belongs to salesman B
    resp = client.post('/field/visits/check-in/', {
        'customer_id': seeded['retailer'].id, 'latitude': SHOP[0], 'longitude': SHOP[1],
        'accuracy': '15', 'purpose': 'ORDER', 'then': 'order'})
    assert resp.status_code == 302 and f"customer={seeded['retailer'].id}" in resp['Location']
    page = client.get('/field/visits/').content.decode()
    assert 'Retailer A' in page and 'Route on map' in page
    order_page = client.get(resp['Location']).content.decode()
    assert 'selected>Retailer A' in order_page


def test_admin_sees_all_visits(seeded, client):
    services.check_in(seeded['a'], seeded['retailer'])
    client.force_login(User.objects.get(username='admin'))
    page = client.get('/field/visits/').content.decode()
    assert 'salesman_a' in page
    assert client.post('/field/visits/check-in/', {'customer_id': seeded['retailer'].id}).status_code == 403


def test_production_cannot_see_visits(seeded, client):
    client.force_login(User.objects.get(username='production'))
    assert client.get('/field/visits/').status_code == 403
    assert Visit.objects.count() == 0
