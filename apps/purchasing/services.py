"""
Purchasing services: create purchase, post to stock.
"""

from decimal import Decimal
from django.db import transaction
from apps.purchasing.models import Purchase, PurchaseLine
from apps.inventory import services as inv_services
from apps.core.models import log_audit


@transaction.atomic
def create_purchase(supplier, date, user, lines: list, bill_no: str = '', notes: str = '') -> Purchase:
    """
    Create a purchase with lines and post stock receipts.
    lines: list of dicts {item, qty, uom, rate}
    """
    purchase = Purchase.objects.create(
        supplier=supplier,
        bill_no=bill_no,
        date=date,
        created_by=user,
        notes=notes,
    )
    
    for line_data in lines:
        line = PurchaseLine.objects.create(
            purchase=purchase,
            item=line_data['item'],
            qty=line_data['qty'],
            uom=line_data['uom'],
            rate=line_data['rate'],
        )
        # Post stock receipt
        inv_services.post_purchase_receipt(line, user, date)
    
    log_audit(user, 'Purchase', purchase.id, 'CREATE', after={
        'number': purchase.number,
        'supplier': supplier.name,
        'date': str(date),
        'lines': len(lines),
    })
    
    return purchase