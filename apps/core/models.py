"""
Core models: Setting, DocSequence, AuditLog.
"""

import json
from decimal import Decimal
from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone


class Setting(models.Model):
    """Singleton model for global settings."""
    seller_name = models.CharField(max_length=100, default='OrderAudit Demo Co-op')
    seller_gstin = models.CharField(max_length=15, default='33AAAAA0000A1Z5')
    seller_address = models.TextField(default='')
    seller_state_code = models.CharField(max_length=2, default='33')  # Tamil Nadu
    bank_name = models.CharField(max_length=100, default='')
    bank_account = models.CharField(max_length=30, default='')
    bank_ifsc = models.CharField(max_length=11, default='')
    variance_tolerance_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('3.00'))
    
    class Meta:
        verbose_name = 'Setting'
        verbose_name_plural = 'Settings'
    
    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)
    
    @classmethod
    def get_solo(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj
    
    def __str__(self):
        return 'Global Settings'


class DocSequence(models.Model):
    """Gapless document numbering per kind per financial year."""
    
    class Kind(models.TextChoices):
        INVOICE = 'INV', 'Invoice'
        CREDIT_NOTE = 'CN', 'Credit Note'
        PURCHASE = 'PUR', 'Purchase'
        PRODUCTION_RUN = 'PRN', 'Production Run'
        ORDER = 'ORD', 'Order'
        DISPATCH = 'DSP', 'Dispatch'
        PAYMENT = 'PAY', 'Payment'
    
    kind = models.CharField(max_length=10, choices=Kind.choices)
    financial_year = models.CharField(max_length=9)  # e.g., 2026-27
    last_no = models.PositiveIntegerField(default=0)
    
    class Meta:
        unique_together = ['kind', 'financial_year']
        ordering = ['kind', 'financial_year']
    
    @classmethod
    def next_number(cls, kind: str, date=None) -> str:
        """Get next gapless number for kind and financial year."""
        from django.db import transaction
        
        if date is None:
            date = timezone.now().date()
        
        # Financial year: April to March
        fy_start = date.year if date.month >= 4 else date.year - 1
        fy_end = fy_start + 1
        financial_year = f"{fy_start}-{str(fy_end)[2:]}"
        
        with transaction.atomic():
            seq, _ = cls.objects.select_for_update().get_or_create(
                kind=kind,
                financial_year=financial_year,
                defaults={'last_no': 0}
            )
            seq.last_no += 1
            seq.save()
            
            prefix = {'INV': 'INV', 'CN': 'CN', 'PUR': 'PUR', 
                      'PRN': 'PRN', 'ORD': 'ORD', 'DSP': 'DSP', 'PAY': 'PAY'}[kind]
            return f"{prefix}/{financial_year}/{seq.last_no:04d}"
    
    def __str__(self):
        return f"{self.kind}/{self.financial_year}/{self.last_no:04d}"


class AuditLog(models.Model):
    """Audit trail for create/update/cancel actions."""
    
    class Action(models.TextChoices):
        CREATE = 'CREATE', 'Create'
        UPDATE = 'UPDATE', 'Update'
        CANCEL = 'CANCEL', 'Cancel'
        POST = 'POST', 'Post'
        REVERSE = 'REVERSE', 'Reverse'
    
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name='audit_logs')
    timestamp = models.DateTimeField(auto_now_add=True)
    model = models.CharField(max_length=50)  # model name
    object_id = models.CharField(max_length=50)  # pk as string
    action = models.CharField(max_length=10, choices=Action.choices)
    before_json = models.JSONField(null=True, blank=True)
    after_json = models.JSONField(null=True, blank=True)
    
    class Meta:
        ordering = ['-timestamp']
        indexes = [
            models.Index(fields=['model', 'object_id']),
            models.Index(fields=['user', 'timestamp']),
        ]
    
    def __str__(self):
        return f"{self.timestamp:%Y-%m-%d %H:%M} {self.user} {self.action} {self.model}#{self.object_id}"


def _json_safe(value):
    """Recursively convert values to JSON-serializable types."""
    from decimal import Decimal
    import datetime as dt
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    return value


def log_audit(user: User, model: str, object_id: str, action: str, 
              before: dict = None, after: dict = None):
    """Helper to create audit log entry."""
    AuditLog.objects.create(
        user=user,
        model=model,
        object_id=str(object_id),
        action=action,
        before_json=_json_safe(before),
        after_json=_json_safe(after),
    )