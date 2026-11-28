"""
Production URLs.
"""

from django.urls import path
from . import views

app_name = 'production'

urlpatterns = [
    path('runs/', views.run_list, name='run_list'),
    path('runs/new/', views.new_run, name='new_run'),
    path('runs/create/', views.create_run_view, name='create_run'),
    path('runs/<int:pk>/', views.run_detail, name='run_detail'),
    path('runs/<int:pk>/start/', views.start_run_view, name='start_run'),
    path('runs/<int:pk>/issue/', views.issue_form, name='issue_form'),
    path('runs/<int:pk>/issue/post/', views.issue_materials_view, name='issue_materials'),
    path('runs/<int:pk>/complete/', views.complete_form, name='complete_form'),
    path('runs/<int:pk>/complete/post/', views.complete_run_view, name='complete_run'),
    path('runs/<int:pk>/edit/', views.edit_run_view, name='edit_run'),
    path('runs/<int:pk>/edit/post/', views.edit_run_post_view, name='edit_run_post'),
    path('purchases/', views.purchase_list, name='purchase_list'),
    path('purchases/new/', views.purchase_entry, name='purchase_entry'),
    path('purchases/create/', views.create_purchase_view, name='create_purchase'),
    path('plan/', views.production_plan, name='plan'),
    path('stock/', views.stock_view, name='stock'),
    path('stock/adjust/', views.stock_adjustment_view, name='stock_adjustment'),
    path('overheads/', views.overhead_entry, name='overhead_entry'),
    path('overheads/create/', views.create_monthly_overhead_view, name='create_monthly_overhead'),
]