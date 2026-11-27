"""
Reconcile stock: recompute balances from ledger and print per item.
"""

from decimal import Decimal
from django.core.management.base import BaseCommand
from apps.masters.models import Item
from apps.inventory.selectors import get_stock_balance, get_stock_value, get_item_wac


class Command(BaseCommand):
    help = 'Recompute and print stock balances from the ledger'

    def add_arguments(self, parser):
        parser.add_argument('--type', type=str, default=None, 
                            help='Filter by item type (RAW, PACK, FG)')

    def handle(self, *args, **options):
        items = Item.objects.filter(is_active=True)
        if options['type']:
            items = items.filter(type=options['type'])
        
        self.stdout.write(f"{'Code':<15} {'Name':<25} {'Type':<6} {'Balance':>12} {'Value':>12} {'WAC':>10}")
        self.stdout.write('-' * 85)
        
        for item in items:
            balance = get_stock_balance(item)
            value = get_stock_value(item)
            wac = get_item_wac(item)
            self.stdout.write(
                f"{item.code:<15} {item.name:<25} {item.type:<6} "
                f"{balance:>12} {value:>12.2f} {wac:>10.4f}"
            )
        
        self.stdout.write(self.style.SUCCESS(
            f"Reconciled {items.count()} items from ledger (no cached balances used)."
        ))