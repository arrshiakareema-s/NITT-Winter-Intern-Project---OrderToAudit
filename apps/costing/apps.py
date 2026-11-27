"""
Costing app configuration.
"""

from django.apps import AppConfig


class CostingConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.costing'
    verbose_name = 'Costing'