"""
Pytest configuration and shared fixtures.
"""

import datetime
from decimal import Decimal

import pytest
from django.contrib.auth.models import User, Group
from django.utils import timezone

from apps.core.models import Setting
from apps.core.permissions import Role
from apps.masters.models import Unit, Item, Product, Customer, Supplier, Bom, BomLine


BENCHMARK_DATE = timezone.datetime(2026, 11, 1).date()


@pytest.fixture
def benchmark_date():
    return BENCHMARK_DATE


@pytest.fixture(autouse=True)
def enable_db_access(db):
    """Ensure every test has db access."""
    pass


@pytest.fixture
def units(db):
    """Create standard units."""
    specs = [
        ('g', 'Gram', 'mass', Decimal('1'), True),
        ('kg', 'Kilogram', 'mass', Decimal('1000'), False),
        ('ml', 'Millilitre', 'volume', Decimal('1'), True),
        ('L', 'Litre', 'volume', Decimal('1000'), False),
        ('piece', 'Piece', 'count', Decimal('1'), True),
        ('packet', 'Packet', 'count', Decimal('1'), False),
    ]
    result = {}
    for code, name, dim, to_base, is_base in specs:
        result[code] = Unit.objects.create(code=code, name=name, dimension=dim,
                                           to_base=to_base, is_base=is_base)
    return result


@pytest.fixture
def items(db, units):
    """Create standard benchmark items."""
    specs = [
        ('RM-FLOUR', 'Wheat Flour', Item.Type.RAW, 'kg'),
        ('RM-OIL', 'Cooking Oil', Item.Type.RAW, 'L'),
        ('RM-SPICE', 'Spice Mix', Item.Type.RAW, 'kg'),
        ('PK-POUCH', 'Pouch 200g', Item.Type.PACK, 'piece'),
        ('PK-CARTON', 'Carton', Item.Type.PACK, 'piece'),
        ('FG-MURUKKU', 'Murukku 200g', Item.Type.FG, 'packet'),
    ]
    result = {}
    for code, name, itype, uom_code in specs:
        result[code] = Item.objects.create(code=code, name=name, type=itype,
                                           stock_uom=units[uom_code])
    return result


@pytest.fixture
def product(db, items):
    """Create the Murukku product."""
    return Product.objects.create(
        item=items['FG-MURUKKU'],
        family='Murukku',
        pack_size_g=Decimal('200'),
        hsn='21069099',
        gst_rate=Decimal('5.00'),
        packs_per_carton=20,
        default_price=Decimal('50.00'),
    )


@pytest.fixture
def bom(db, product, items, units):
    """Create the benchmark BOM."""
    bom = Bom.objects.create(product=product, version=1,
                             expected_yield=Decimal('200'), is_active=True)
    lines = [
        (items['RM-FLOUR'], Decimal('40'), units['kg']),
        (items['RM-OIL'], Decimal('10'), units['L']),
        (items['RM-SPICE'], Decimal('1.2'), units['kg']),
        (items['PK-POUCH'], Decimal('200'), units['piece']),
        (items['PK-CARTON'], Decimal('10'), units['piece']),
    ]
    for item, qty, uom in lines:
        BomLine.objects.create(bom=bom, item=item, qty_per_batch=qty, uom=uom)
    return bom


@pytest.fixture
def customers(db):
    """Create benchmark customers."""
    retailer = Customer.objects.create(
        name='Retailer A', type=Customer.Type.RETAILER,
        gstin='33BBBBB1111B1Z6', state_code='33',
        address='Trichy, TN', credit_days=30,
    )
    distributor = Customer.objects.create(
        name='Distributor B', type=Customer.Type.DISTRIBUTOR,
        gstin='29CCCCC2222C1Z7', state_code='29',
        address='Bengaluru, KA', credit_days=45,
    )
    return {'retailer': retailer, 'distributor': distributor}


@pytest.fixture
def users(db):
    """Create one user per role."""
    result = {}
    role_map = {
        'salesman_a': Role.SALESMAN,
        'salesman_b': Role.SALESMAN,
        'admin': Role.ADMIN,
        'production': Role.PRODUCTION,
        'accountant': Role.ACCOUNTANT,
        'owner': Role.OWNER,
    }
    for username, role in role_map.items():
        user = User.objects.create_user(username=username, password='test123')
        group, _ = Group.objects.get_or_create(name=role)
        user.groups.add(group)
        result[username] = user
    return result


@pytest.fixture
def setting(db):
    """Create global settings."""
    s = Setting.get_solo()
    s.seller_name = 'Mithra Cooperative'
    s.seller_gstin = '33AAAAA0000A1Z5'
    s.seller_state_code = '33'
    s.variance_tolerance_pct = Decimal('3.00')
    s.save()
    return s


@pytest.fixture
def seeded(units, items, product, bom, customers, users, setting, benchmark_date):
    """
    Fully seeded benchmark: units, items, product, BOM, customers, users,
    setting, and opening stock.
    """
    from apps.inventory import services as inv_services
    
    opening = [
        (items['RM-FLOUR'], Decimal('100'), Decimal('42.00')),
        (items['RM-OIL'], Decimal('30'), Decimal('140.00')),
        (items['RM-SPICE'], Decimal('5'), Decimal('200.00')),
        (items['PK-POUCH'], Decimal('500'), Decimal('2.50')),
        (items['PK-CARTON'], Decimal('30'), Decimal('15.00')),
        (items['FG-MURUKKU'], Decimal('50'), Decimal('30.00')),
    ]
    for item, qty, rate in opening:
        inv_services.post_opening_stock(item, qty, rate, users['owner'],
                                         date=benchmark_date - datetime.timedelta(days=30))
    
    # Assign salesmen to customers (as seed_benchmark does)
    customers['retailer'].assigned_salesman = users['salesman_a']
    customers['retailer'].save()
    customers['distributor'].assigned_salesman = users['salesman_b']
    customers['distributor'].save()
    
    return {
        'units': units,
        'items': items,
        'product': product,
        'bom': bom,
        'customers': customers,
        'users': users,
        'setting': setting,
    }