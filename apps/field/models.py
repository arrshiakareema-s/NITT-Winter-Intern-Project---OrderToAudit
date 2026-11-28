"""
Salesman visit log with GPS check-in.
"""

from django.contrib.auth.models import User
from django.db import models

from apps.masters.models import Customer


class Visit(models.Model):
    """One check-in by a salesman at a customer's shop."""

    class Purpose(models.TextChoices):
        ORDER = 'ORDER', 'Take order'
        COLLECTION = 'COLLECTION', 'Collect payment'
        FOLLOW_UP = 'FOLLOW_UP', 'Follow-up'
        OTHER = 'OTHER', 'Other'

    salesman = models.ForeignKey(User, on_delete=models.PROTECT, related_name='visits')
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name='visits')
    checked_in_at = models.DateTimeField(db_index=True)
    purpose = models.CharField(max_length=12, choices=Purpose.choices, default=Purpose.ORDER)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    accuracy_m = models.PositiveIntegerField(null=True, blank=True)
    distance_m = models.PositiveIntegerField(null=True, blank=True)  # from customer's known location
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['-checked_in_at']
        indexes = [models.Index(fields=['salesman', 'checked_in_at'])]

    def __str__(self):
        return f"{self.salesman.username} @ {self.customer.name} {self.checked_in_at:%Y-%m-%d %H:%M}"

    @property
    def has_gps(self) -> bool:
        return self.latitude is not None and self.longitude is not None

    @property
    def off_site(self) -> bool:
        from apps.field.services import OFF_SITE_METRES
        return self.distance_m is not None and self.distance_m > OFF_SITE_METRES
