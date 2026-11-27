"""
Sales models: Order, OrderLine, Invoice, InvoiceLine, CreditNote,
Dispatch, DispatchLine, Payment, PaymentAllocation.
"""

import uuid
from decimal import Decimal
from django.db import models
from django.contrib.auth.models import User
from apps.masters.models import Customer, Product
from apps.core.models import DocSequence, log_audit


class Order(models.Model):
    """Sales order from a salesman."""
    
    class Status(models.TextChoices):
        SUBMITTED = 'SUBMITTED', 'Submitted'
        ON_HOLD = 'ON_HOLD', 'On Hold'
        APPROVED = 'APPROVED', 'Approved'
        REJECTED = 'REJECTED', 'Rejected'
        INVOICED = 'INVOICED', 'Invoiced'
        DISPATCHED = 'DISPATCHED', 'Dispatched'
        CANCELLED = 'CANCELLED', 'Cancelled'
    
    order_no = models.CharField(max_length=50, unique=True)
    client_uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name='orders')
    salesman = models.ForeignKey(User, on_delete=models.PROTECT, related_name='orders')
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.SUBMITTED)
    date = models.DateField(db_index=True)
    shortage_note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['-date', '-id']
        indexes = [
            models.Index(fields=['status']),
            models.Index(fields=['customer', 'status']),
            models.Index(fields=['salesman', 'date']),
        ]
    
    def __str__(self):
        return f"{self.order_no} - {self.customer.name}"
    
    def save(self, *args, **kwargs):
        if not self.order_no:
            self.order_no = DocSequence.next_number(DocSequence.Kind.ORDER, self.date)
        super().save(*args, **kwargs)
    
    def get_total_qty(self) -> Decimal:
        return sum((line.qty for line in self.lines.all()), Decimal('0'))
    
    def get_total_value(self) -> Decimal:
        from apps.core.money import q2, multiply_qty_rate
        total = Decimal('0')
        approved_statuses = [self.Status.APPROVED, self.Status.INVOICED, self.Status.DISPATCHED]
        for line in self.lines.all():
            if self.status in approved_statuses:
                qty = line.approved_qty  # strict once approved (may be 0)
            else:
                qty = line.qty_in_packets
            total += multiply_qty_rate(qty, line.price)
        return q2(total)
    
    def get_tax_preview(self) -> dict:
        """Preview GST for the order."""
        from apps.sales.tax import compute_tax_preview
        return compute_tax_preview(self.customer, self.get_total_value())
    
    def has_shortage(self) -> bool:
        """Check if any line has insufficient available stock."""
        return any(line.get_available_shortage() > 0 for line in self.lines.all())


class OrderLine(models.Model):
    """Order line item."""
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='lines')
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='order_lines')
    uom = models.CharField(max_length=10, default='PACKET', 
                          choices=[('PACKET', 'Packet'), ('CARTON', 'Carton')])
    qty = models.DecimalField(max_digits=14, decimal_places=3)  # in entered UOM
    price = models.DecimalField(max_digits=14, decimal_places=2)
    approved_qty = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    
    class Meta:
        ordering = ['id']
    
    def __str__(self):
        return f"{self.product.code}: {self.qty} @ {self.price}"
    
    @property
    def qty_in_packets(self) -> Decimal:
        """Convert to packets."""
        if self.uom == 'CARTON':
            return self.qty * Decimal(self.product.packs_per_carton)
        return self.qty
    
    @property
    def approved_qty_in_packets(self):
        approved_statuses = [Order.Status.APPROVED, Order.Status.INVOICED, Order.Status.DISPATCHED]
        if self.order.status in approved_statuses:
            return self.approved_qty  # strict once approved (may be 0)
        return self.qty_in_packets
    
    def get_available_shortage(self) -> Decimal:
        """Get shortage quantity (available - ordered) if negative."""
        from apps.inventory.selectors import get_available_to_promise
        available = get_available_to_promise(self.product)
        ordered = self.qty_in_packets
        shortage = ordered - available
        return shortage if shortage > 0 else Decimal('0')


class Invoice(models.Model):
    """GST Invoice."""
    
    class Status(models.TextChoices):
        POSTED = 'POSTED', 'Posted'
        CANCELLED = 'CANCELLED', 'Cancelled'
    
    number = models.CharField(max_length=50, unique=True)
    financial_year = models.CharField(max_length=9)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name='invoices')
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name='invoices')
    date = models.DateField(db_index=True)
    place_of_supply = models.CharField(max_length=2)  # state code
    taxable = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    cgst = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    sgst = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    igst = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    round_off = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.POSTED)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='invoices_created')
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-date', '-id']
        indexes = [
            models.Index(fields=['financial_year']),
            models.Index(fields=['customer', 'status']),
        ]
    
    def __str__(self):
        return f"{self.number} - {self.customer.name}"
    
    def get_outstanding(self) -> Decimal:
        """Outstanding = total - allocations - credit notes."""
        from apps.core.money import q2
        total = self.total
        allocated = self.allocations.aggregate(total=models.Sum('amount'))['total'] or Decimal('0')
        credit_notes = self.credit_notes.filter(status='POSTED').aggregate(total=models.Sum('total'))['total'] or Decimal('0')
        return q2(total - allocated - credit_notes)
    
    def get_ageing_bucket(self) -> str:
        """Ageing bucket from invoice date."""
        from django.utils import timezone
        days = (timezone.now().date() - self.date).days
        if days <= 30:
            return '0-30'
        elif days <= 60:
            return '31-60'
        elif days <= 90:
            return '61-90'
        return '90+'


class InvoiceLine(models.Model):
    """Invoice line item."""
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name='lines')
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='invoice_lines')
    hsn = models.CharField(max_length=8)
    qty = models.DecimalField(max_digits=14, decimal_places=3)
    rate = models.DecimalField(max_digits=14, decimal_places=2)
    taxable = models.DecimalField(max_digits=14, decimal_places=2)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2)
    cgst = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    sgst = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    igst = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    
    class Meta:
        ordering = ['id']
    
    def __str__(self):
        return f"{self.invoice.number}: {self.product.code} x {self.qty}"
    
    def get_total(self) -> Decimal:
        from apps.core.money import q2
        return q2(self.taxable + self.cgst + self.sgst + self.igst)


class CreditNote(models.Model):
    """Credit note against an invoice."""
    
    class Status(models.TextChoices):
        POSTED = 'POSTED', 'Posted'
        CANCELLED = 'CANCELLED', 'Cancelled'
    
    number = models.CharField(max_length=50, unique=True)
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name='credit_notes')
    date = models.DateField(db_index=True)
    reason = models.TextField()
    taxable = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    cgst = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    sgst = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    igst = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    return_stock = models.BooleanField(default=False)
    qty_returned = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.POSTED)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='credit_notes_created')
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-date', '-id']
    
    def __str__(self):
        return f"{self.number} - {self.invoice.number}"


class Dispatch(models.Model):
    """Dispatch of goods against an invoice."""
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name='dispatches')
    date = models.DateField(db_index=True)
    vehicle_no = models.CharField(max_length=30, blank=True)
    number = models.CharField(max_length=50, unique=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='dispatches')
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-date', '-id']
    
    def __str__(self):
        return f"{self.number} - {self.invoice.number}"
    
    def save(self, *args, **kwargs):
        if not self.number:
            self.number = DocSequence.next_number(DocSequence.Kind.DISPATCH, self.date)
        super().save(*args, **kwargs)


class DispatchLine(models.Model):
    """Dispatch line item."""
    dispatch = models.ForeignKey(Dispatch, on_delete=models.CASCADE, related_name='lines')
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='dispatch_lines')
    qty = models.DecimalField(max_digits=14, decimal_places=3)
    
    class Meta:
        ordering = ['id']
    
    def __str__(self):
        return f"{self.dispatch.number}: {self.product.code} x {self.qty}"


class Payment(models.Model):
    """Payment received from customer."""
    
    class Mode(models.TextChoices):
        CASH = 'CASH', 'Cash'
        UPI = 'UPI', 'UPI'
        BANK_TRANSFER = 'BANK_TRANSFER', 'Bank Transfer'
        CHEQUE = 'CHEQUE', 'Cheque'
        OTHER = 'OTHER', 'Other'
    
    number = models.CharField(max_length=50, unique=True)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name='payments')
    date = models.DateField(db_index=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    mode = models.CharField(max_length=15, choices=Mode.choices, default=Mode.UPI)
    reference = models.CharField(max_length=50, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='payments_created')
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-date', '-id']
    
    def __str__(self):
        return f"{self.number} - {self.customer.name}: {self.amount}"
    
    def save(self, *args, **kwargs):
        if not self.number:
            self.number = DocSequence.next_number(DocSequence.Kind.PAYMENT, self.date)
        super().save(*args, **kwargs)
    
    def get_unallocated(self) -> Decimal:
        """Unallocated amount — allocations to CANCELLED invoices don't count."""
        from apps.core.money import q2
        allocated = self.allocations.filter(
            invoice__status=Invoice.Status.POSTED,
        ).aggregate(total=models.Sum('amount'))['total'] or Decimal('0')
        return q2(self.amount - allocated)


class PaymentAllocation(models.Model):
    """Allocation of payment to invoice."""
    payment = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name='allocations')
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name='allocations')
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    
    class Meta:
        ordering = ['id']
    
    def __str__(self):
        return f"{self.payment.number} -> {self.invoice.number}: {self.amount}"