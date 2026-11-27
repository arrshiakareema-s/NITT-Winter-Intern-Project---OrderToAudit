"""
Costing URLs.
"""

from django.urls import path
from . import views

app_name = 'costing'

urlpatterns = [
    path('runs/', views.run_costs, name='run_costs'),
    path('products/', views.product_costs, name='product_costs'),
    path('runs/<int:pk>/overhead/', views.add_run_overhead, name='add_run_overhead'),
]