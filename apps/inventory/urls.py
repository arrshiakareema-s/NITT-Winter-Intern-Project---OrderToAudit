"""
Inventory URLs.
"""

from django.urls import path
from . import views

app_name = 'inventory'

urlpatterns = [
    path('summary/', views.stock_summary, name='stock_summary'),
    path('ledger/', views.stock_ledger, name='stock_ledger'),
    path('ledger/<int:item_id>/', views.stock_ledger, name='stock_ledger_item'),
    path('adjust/', views.adjust_stock, name='adjust_stock'),
]