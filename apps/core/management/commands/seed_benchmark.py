"""
Seed benchmark data (idempotent).
"""

import datetime
from decimal import Decimal
from django.core.management.base import BaseCommand
from django.contrib.auth.models import User, Group
from django.db import transaction
from django.utils import timezone

from apps.core.models import Setting, DocSequence
from apps.masters.models import Unit, Item, Product, Customer, Supplier, Bom, BomLine
from apps.inventory import services as inv_services
from apps.core.permissions import Role


BENCHMARK_DATE = timezone.datetime(2026, 11, 1).date()


class Command(BaseCommand):
    help = 'Seed benchmark data (idempotent)'

    @transaction.atomic
    def handle(self, *args, **options):
        # ---- Units ----
        units = {}
        unit_specs = [
            ('g', 'Gram', 'mass', Decimal('1'), True),
            ('kg', 'Kilogram', 'mass', Decimal('1000'), False),
            ('ml', 'Millilitre', 'volume', Decimal('1'), True),
            ('L', 'Litre', 'volume', Decimal('1000'), False),
            ('piece', 'Piece', 'count', Decimal('1'), True),
            ('packet', 'Packet', 'count', Decimal('1'), False),
        ]
        for code, name, dim, to_base, is_base in unit_specs:
            unit, created = Unit.objects.get_or_create(
                code=code,
                defaults={'name': name, 'dimension': dim, 'to_base': to_base, 'is_base': is_base},
            )
            units[code] = unit
            if created:
                self.stdout.write(f"  + Unit {code}")

        # ---- Items ----
        items = {}
        item_specs = [
            ('RM-FLOUR', 'Wheat Flour', Item.Type.RAW, 'kg', Decimal('40')),
            ('RM-OIL', 'Cooking Oil', Item.Type.RAW, 'L', Decimal('10')),
            ('RM-SPICE', 'Spice Mix', Item.Type.RAW, 'kg', Decimal('2')),
            ('PK-POUCH', 'Pouch 200g', Item.Type.PACK, 'piece', Decimal('100')),
            ('PK-CARTON', 'Carton', Item.Type.PACK, 'piece', Decimal('20')),
            ('FG-MURUKKU', 'Murukku 200g', Item.Type.FG, 'packet', Decimal('30')),
        ]
        for code, name, itype, uom_code, reorder in item_specs:
            item, created = Item.objects.get_or_create(
                code=code,
                defaults={
                    'name': name,
                    'type': itype,
                    'stock_uom': units[uom_code],
                    'reorder_level': reorder,
                    'track_batch': False,
                },
            )
            items[code] = item
            if created:
                self.stdout.write(f"  + Item {code}")

        # Finished goods are batch-tracked: each run creates a batch with an
        # expiry date, dispatch picks first-expiry-first-out (FEFO).
        if not items['FG-MURUKKU'].track_batch:
            items['FG-MURUKKU'].track_batch = True
            items['FG-MURUKKU'].save(update_fields=['track_batch'])

        # ---- Product ----
        product, created = Product.objects.get_or_create(
            item=items['FG-MURUKKU'],
            defaults={
                'family': 'Murukku',
                'pack_size_g': Decimal('200'),
                'hsn': '21069099',
                'gst_rate': Decimal('5.00'),
                'packs_per_carton': 20,
                'default_price': Decimal('50.00'),
                'shelf_life_days': 45,
            },
        )
        if created:
            self.stdout.write("  + Product Murukku 200g")

        # ---- BOM ----
        bom, created = Bom.objects.get_or_create(
            product=product,
            version=1,
            defaults={'expected_yield': Decimal('200'), 'is_active': True},
        )
        bom_lines = [
            (items['RM-FLOUR'], Decimal('40'), units['kg']),
            (items['RM-OIL'], Decimal('10'), units['L']),
            (items['RM-SPICE'], Decimal('1.2'), units['kg']),
            (items['PK-POUCH'], Decimal('200'), units['piece']),
            (items['PK-CARTON'], Decimal('10'), units['piece']),
        ]
        if created:
            for item, qty, uom in bom_lines:
                BomLine.objects.create(bom=bom, item=item, qty_per_batch=qty, uom=uom)
            self.stdout.write("  + BOM v1")

        # ---- Customers ----
        retailer_a, created = Customer.objects.get_or_create(
            name='Retailer A',
            defaults={
                'type': Customer.Type.RETAILER,
                'gstin': '33BBBBB1111B1Z6',
                'state_code': '33',
                'address': '123 Main St, Trichy, Tamil Nadu',
                'credit_days': 30,
            },
        )
        distributor_b, created = Customer.objects.get_or_create(
            name='Distributor B',
            defaults={
                'type': Customer.Type.DISTRIBUTOR,
                'gstin': '29CCCCC2222C1Z7',
                'state_code': '29',
                'address': '45 Market Rd, Bengaluru, Karnataka',
                'credit_days': 45,
            },
        )
        supplier, created = Supplier.objects.get_or_create(
            name='Supplier S1',
            defaults={'gstin': '33DDDDD3333D1Z8', 'state_code': '33'},
        )

        # ---- Users and roles ----
        role_users = {
            'salesman_a': Role.SALESMAN,
            'salesman_b': Role.SALESMAN,
            'admin': Role.ADMIN,
            'production': Role.PRODUCTION,
            'accountant': Role.ACCOUNTANT,
            'owner': Role.OWNER,
        }
        users = {}
        for username, role in role_users.items():
            user, created = User.objects.get_or_create(username=username)
            if created:
                user.set_password(username)  # password = username
                user.save()
            group, _ = Group.objects.get_or_create(name=role)
            user.groups.add(group)
            users[username] = user
            if created:
                self.stdout.write(f"  + User {username} ({role})")

        # Assign salesmen to customers
        retailer_a.assigned_salesman = users['salesman_a']
        retailer_a.save()
        distributor_b.assigned_salesman = users['salesman_b']
        distributor_b.save()

        # ---- Setting ----
        setting = Setting.get_solo()
        setting.seller_name = 'OrderAudit Demo Co-op'
        setting.seller_gstin = '33AAAAA0000A1Z5'
        setting.seller_address = '1 Cooperative Rd, Tiruchirappalli, Tamil Nadu 620001'
        setting.seller_state_code = '33'
        setting.bank_name = 'Indian Cooperative Bank'
        setting.bank_account = '123456789012'
        setting.bank_ifsc = 'ICBL0001234'
        setting.variance_tolerance_pct = Decimal('3.00')
        setting.save()

        # ---- Opening stock (only if no OPENING movements exist) ----
        from apps.inventory.models import StockMovement
        opening_specs = [
            (items['RM-FLOUR'], Decimal('100'), Decimal('42.00')),
            (items['RM-OIL'], Decimal('30'), Decimal('140.00')),
            (items['RM-SPICE'], Decimal('5'), Decimal('200.00')),
            (items['PK-POUCH'], Decimal('500'), Decimal('2.50')),
            (items['PK-CARTON'], Decimal('30'), Decimal('15.00')),
            (items['FG-MURUKKU'], Decimal('50'), Decimal('30.00')),
        ]
        for item, qty, rate in opening_specs:
            existing = StockMovement.objects.filter(
                item=item, movement_type=StockMovement.MovementType.OPENING
            ).exists()
            if not existing:
                inv_services.post_opening_stock(item, qty, rate, users['owner'], 
                                                 date=BENCHMARK_DATE - datetime.timedelta(days=30))
                self.stdout.write(f"  + Opening {item.code}: {qty} @ {rate}")

        self.stdout.write(self.style.SUCCESS('Benchmark seed complete (idempotent).'))


def get_benchmark_users():
    """Helper to get all benchmark users."""
    return {
        'salesman_a': User.objects.get(username='salesman_a'),
        'salesman_b': User.objects.get(username='salesman_b'),
        'admin': User.objects.get(username='admin'),
        'production': User.objects.get(username='production'),
        'accountant': User.objects.get(username='accountant'),
        'owner': User.objects.get(username='owner'),
    }