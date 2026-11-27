"""
Admin registrations: master data management via Django admin
(e.g. adding a 500 g pack: create FG Item + Product here, then Clone BOM).
"""

from django.contrib import admin

from apps.core.models import Setting, DocSequence, AuditLog
from apps.masters.models import Unit, Item, Product, Customer, Supplier, PriceList, CustomerPrice, Bom, BomLine
from apps.inventory.models import StockMovement, Batch
from apps.purchasing.models import Purchase, PurchaseLine
from apps.production.models import ProductionRun, ProductionRunLine, RunOverhead, MonthlyOverhead
from apps.sales.models import (Order, OrderLine, Invoice, InvoiceLine, CreditNote,
                               Dispatch, DispatchLine, Payment, PaymentAllocation)


class BomLineInline(admin.TabularInline):
    model = BomLine
    extra = 1


@admin.register(Unit)
class UnitAdmin(admin.ModelAdmin):
    list_display = ('code', 'name', 'dimension', 'to_base', 'is_base')
    list_filter = ('dimension',)


@admin.register(Item)
class ItemAdmin(admin.ModelAdmin):
    list_display = ('code', 'name', 'type', 'stock_uom', 'reorder_level', 'is_active')
    list_filter = ('type', 'is_active')
    search_fields = ('code', 'name')


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ('item', 'family', 'pack_size_g', 'hsn', 'gst_rate',
                    'packs_per_carton', 'default_price', 'is_active')
    list_filter = ('family', 'is_active')


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ('name', 'type', 'gstin', 'state_code', 'assigned_salesman', 'credit_days')
    search_fields = ('name', 'gstin')


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ('name', 'gstin', 'state_code')


@admin.register(PriceList)
class PriceListAdmin(admin.ModelAdmin):
    list_display = ('name', 'effective_from', 'is_active')


@admin.register(CustomerPrice)
class CustomerPriceAdmin(admin.ModelAdmin):
    list_display = ('customer', 'product', 'price', 'price_list')


@admin.register(Bom)
class BomAdmin(admin.ModelAdmin):
    list_display = ('product', 'version', 'expected_yield', 'is_active')
    list_filter = ('product', 'is_active')
    inlines = [BomLineInline]


@admin.register(Setting)
class SettingAdmin(admin.ModelAdmin):
    pass


@admin.register(DocSequence)
class DocSequenceAdmin(admin.ModelAdmin):
    list_display = ('kind', 'financial_year', 'last_no')


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ('timestamp', 'user', 'action', 'model', 'object_id')
    list_filter = ('action', 'model')
    readonly_fields = ('user', 'timestamp', 'model', 'object_id', 'action',
                       'before_json', 'after_json')


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = ('id', 'item', 'date', 'qty', 'value', 'movement_type',
                    'source_type', 'source_id', 'created_by')
    list_filter = ('movement_type', 'source_type', 'item')
    readonly_fields = [f.name for f in StockMovement._meta.fields]


@admin.register(Batch)
class BatchAdmin(admin.ModelAdmin):
    list_display = ('item', 'batch_no', 'mfg_date', 'expiry_date')


@admin.register(Purchase)
class PurchaseAdmin(admin.ModelAdmin):
    list_display = ('number', 'supplier', 'date', 'bill_no')


@admin.register(ProductionRun)
class ProductionRunAdmin(admin.ModelAdmin):
    list_display = ('code', 'product', 'batches', 'status', 'date',
                    'expected_output', 'good_output', 'rejected_output')
    list_filter = ('status', 'product')
    readonly_fields = ('code',)


@admin.register(MonthlyOverhead)
class MonthlyOverheadAdmin(admin.ModelAdmin):
    list_display = ('month', 'kind', 'amount')


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ('order_no', 'customer', 'salesman', 'status', 'date')
    list_filter = ('status',)


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ('number', 'customer', 'date', 'taxable', 'cgst', 'sgst',
                    'igst', 'total', 'status')
    list_filter = ('status',)


@admin.register(CreditNote)
class CreditNoteAdmin(admin.ModelAdmin):
    list_display = ('number', 'invoice', 'date', 'reason', 'total', 'return_stock')


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ('number', 'customer', 'date', 'amount', 'mode', 'reference')