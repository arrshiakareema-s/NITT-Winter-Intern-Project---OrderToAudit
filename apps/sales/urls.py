"""
Sales URLs.
"""

from django.urls import path
from . import views

app_name = 'sales'

urlpatterns = [
    # Salesman mobile
    path('orders/', views.my_orders, name='my_orders'),
    path('orders/new/', views.new_order, name='new_order'),
    path('orders/submit/', views.submit_order, name='submit_order'),
    path('customer-sales/', views.customer_sales, name='customer_sales'),
    # Admin
    path('inbox/', views.order_inbox, name='order_inbox'),
    path('orders/<int:pk>/', views.order_detail, name='order_detail'),
    path('orders/<int:pk>/action/', views.approve_order_view, name='order_action'),
    path('orders/<int:pk>/edit-lines/', views.edit_order_lines_view, name='edit_order_lines'),
    path('invoices/', views.invoice_list, name='invoice_list'),
    path('orders/<int:pk>/invoice/', views.create_invoice_view, name='create_invoice'),
    path('invoices/<int:pk>/', views.invoice_detail, name='invoice_detail'),
    path('invoices/<int:pk>/pdf/', views.invoice_pdf, name='invoice_pdf'),
    path('i/<str:token>/', views.invoice_public_pdf, name='invoice_public_pdf'),
    path('invoices/<int:pk>/dispatch/', views.dispatch_form, name='dispatch_form'),
    path('invoices/<int:pk>/dispatch/create/', views.create_dispatch_view, name='create_dispatch'),
    path('invoices/<int:pk>/cancel/', views.cancel_invoice_view, name='cancel_invoice'),
    path('payments/', views.payment_entry, name='payment_entry'),
    path('payments/create/', views.create_payment_view, name='create_payment'),
    path('ledger/', views.customer_ledger, name='customer_ledger'),
    path('ledger/<int:pk>/apply-credit/', views.apply_credit_view, name='apply_credit'),
    path('credit-notes/', views.credit_note_list, name='credit_note_list'),
    path('audit-log/', views.audit_log_list, name='audit_log'),
    # Offline sync
    path('api/sync-order/', views.sync_order, name='sync_order'),
]