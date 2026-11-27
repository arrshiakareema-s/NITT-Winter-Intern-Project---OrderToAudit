"""
Production models: ProductionRun, ProductionRunLine, RunOverhead, MonthlyOverhead.
"""

from decimal import Decimal
from django.db import models
from django.db.models import Sum
from django.contrib.auth.models import User
from apps.masters.models import Product, Bom, Item
from apps.core.models import DocSequence


class ProductionRun(models.Model):
    """Production run."""
    
    class Status(models.TextChoices):
        PLANNED = 'PLANNED', 'Planned'
        IN_PROGRESS = 'IN_PROGRESS', 'In Progress'
        COMPLETED = 'COMPLETED', 'Completed'
    
    code = models.CharField(max_length=50, unique=True)
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='runs')
    bom = models.ForeignKey(Bom, on_delete=models.PROTECT, related_name='runs')
    batches = models.DecimalField(max_digits=14, decimal_places=3, default=1)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PLANNED)
    date = models.DateField(db_index=True)
    expected_output = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    good_output = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    rejected_output = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    supervisor = models.ForeignKey(User, on_delete=models.PROTECT, related_name='supervised_runs')
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    notes = models.TextField(blank=True)
    
    class Meta:
        ordering = ['-date', '-id']
        indexes = [
            models.Index(fields=['status']),
            models.Index(fields=['product', 'date']),
        ]
    
    def __str__(self):
        return f"{self.code} - {self.product} ({self.status})"
    
    def save(self, *args, **kwargs):
        if not self.code:
            self.code = DocSequence.next_number(DocSequence.Kind.PRODUCTION_RUN, self.date)
        if not self.expected_output:
            self.expected_output = self.bom.expected_yield * self.batches
        super().save(*args, **kwargs)
    
    def get_material_cost(self) -> Decimal:
        """Run material cost from the ledger issue values (never today's WAC)."""
        from apps.inventory.models import StockMovement as SM
        from apps.core.money import q2
        total = SM.objects.filter(
            source_type='production_run', source_id=str(self.id),
            item__type__in=['RAW', 'PACK'],
        ).aggregate(v=Sum('value'))['v'] or Decimal('0')
        # issues are negative, reversals positive; cost = -(net)
        return q2(-total)
    
    def get_line_cost(self, line) -> Decimal:
        """Ledger cost of a single material line of this run."""
        from apps.inventory.models import StockMovement as SM
        from apps.core.money import q2
        total = SM.objects.filter(
            source_type='production_run', source_id=str(self.id),
            item=line.item,
        ).aggregate(v=Sum('value'))['v'] or Decimal('0')
        return q2(-total)
    
    def get_direct_overhead_cost(self) -> Decimal:
        """Direct overheads entered against the run."""
        from apps.core.money import q2
        total = self.overheads.aggregate(total=models.Sum('amount'))['total'] or Decimal('0')
        return q2(total)
    
    def get_pool_overhead_share(self) -> Decimal:
        """Share of monthly overhead pool allocated pro rata by weight."""
        from apps.core.money import q2
        from django.db.models import Sum
        
        month_start = self.date.replace(day=1)
        pool = MonthlyOverhead.objects.filter(
            month__year=self.date.year,
            month__month=self.date.month,
        )
        total_pool = pool.aggregate(total=Sum('amount'))['total'] or Decimal('0')
        
        if total_pool == 0:
            return Decimal('0')
        
        # Total expected output weight for all runs in the month
        runs = ProductionRun.objects.filter(
            date__year=self.date.year,
            date__month=self.date.month,
        )
        total_weight = Decimal('0')
        for run in runs:
            total_weight += run.expected_output * run.product.pack_size_g / Decimal('1000')
        
        if total_weight == 0:
            return Decimal('0')
        
        # This run's weight
        run_weight = self.expected_output * self.product.pack_size_g / Decimal('1000')
        share = total_pool * run_weight / total_weight
        return q2(share)
    
    def get_overhead_cost(self) -> Decimal:
        """Total overhead = direct + pool share."""
        from apps.core.money import q2
        return q2(self.get_direct_overhead_cost() + self.get_pool_overhead_share())
    
    def get_total_cost(self) -> Decimal:
        """Total run cost = materials + overheads."""
        from apps.core.money import q2
        return q2(self.get_material_cost() + self.get_overhead_cost())
    
    def get_cost_per_packet(self) -> Decimal:
        """Cost per packet = total cost / good packets."""
        from apps.core.money import divide_money_qty
        if self.good_output <= 0:
            return Decimal('0')
        return divide_money_qty(self.get_total_cost(), self.good_output)
    
    def get_margin_per_packet(self) -> Decimal:
        """Margin = selling price - cost per packet."""
        from apps.core.money import q2
        return q2(self.product.default_price - self.get_cost_per_packet())
    
    def get_yield_variance_pct(self) -> Decimal:
        """Yield variance % = (good - expected) / expected x 100."""
        from apps.core.money import q2
        if self.expected_output == 0:
            return Decimal('0')
        return q2((self.good_output - self.expected_output) / self.expected_output * Decimal('100'))
    
    @property
    def is_flagged(self) -> bool:
        """Flagged if yield variance exceeds tolerance."""
        from apps.core.models import Setting
        tolerance = Setting.get_solo().variance_tolerance_pct
        return abs(self.get_yield_variance_pct()) > tolerance
    
    @property
    def has_flagged_lines(self) -> bool:
        return self.lines.filter(flagged=True).exists()


class ProductionRunLine(models.Model):
    """Line item: material consumption in a run."""
    run = models.ForeignKey(ProductionRun, on_delete=models.CASCADE, related_name='lines')
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name='production_lines')
    planned_qty = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    actual_qty = models.DecimalField(max_digits=14, decimal_places=3, default=0)  # total consumed
    wastage_qty = models.DecimalField(max_digits=14, decimal_places=3, default=0)  # part of actual that was scrap/damaged
    posted_qty = models.DecimalField(max_digits=14, decimal_places=3, default=0)  # already posted to ledger
    variance_pct = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    flagged = models.BooleanField(default=False)
    
    class Meta:
        unique_together = ['run', 'item']
        ordering = ['item__type', 'item__code']
    
    def __str__(self):
        return f"{self.run.code} - {self.item.code}: {self.actual_qty}"
    
    def compute_variance(self):
        """Compute and save variance % and flag."""
        from apps.core.money import q2
        if self.planned_qty == 0:
            self.variance_pct = Decimal('0')
            self.flagged = True  # Unplanned item always flagged
        else:
            self.variance_pct = q2((self.actual_qty - self.planned_qty) / self.planned_qty * Decimal('100'))
            from apps.core.models import Setting
            tolerance = Setting.get_solo().variance_tolerance_pct
            self.flagged = abs(self.variance_pct) > tolerance
        self.save(update_fields=['variance_pct', 'flagged'])
        return self.variance_pct


class RunOverhead(models.Model):
    """Direct overhead for a run."""
    
    class Kind(models.TextChoices):
        LABOUR = 'LABOUR', 'Labour'
        POWER = 'POWER', 'Power'
        GAS = 'GAS', 'Gas'
        OTHER = 'OTHER', 'Other'
    
    run = models.ForeignKey(ProductionRun, on_delete=models.CASCADE, related_name='overheads')
    kind = models.CharField(max_length=10, choices=Kind.choices)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    
    class Meta:
        ordering = ['kind']
    
    def __str__(self):
        return f"{self.run.code} - {self.get_kind_display()}: {self.amount}"


class MonthlyOverhead(models.Model):
    """Monthly overhead pool allocated across runs."""
    
    class Kind(models.TextChoices):
        LABOUR = 'LABOUR', 'Labour'
        POWER = 'POWER', 'Power'
        GAS = 'GAS', 'Gas'
        OTHER = 'OTHER', 'Other'
    
    month = models.DateField(db_index=True)  # First day of month
    kind = models.CharField(max_length=10, choices=Kind.choices)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    
    class Meta:
        ordering = ['month', 'kind']
        unique_together = ['month', 'kind']
    
    def __str__(self):
        return f"{self.month:%Y-%m} - {self.get_kind_display()}: {self.amount}"