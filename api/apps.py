# Django
from django.apps import AppConfig


class ApiConfig(AppConfig):
    default_auto_field = 'django.db.models.AutoField'
    name = 'api'
    verbose_name = 'API und Abrechnung'

    def ready(self):
        # dbfv
        from api import notifications  # noqa: F401  (connects the signal handlers)
