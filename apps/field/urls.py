from django.urls import path

from . import views

app_name = 'field'

urlpatterns = [
    path('visits/', views.visit_log, name='visit_log'),
    path('visits/check-in/', views.check_in_view, name='check_in'),
]
