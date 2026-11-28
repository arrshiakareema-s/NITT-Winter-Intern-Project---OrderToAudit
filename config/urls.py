"""
URL configuration for orderaudit project.
"""

from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.views.generic import RedirectView
from django.contrib.auth import views as auth_views

urlpatterns = [
    path('admin/', admin.site.urls),
    path('i18n/', include('django.conf.urls.i18n')),
    path('accounts/login/', auth_views.LoginView.as_view(template_name='registration/login.html'), name='login'),
    path('accounts/logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('', RedirectView.as_view(pattern_name='dashboard:home', permanent=False)),
    path('masters/', include('apps.masters.urls', namespace='masters')),
    path('inventory/', include('apps.inventory.urls', namespace='inventory')),
    path('production/', include('apps.production.urls', namespace='production')),
    path('sales/', include('apps.sales.urls', namespace='sales')),
    path('costing/', include('apps.costing.urls', namespace='costing')),
    path('reports/', include('apps.reports.urls', namespace='reports')),
    path('dashboard/', include('apps.dashboard.urls', namespace='dashboard')),
    path('pwa/', include('apps.pwa.urls', namespace='pwa')),
    path('field/', include('apps.field.urls', namespace='field')),
    path('integrations/', include('apps.integrations.urls', namespace='integrations')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)