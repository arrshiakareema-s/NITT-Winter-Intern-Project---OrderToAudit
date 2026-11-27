"""
Purchasing models: Purchase, PurchaseLine.
"""

from decimal import Decimal
from django.db import models
from django.contrib.auth.models import User
from apps.masters.models import Supplier, Item, Unit
from apps.core.models import DocSequence, log_audit


class Purchase(models.Model):
    """Purchase header."""
    number = models.CharField(max_length=50, unique=True)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name='purchases')
    bill_no = models.CharField(max_length=50, blank=True)
    date = models.DateField(db_index=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='purchases')
    created_at = models.DateTimeField(auto_now_add=True)
    notes = models.TextField(blank=True)
    
    class Meta:
        ordering = ['-date', '-id']
    
    def __str__(self):
        return f"{self.number} - {self.supplier.name}"
    
    def save(self, *args, **kwargs):
        if not self.number:
            self.number = DocSequence.next_number(DocSequence.Kind.PURCHASE, self.date)
        super().save(*args, **kwargs)
    
    def get_total_value(self) -> Decimal:
        return sum((line.get_value() for line in self.lines.all()), Decimal('0'))


class PurchaseLine(models.Model):
    """Purchase line item."""
    purchase = models.ForeignKey(Purchase, on_delete=models.CASCADE, related_name='lines')
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name='purchase_lines')
    qty = models.DecimalField(max_digits=14, decimal_places=3)
    uom = models.ForeignKey(Unit, on_delete=models.PROTECT)
    rate = models.DecimalField(max_digits=14, decimal_places=4)
    
    class Meta:
        ordering = ['id']
    
    def __str__(self):
        return f"{self.item.code} {self.qty} @ {self.rate}"
    
    def get_value(self) -> Decimal:
        from apps.core.money import multiply_qty_rate
        return multiply_qty_rate(self.qty, self.rate)