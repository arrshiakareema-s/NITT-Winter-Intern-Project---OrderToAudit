"""
Reports URLs.
"""

from django.urls import path
from . import views

app_name = 'reports'

urlpatterns = [
    path('', views.hub, name='hub'),
    path('audit-pack/', views.audit_pack, name='audit_pack'),
    path('sales-register/', views.sales_register, name='sales_register'),
    path('customer-wise/', views.customer_wise, name='customer_wise'),
    path('product-wise/', views.product_wise, name='product_wise'),
    path('gst-summary/', views.gst_summary, name='gst_summary'),
    path('purchase-register/', views.purchase_register, name='purchase_register'),
    path('stock-summary/', views.stock_summary, name='stock_summary'),
    path('stock-ledger/', views.stock_ledger, name='stock_ledger'),
    path('batch-stock/', views.batch_stock, name='batch_stock'),
    path('reorder/', views.reorder, name='reorder'),
    path('production/', views.production_report, name='production_report'),
    path('costs/', views.cost_report, name='cost_report'),
    path('collections/', views.collections, name='collections'),
    path('outstanding/', views.outstanding, name='outstanding'),
]
