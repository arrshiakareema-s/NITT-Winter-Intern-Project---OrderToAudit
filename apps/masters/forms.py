"""
Masters forms: create/edit Customer, Supplier, Product (with FG item),
BOM lines, and customer prices.
"""

from decimal import Decimal

from django import forms

from apps.masters.models import Unit, Item, Product, Customer, Supplier, BomLine, PriceList, CustomerPrice


class CustomerForm(forms.ModelForm):
    class Meta:
        model = Customer
        fields = ['name', 'type', 'gstin', 'state_code', 'address', 'phone',
                  'email', 'assigned_salesman', 'credit_days', 'is_active']
        widgets = {
            'address': forms.Textarea(attrs={'rows': 2}),
        }


class SupplierForm(forms.ModelForm):
    class Meta:
        model = Supplier
        fields = ['name', 'gstin', 'state_code', 'address', 'phone', 'email', 'is_active']
        widgets = {
            'address': forms.Textarea(attrs={'rows': 2}),
        }


class ProductCreateForm(forms.ModelForm):
    """Creates the FG Item together with the Product."""
    name = forms.CharField(max_length=100, label='Product name')

    class Meta:
        model = Product
        fields = ['family', 'pack_size_g', 'hsn', 'gst_rate', 'packs_per_carton',
                  'default_price', 'shelf_life_days', 'is_active']
    
    def save(self, commit=True):
        from django.utils import timezone
        name = self.cleaned_data['name']
        code = 'FG-' + name.upper().replace(' ', '')[:20]
        if Item.objects.filter(code=code).exists():
            code = f'{code}-{timezone.now().strftime("%H%M%S")}'
        packet_uom = Unit.objects.get(code='packet')
        item = Item.objects.create(
            code=code, name=name, type=Item.Type.FG,
            stock_uom=packet_uom,
        )
        self.instance.item = item
        return super().save(commit=commit)


class CustomerPriceForm(forms.ModelForm):
    class Meta:
        model = CustomerPrice
        fields = ['price_list', 'customer', 'product', 'price']