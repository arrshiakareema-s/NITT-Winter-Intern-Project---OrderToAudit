"""
Idempotency tests: posting the same client_uuid twice creates one order.
"""

import uuid
from decimal import Decimal

import pytest

from apps.sales.models import Order
from apps.sales import services as sales_services


class TestIdempotency:
    def test_same_client_uuid_creates_one_order(self, seeded, benchmark_date):
        data = seeded
        users = data['users']
        product = data['product']
        customer = data['customers']['retailer']
        
        client_uuid = uuid.uuid4()
        lines = [{'product': product, 'uom': 'PACKET', 'qty': Decimal('10'),
                  'price': Decimal('50.00')}]
        
        order1 = sales_services.create_order(
            customer=customer, salesman=users['salesman_a'], date=benchmark_date,
            lines=lines, client_uuid=client_uuid, user=users['salesman_a'],
        )
        
        with pytest.raises(sales_services.OrderAlreadyExistsError):
            sales_services.create_order(
                customer=customer, salesman=users['salesman_a'], date=benchmark_date,
                lines=lines, client_uuid=client_uuid, user=users['salesman_a'],
            )
        
        assert Order.objects.filter(client_uuid=client_uuid).count() == 1
        assert Order.objects.filter(customer=customer).count() == 1
    
    def test_different_uuids_create_multiple_orders(self, seeded, benchmark_date):
        data = seeded
        users = data['users']
        product = data['product']
        customer = data['customers']['retailer']
        
        lines = [{'product': product, 'uom': 'PACKET', 'qty': Decimal('10'),
                  'price': Decimal('50.00')}]
        
        sales_services.create_order(
            customer=customer, salesman=users['salesman_a'], date=benchmark_date,
            lines=lines, client_uuid=uuid.uuid4(), user=users['salesman_a'],
        )
        sales_services.create_order(
            customer=customer, salesman=users['salesman_a'], date=benchmark_date,
            lines=lines, client_uuid=uuid.uuid4(), user=users['salesman_a'],
        )
        
        assert Order.objects.filter(customer=customer).count() == 2