"""
Masters models: Unit, Item, Product, Customer, Supplier, PriceList, Bom, BomLine.
"""

from decimal import Decimal
from django.db import models
from django.contrib.auth.models import User
from apps.core.models import AuditLog
from apps.core.money import q2, q4


class Unit(models.Model):
    """Unit of measure with conversion to base unit."""
    
    class Dimension(models.TextChoices):
        MASS = 'mass', 'Mass'
        VOLUME = 'volume', 'Volume'
        COUNT = 'count', 'Count'
    
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=50)
    dimension = models.CharField(max_length=10, choices=Dimension.choices)
    # Conversion factor: 1 unit = to_base * base_unit
    # e.g., kg: to_base=1000 (1 kg = 1000 g), L: to_base=1000 (1 L = 1000 ml)
    to_base = models.DecimalField(max_digits=14, decimal_places=6, default=1)
    is_base = models.BooleanField(default=False)
    
    class Meta:
        ordering = ['dimension', 'code']
        verbose_name = 'Unit'
        verbose_name_plural = 'Units'
    
    def __str__(self):
        return f"{self.code} ({self.dimension})"


class Item(models.Model):
    """Items: Raw materials, Packaging, Finished Goods."""
    
    class Type(models.TextChoices):
        RAW = 'RAW', 'Raw Material'
        PACK = 'PACK', 'Packaging'
        FG = 'FG', 'Finished Good'
    
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=100)
    type = models.CharField(max_length=4, choices=Type.choices)
    stock_uom = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name='items')
    reorder_level = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    track_batch = models.BooleanField(default=False)  # For expiry/FEFO
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['type', 'code']
        indexes = [
            models.Index(fields=['type', 'is_active']),
        ]
    
    def __str__(self):
        return f"{self.code} - {self.name}"
    
    def get_current_wac(self) -> Decimal:
        """Get current weighted average cost from stock movements."""
        from apps.inventory.selectors import get_item_wac
        return get_item_wac(self)
    
    def get_stock_balance(self) -> Decimal:
        """Get current stock balance from movements."""
        from apps.inventory.selectors import get_stock_balance
        return get_stock_balance(self)


class Product(models.Model):
    """Finished Good Product - one-to-one with FG Item."""
    
    item = models.OneToOneField(Item, on_delete=models.PROTECT, related_name='product', 
                                 limit_choices_to={'type': Item.Type.FG})
    family = models.CharField(max_length=50, default='Murukku')
    pack_size_g = models.DecimalField(max_digits=10, decimal_places=2, default=200)  # grams per packet
    hsn = models.CharField(max_length=8, default='21069099')
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('5.00'))
    packs_per_carton = models.PositiveIntegerField(default=20)
    default_price = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    shelf_life_days = models.PositiveIntegerField(default=30)
    is_active = models.BooleanField(default=True)
    
    class Meta:
        ordering = ['family', 'pack_size_g']
    
    def __str__(self):
        return f"{self.item.name} ({self.pack_size_g}g)"
    
    @property
    def name(self):
        return self.item.name
    
    @property
    def code(self):
        return self.item.code


class PriceList(models.Model):
    """Price list for products."""
    name = models.CharField(max_length=50, unique=True)
    is_active = models.BooleanField(default=True)
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    
    class Meta:
        ordering = ['-effective_from']
    
    def __str__(self):
        return self.name


class CustomerPrice(models.Model):
    """Customer-specific price overriding price list."""
    price_list = models.ForeignKey(PriceList, on_delete=models.CASCADE, related_name='customer_prices')
    customer = models.ForeignKey('Customer', on_delete=models.CASCADE, related_name='custom_prices')
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='customer_prices')
    price = models.DecimalField(max_digits=14, decimal_places=2)
    
    class Meta:
        unique_together = ['price_list', 'customer', 'product']
        ordering = ['customer', 'product']
    
    def __str__(self):
        return f"{self.customer} - {self.product} @ {self.price}"


class Customer(models.Model):
    """Customer master."""
    
    class Type(models.TextChoices):
        RETAILER = 'RETAILER', 'Retailer'
        DISTRIBUTOR = 'DISTRIBUTOR', 'Distributor'
    
    name = models.CharField(max_length=100)
    type = models.CharField(max_length=12, choices=Type.choices, default=Type.RETAILER)
    gstin = models.CharField(max_length=15, blank=True)
    state_code = models.CharField(max_length=2, blank=True)  # GST state code
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    assigned_salesman = models.ForeignKey(User, on_delete=models.SET_NULL, 
                                           null=True, blank=True, related_name='customers')
    credit_days = models.PositiveIntegerField(default=30)
    # Shop location, learnt from the first accurate GPS check-in (visit log)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['name']
    
    def __str__(self):
        return f"{self.name} ({self.get_type_display()})"


class Supplier(models.Model):
    """Supplier master."""
    name = models.CharField(max_length=100)
    gstin = models.CharField(max_length=15, blank=True)
    state_code = models.CharField(max_length=2, blank=True)
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['name']
    
    def __str__(self):
        return self.name


class Bom(models.Model):
    """Bill of Materials for a Product."""
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='boms')
    version = models.PositiveIntegerField(default=1)
    expected_yield = models.DecimalField(max_digits=14, decimal_places=3, default=200)  # packets per batch
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        unique_together = ['product', 'version']
        ordering = ['product', '-version']
    
    def __str__(self):
        return f"BOM v{self.version} for {self.product} (yield: {self.expected_yield})"
    
    def get_planned_qty(self, item, batches: Decimal) -> Decimal:
        """Get planned quantity for an item for given batches."""
        line = self.lines.filter(item=item).first()
        if not line:
            return Decimal('0')
        return line.qty_per_batch * batches


class BomLine(models.Model):
    """Line item in a BOM."""
    bom = models.ForeignKey(Bom, on_delete=models.CASCADE, related_name='lines')
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name='bom_lines')
    qty_per_batch = models.DecimalField(max_digits=14, decimal_places=3)
    uom = models.ForeignKey(Unit, on_delete=models.PROTECT)
    notes = models.CharField(max_length=200, blank=True)
    
    class Meta:
        unique_together = ['bom', 'item']
        ordering = ['bom', 'item__type', 'item__code']
    
    def __str__(self):
        return f"{self.item.code}: {self.qty_per_batch} {self.uom.code} per batch"
    
    def get_planned_qty(self, batches: Decimal) -> Decimal:
        """Get planned quantity in item's stock UOM for given batches."""
        from apps.core.units import convert_qty
        raw_qty = self.qty_per_batch * batches
        return convert_qty(raw_qty, self.uom, self.item.stock_uom)