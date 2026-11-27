"""
Masters views: Unit, Item, Product, Customer, Supplier, PriceList, Bom.
"""

from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.permissions import Role, role_required
from apps.masters.models import Unit, Item, Product, Customer, Supplier, PriceList, Bom, BomLine


@role_required(Role.ADMIN, Role.OWNER, Role.ACCOUNTANT)
def item_list(request):
    items = Item.objects.select_related('stock_uom').all()
    return render(request, 'masters/item_list.html', {'items': items})


@role_required(Role.ADMIN, Role.OWNER)
def product_list(request):
    products = Product.objects.select_related('item').all()
    return render(request, 'masters/product_list.html', {'products': products})


@role_required(Role.ADMIN, Role.OWNER)
def customer_list(request):
    customers = Customer.objects.select_related('assigned_salesman').all()
    return render(request, 'masters/customer_list.html', {'customers': customers})


@role_required(Role.ADMIN, Role.OWNER, Role.PRODUCTION)
def supplier_list(request):
    suppliers = Supplier.objects.all()
    return render(request, 'masters/supplier_list.html', {'suppliers': suppliers})


@role_required(Role.ADMIN, Role.OWNER)
def bom_list(request):
    boms = Bom.objects.select_related('product__item').prefetch_related('lines__item')
    return render(request, 'masters/bom_list.html', {'boms': boms})


@role_required(Role.ADMIN, Role.OWNER)
def bom_detail(request, pk):
    bom = get_object_or_404(Bom, pk=pk)
    products = Product.objects.filter(is_active=True).select_related('item')
    return render(request, 'masters/bom_detail.html', {'bom': bom, 'products': products})


@role_required(Role.ADMIN, Role.OWNER)
@require_POST
def clone_bom(request, pk):
    """
    Clone BOM for a different pack size sharing the same recipe.
    Scale per-batch material lines by scale factor; pouch/carton lines
    adjusted to new pack size (kept as entered by user on the form).
    """
    bom = get_object_or_404(Bom, pk=pk)
    new_product_id = request.POST.get('product_id')
    scale_factor = Decimal(request.POST.get('scale_factor', '1'))
    
    try:
        from django.db import transaction
        from django.db.models import Max
        with transaction.atomic():
            new_product = Product.objects.get(id=new_product_id)
            
            # Deactivate old BOMs for this product
            Bom.objects.filter(product=new_product, is_active=True).update(is_active=False)
            
            new_bom = Bom.objects.create(
                product=new_product,
                version=(new_product.boms.aggregate(max_ver=Max('version'))['max_ver'] or 0) + 1,
                expected_yield=bom.expected_yield,
                is_active=True,
            )
            
            for line in bom.lines.all():
                # Scale material lines (RAW); keep count items proportional to yield
                qty = line.qty_per_batch * scale_factor if line.item.type == Item.Type.RAW else line.qty_per_batch
                BomLine.objects.create(
                    bom=new_bom,
                    item=line.item,
                    qty_per_batch=qty,
                    uom=line.uom,
                    notes=line.notes,
                )
        
        messages.success(request, f'BOM cloned to {new_product.item.name} (v{new_bom.version}).')
        return redirect('masters:bom_detail', pk=new_bom.id)
    except Product.DoesNotExist:
        messages.error(request, 'Invalid target product.')
        return redirect('masters:bom_detail', pk=pk)


@role_required(Role.ADMIN, Role.OWNER)
def unit_list(request):
    units = Unit.objects.all()
    return render(request, 'masters/unit_list.html', {'units': units})