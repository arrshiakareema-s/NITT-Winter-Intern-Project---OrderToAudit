"""
F2 tests: server-side pricing — client-supplied prices are ignored;
CustomerPrice overrides apply per customer; expired lists ignored.
(Rename to test_f2_pricing.py when F2 code lands.)
"""

import datetime
from decimal import Decimal

import pytest

from apps.sales import services as sales_services
from apps.sales.models import OrderLine
from apps.masters.models import PriceList, CustomerPrice


class TestServerSidePricing:
    def test_client_price_ignored(self, seeded, benchmark_date):
        """Posting price 1.00 still creates the line at default 50.00."""
        data = seeded
        order = sales_services.create_order(
            customer=data['customers']['retailer'],
            salesman=data['users']['salesman_a'],
            date=benchmark_date,
            lines=[{'product': data['product'], 'uom': 'PACKET',
                    'qty': Decimal('10'), 'price': Decimal('1.00')}],
            user=data['users']['salesman_a'],
        )
        line = order.lines.first()
        assert line.price == Decimal('50.00')

    def test_customer_price_applies_to_that_customer_only(self, seeded, benchmark_date):
        data = seeded
        price_list = PriceList.objects.create(
            name='Retailer A list', effective_from=benchmark_date - datetime.timedelta(days=10),
        )
        CustomerPrice.objects.create(
            price_list=price_list,
            customer=data['customers']['retailer'],
            product=data['product'],
            price=Decimal('48.00'),
        )
        order_a = sales_services.create_order(
            customer=data['customers']['retailer'],
            salesman=data['users']['salesman_a'],
            date=benchmark_date,
            lines=[{'product': data['product'], 'uom': 'PACKET',
                    'qty': Decimal('10'), 'price': Decimal('1.00')}],
            user=data['users']['salesman_a'],
        )
        order_b = sales_services.create_order(
            customer=data['customers']['distributor'],
            salesman=data['users']['salesman_b'],
            date=benchmark_date,
            lines=[{'product': data['product'], 'uom': 'PACKET',
                    'qty': Decimal('10'), 'price': Decimal('1.00')}],
            user=data['users']['salesman_b'],
        )
        assert order_a.lines.first().price == Decimal('48.00')
        assert order_b.lines.first().price == Decimal('50.00')

    def test_expired_price_list_ignored(self, seeded, benchmark_date):
        data = seeded
        expired = PriceList.objects.create(
            name='Old list',
            effective_from=benchmark_date - datetime.timedelta(days=60),
            effective_to=benchmark_date - datetime.timedelta(days=30),
        )
        CustomerPrice.objects.create(
            price_list=expired,
            customer=data['customers']['retailer'],
            product=data['product'],
            price=Decimal('40.00'),
        )
        order = sales_services.create_order(
            customer=data['customers']['retailer'],
            salesman=data['users']['salesman_a'],
            date=benchmark_date,
            lines=[{'product': data['product'], 'uom': 'PACKET',
                    'qty': Decimal('10'), 'price': Decimal('1.00')}],
            user=data['users']['salesman_a'],
        )
        assert order.lines.first().price == Decimal('50.00')

    def test_price_on_approved_date(self, seeded, benchmark_date):
        """A price list not yet effective on the order date is ignored."""
        data = seeded
        future_list = PriceList.objects.create(
            name='Future list', effective_from=benchmark_date + datetime.timedelta(days=5),
        )
        CustomerPrice.objects.create(
            price_list=future_list,
            customer=data['customers']['retailer'],
            product=data['product'],
            price=Decimal('42.00'),
        )
        order = sales_services.create_order(
            customer=data['customers']['retailer'],
            salesman=data['users']['salesman_a'],
            date=benchmark_date,
            lines=[{'product': data['product'], 'uom': 'PACKET',
                    'qty': Decimal('10'), 'price': Decimal('1.00')}],
            user=data['users']['salesman_a'],
        )
        assert order.lines.first().price == Decimal('50.00')