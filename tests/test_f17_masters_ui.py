"""
F17 tests: in-app masters screens — create customer, product (500 g),
clone BOM; production gets 403.
(Rename to test_f17_masters_ui.py when F17 code lands.)
"""

import pytest

from apps.masters.models import Customer, Product, Bom, Item


class TestMastersScreens:
    def test_admin_creates_customer(self, client, seeded):
        data = seeded
        client.force_login(data['users']['admin'])
        resp = client.post('/masters/customers/create/', {
            'name': 'New Retailer',
            'type': 'RETAILER',
            'gstin': '33EEEEE4444E1Z9',
            'state_code': '33',
            'address': 'Test address',
            'credit_days': '30',
            'assigned_salesman': data['users']['salesman_a'].id,
        })
        assert resp.status_code == 302
        customer = Customer.objects.get(name='New Retailer')
        assert customer.state_code == '33'
        assert customer.assigned_salesman == data['users']['salesman_a']
    
    def test_admin_creates_500g_product(self, client, seeded):
        data = seeded
        client.force_login(data['users']['admin'])
        resp = client.post('/masters/products/create/', {
            'name': 'Murukku 500g',
            'family': 'Murukku',
            'pack_size_g': '500',
            'hsn': '21069099',
            'gst_rate': '5.00',
            'packs_per_carton': '10',
            'default_price': '100.00',
            'shelf_life_days': '45',
        })
        assert resp.status_code == 302
        product = Product.objects.get(item__name='Murukku 500g')
        assert product.pack_size_g == 500
        assert product.item.type == Item.Type.FG
    
    def test_clone_bom_for_500g(self, client, seeded):
        data = seeded
        client.force_login(data['users']['admin'])
        # Create the 500 g product first
        client.post('/masters/products/create/', {
            'name': 'Murukku 500g',
            'family': 'Murukku',
            'pack_size_g': '500',
            'hsn': '21069099',
            'gst_rate': '5.00',
            'packs_per_carton': '10',
            'default_price': '100.00',
            'shelf_life_days': '45',
        })
        target = Product.objects.get(item__name='Murukku 500g')
        
        resp = client.post(f'/masters/boms/{data["bom"].id}/clone/', {
            'product_id': target.id,
            'scale_factor': '2.5',
        })
        assert resp.status_code == 302
        cloned = Bom.objects.filter(product=target, is_active=True).first()
        assert cloned is not None
        flour_line = cloned.lines.get(item__code='RM-FLOUR')
        assert flour_line.qty_per_batch == 100  # 40 * 2.5
    
    def test_production_cannot_access_masters_forms(self, client, seeded):
        data = seeded
        client.force_login(data['users']['production'])
        resp = client.get('/masters/customers/create/')
        assert resp.status_code == 403
        resp = client.get('/masters/products/create/')
        assert resp.status_code == 403
    
    def test_supplier_create(self, client, seeded):
        data = seeded
        client.force_login(data['users']['admin'])
        resp = client.post('/masters/suppliers/create/', {
            'name': 'Supplier S2',
            'gstin': '33FFFFF5555F1Z0',
            'state_code': '33',
        })
        assert resp.status_code == 302