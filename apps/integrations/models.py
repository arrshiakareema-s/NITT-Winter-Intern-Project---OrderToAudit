"""
Integration records: mock e-Invoice registration (IRN) per tax invoice.
"""

from django.contrib.auth.models import User
from django.db import models


class EInvoice(models.Model):
    """IRN registration of a tax invoice with the (mock) Invoice Registration Portal."""

    class Status(models.TextChoices):
        ACTIVE = 'ACT', 'Active'
        CANCELLED = 'CNL', 'Cancelled'

    invoice = models.OneToOneField('sales.Invoice', on_delete=models.PROTECT, related_name='einvoice')
    irn = models.CharField(max_length=64, unique=True)
    ack_no = models.CharField(max_length=20, unique=True)
    ack_date = models.DateTimeField()
    status = models.CharField(max_length=3, choices=Status.choices, default=Status.ACTIVE)
    payload = models.JSONField()          # INV-01 JSON as submitted
    signed_qr = models.TextField()        # mock signed QR payload (base64 JSON)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='einvoices')
    created_at = models.DateTimeField(auto_now_add=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-ack_date']

    def __str__(self):
        return f"IRN {self.irn[:12]}… for {self.invoice.number}"
