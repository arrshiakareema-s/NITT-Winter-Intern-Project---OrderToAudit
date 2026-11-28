"""
Visit check-in: record GPS, learn the shop's location on the first good
fix, and measure later check-ins against it.

GPS maths is geometry, not money, so floats are fine here (the no-float
rule covers money, tax and stock modules).
"""

import math
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.core.models import log_audit
from apps.field.models import Visit

OFF_SITE_METRES = 300          # check-in further than this from the shop is flagged
GOOD_FIX_METRES = 100          # accuracy needed to learn a shop's location


def haversine_m(lat1, lon1, lat2, lon2) -> int:
    r = 6371000.0
    p1, p2 = math.radians(float(lat1)), math.radians(float(lat2))
    dp = p2 - p1
    dl = math.radians(float(lon2) - float(lon1))
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return int(round(2 * r * math.asin(math.sqrt(a))))


def _coord(value, low, high):
    if value in (None, ''):
        return None
    d = Decimal(str(value)).quantize(Decimal('0.000001'))
    if not (Decimal(low) <= d <= Decimal(high)):
        raise ValueError('GPS coordinate out of range')
    return d


@transaction.atomic
def check_in(salesman, customer, purpose=Visit.Purpose.ORDER, latitude=None, longitude=None,
             accuracy_m=None, notes='') -> Visit:
    lat = _coord(latitude, -90, 90)
    lng = _coord(longitude, -180, 180)
    if (lat is None) != (lng is None):
        raise ValueError('Both latitude and longitude are needed')
    accuracy = int(Decimal(str(accuracy_m))) if accuracy_m not in (None, '') else None

    distance = None
    if lat is not None:
        if customer.latitude is not None and customer.longitude is not None:
            distance = haversine_m(lat, lng, customer.latitude, customer.longitude)
        elif accuracy is not None and accuracy <= GOOD_FIX_METRES:
            # First good fix at this shop becomes its known location
            customer.latitude, customer.longitude = lat, lng
            customer.save(update_fields=['latitude', 'longitude'])
            distance = 0

    visit = Visit.objects.create(
        salesman=salesman, customer=customer, checked_in_at=timezone.now(),
        purpose=purpose, latitude=lat, longitude=lng, accuracy_m=accuracy,
        distance_m=distance, notes=notes[:200],
    )
    log_audit(salesman, 'Visit', visit.id, 'CREATE', after={
        'customer': customer.name, 'purpose': purpose,
        'gps': f"{lat},{lng}" if lat is not None else 'none', 'distance_m': distance,
    })
    return visit


def route_url(visits) -> str:
    """Google Maps directions link through the day's GPS check-ins, in order."""
    points = [f"{v.latitude},{v.longitude}" for v in visits if v.has_gps]
    if not points:
        return ''
    return 'https://www.google.com/maps/dir/' + '/'.join(points)
