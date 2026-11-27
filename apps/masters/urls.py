"""
Masters URLs.
"""

from django.urls import path
from . import views

app_name = 'masters'

urlpatterns = [
    path('items/', views.item_list, name='item_list'),
    path('products/', views.product_list, name='product_list'),
    path('products/create/', views.product_create, name='product_create'),
    path('customers/', views.customer_list, name='customer_list'),
    path('customers/create/', views.customer_create, name='customer_create'),
    path('customers/<int:pk>/edit/', views.customer_edit, name='customer_edit'),
    path('suppliers/', views.supplier_list, name='supplier_list'),
    path('suppliers/create/', views.supplier_create, name='supplier_create'),
    path('boms/', views.bom_list, name='bom_list'),
    path('boms/<int:pk>/', views.bom_detail, name='bom_detail'),
    path('boms/<int:pk>/edit/', views.bom_edit, name='bom_edit'),
    path('boms/<int:pk>/clone/', views.clone_bom, name='clone_bom'),
    path('prices/', views.customer_prices, name='customer_prices'),
    path('units/', views.unit_list, name='unit_list'),
]