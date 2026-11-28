from django.urls import path

from . import views

app_name = 'integrations'

urlpatterns = [
    path('tally.xml', views.tally_export, name='tally_export'),
    path('invoices/<int:pk>/einvoice/', views.register_einvoice, name='register_einvoice'),
    path('invoices/<int:pk>/einvoice.json', views.einvoice_json, name='einvoice_json'),
    path('invoices/<int:pk>/ewaybill.json', views.eway_bill_json, name='eway_bill_json'),
]
