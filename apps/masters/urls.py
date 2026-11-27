"""
Masters URLs.
"""

from django.urls import path
from . import views

app_name = 'masters'

urlpatterns = [
    path('items/', views.item_list, name='item_list'),
    path('products/', views.product_list, name='product_list'),
    path('customers/', views.customer_list, name='customer_list'),
    path('suppliers/', views.supplier_list, name='supplier_list'),
    path('boms/', views.bom_list, name='bom_list'),
    path('boms/<int:pk>/', views.bom_detail, name='bom_detail'),
    path('boms/<int:pk>/clone/', views.clone_bom, name='clone_bom'),
    path('units/', views.unit_list, name='unit_list'),
]