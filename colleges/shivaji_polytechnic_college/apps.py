from django.apps import AppConfig


class ShivajiPolytechnicCollegeConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'colleges.shivaji_polytechnic_college'
    label = 'college_001'

    def ready(self):
        from .signals import register_tenant_signals

        register_tenant_signals()
