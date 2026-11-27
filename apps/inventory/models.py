"""
Inventory models: StockMovement, Batch.
Ledger-based stock - balance computed from movements.
"""

from decimal import Decimal
from django.db import models
from django.contrib.auth.models import User
from apps.masters.models import Item, Unit
from apps.core.money import q2, q3, q4


class Batch(models.Model):
    """Batch tracking for items with expiry."""
    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name='batches')
    batch_no = models.CharField(max_length=50)
    mfg_date = models.DateField()
    expiry_date = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        unique_together = ['item', 'batch_no']
        ordering = ['expiry_date', 'batch_no']
        indexes = [
            models.Index(fields=['item', 'expiry_date']),
        ]
    
    def __str__(self):
        return f"{self.item.code} - {self.batch_no} (exp: {self.expiry_date})"
    
    @property
    def is_expired(self):
        from django.utils import timezone
        return self.expiry_date < timezone.now().date()
    
    @property
    def days_to_expiry(self):
        from django.utils import timezone
        return (self.expiry_date - timezone.now().date()).days


class StockMovement(models.Model):
    """Immutable stock ledger - every change is a row."""
    
    class MovementType(models.TextChoices):
        OPENING = 'OPENING', 'Opening Stock'
        PURCHASE = 'PURCHASE', 'Purchase Receipt'
        PRODUCTION_ISSUE = 'PRODUCTION_ISSUE', 'Production Issue'
        PRODUCTION_OUTPUT = 'PRODUCTION_OUTPUT', 'Production Output'
        COST_ADJUSTMENT = 'COST_ADJUSTMENT', 'Cost Adjustment'
        SALE_DISPATCH = 'SALE_DISPATCH', 'Sale Dispatch'
        SALES_RETURN = 'SALES_RETURN', 'Sales Return'
        ADJUSTMENT = 'ADJUSTMENT', 'Stock Adjustment'
        REVERSAL = 'REVERSAL', 'Reversal'
    
    class SourceType(models.TextChoices):
        PURCHASE = 'purchase', 'Purchase'
        PRODUCTION_RUN = 'production_run', 'Production Run'
        DISPATCH = 'dispatch', 'Dispatch'
        CREDIT_NOTE = 'credit_note', 'Credit Note'
        ADJUSTMENT = 'adjustment', 'Adjustment'
        OPENING = 'opening', 'Opening'
        BATCH = 'batch', 'Batch'
    
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name='movements')
    date = models.DateField(db_index=True)
    qty = models.DecimalField(max_digits=14, decimal_places=3)  # signed
    value = models.DecimalField(max_digits=14, decimal_places=2)  # signed, money
    movement_type = models.CharField(max_length=20, choices=MovementType.choices)
    source_type = models.CharField(max_length=20, choices=SourceType.choices)
    source_id = models.CharField(max_length=50)  # PK of source document
    batch = models.ForeignKey(Batch, on_delete=models.SET_NULL, null=True, blank=True, related_name='movements')
    reversal_of = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True, related_name='reversals')
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='stock_movements')
    created_at = models.DateTimeField(auto_now_add=True)
    notes = models.TextField(blank=True)
    
    class Meta:
        ordering = ['date', 'created_at', 'id']
        indexes = [
            models.Index(fields=['item', 'date']),
            models.Index(fields=['source_type', 'source_id']),
            models.Index(fields=['movement_type']),
        ]
    
    def __str__(self):
        sign = '+' if self.qty >= 0 else ''
        return f"{self.item.code} {sign}{self.qty} ({self.movement_type})"
    
    @property
    def is_receipt(self) -> bool:
        return self.qty > 0
    
    @property
    def is_issue(self) -> bool:
        return self.qty < 0
    
    @property
    def unit_cost(self) -> Decimal:
        """Cost per unit (absolute)."""
        if self.qty == 0:
            return Decimal('0')
        return q4(abs(self.value) / abs(self.qty))