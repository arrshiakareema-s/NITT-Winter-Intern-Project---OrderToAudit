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
from apps.masters.models import (Unit, Item, Product, Customer, Supplier,
                                 PriceList, CustomerPrice, Bom, BomLine)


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


@role_required(Role.ADMIN, Role.OWNER)
def customer_create(request):
    from apps.masters.forms import CustomerForm
    from apps.core.models import log_audit
    form = CustomerForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        customer = form.save()
        log_audit(request.user, 'Customer', customer.id, 'CREATE', after={
            'name': customer.name, 'type': customer.type,
        })
        messages.success(request, f'Customer {customer.name} created.')
        return redirect('masters:customer_list')
    return render(request, 'masters/object_form.html', {
        'title': 'New Customer', 'form': form,
    })


@role_required(Role.ADMIN, Role.OWNER)
def customer_edit(request, pk):
    from apps.masters.forms import CustomerForm
    from apps.core.models import log_audit
    customer = get_object_or_404(Customer, pk=pk)
    before = {'name': customer.name, 'type': customer.type}
    form = CustomerForm(request.POST or None, instance=customer)
    if request.method == 'POST' and form.is_valid():
        customer = form.save()
        log_audit(request.user, 'Customer', customer.id, 'UPDATE',
                  before=before, after={'name': customer.name, 'type': customer.type})
        messages.success(request, f'Customer {customer.name} updated.')
        return redirect('masters:customer_list')
    return render(request, 'masters/object_form.html', {
        'title': f'Edit {customer.name}', 'form': form,
    })


@role_required(Role.ADMIN, Role.OWNER)
def product_create(request):
    from apps.masters.forms import ProductCreateForm
    from apps.core.models import log_audit
    form = ProductCreateForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        product = form.save()
        log_audit(request.user, 'Product', product.id, 'CREATE', after={
            'name': product.item.name, 'pack_size_g': str(product.pack_size_g),
        })
        messages.success(request, f'Product {product.item.name} created (item {product.item.code}).')
        return redirect('masters:product_list')
    return render(request, 'masters/object_form.html', {
        'title': 'New Product (creates FG item)', 'form': form,
    })


@role_required(Role.ADMIN, Role.OWNER)
def supplier_create(request):
    from apps.masters.forms import SupplierForm
    from apps.core.models import log_audit
    form = SupplierForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        supplier = form.save()
        log_audit(request.user, 'Supplier', supplier.id, 'CREATE', after={'name': supplier.name})
        messages.success(request, f'Supplier {supplier.name} created.')
        return redirect('masters:supplier_list')
    return render(request, 'masters/object_form.html', {
        'title': 'New Supplier', 'form': form,
    })


@role_required(Role.ADMIN, Role.OWNER)
def bom_edit(request, pk):
    """Edit BOM header + lines inline."""
    from django.forms import modelformset_factory
    from apps.core.models import log_audit
    bom = get_object_or_404(Bom, pk=pk)
    BomLineFormSet = modelformset_factory(
        BomLine, fields=['item', 'qty_per_batch', 'uom', 'notes'], extra=1, can_delete=True,
    )
    formset = BomLineFormSet(request.POST or None, queryset=bom.lines.all())
    if request.method == 'POST' and formset.is_valid():
        instances = formset.save(commit=False)
        for line in instances:
            line.bom = bom
            line.save()
        for removed in formset.deleted_objects:
            removed.delete()
        log_audit(request.user, 'Bom', bom.id, 'UPDATE', after={
            'lines': [str(line.item.code) for line in bom.lines.all()],
        })
        messages.success(request, f'BOM v{bom.version} lines updated.')
        return redirect('masters:bom_detail', pk=bom.id)
    return render(request, 'masters/bom_edit.html', {'bom': bom, 'formset': formset})


@role_required(Role.ADMIN, Role.OWNER)
def customer_prices(request):
    from apps.masters.forms import CustomerPriceForm
    prices = CustomerPrice.objects.select_related('customer', 'product', 'price_list').order_by('customer', 'product')
    form = CustomerPriceForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        from apps.core.models import log_audit
        cp = form.save()
        log_audit(request.user, 'CustomerPrice', cp.id, 'CREATE', after={
            'customer': cp.customer.name, 'product': cp.product.item.name, 'price': str(cp.price),
        })
        messages.success(request, f'Price {cp.price} saved for {cp.customer.name} / {cp.product.item.name}.')
        return redirect('masters:customer_prices')
    return render(request, 'masters/customer_prices.html', {'prices': prices, 'form': form})