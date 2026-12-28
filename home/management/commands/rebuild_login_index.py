"""Rebuild the O(1) central TenantLoginIndex across all registered college DBs."""
from django.core.management.base import BaseCommand

from home.services.login_index import rebuild_all_login_indexes


class Command(BaseCommand):
    help = 'Rebuild the central TenantLoginIndex table across all college databases.'

    def handle(self, *args, **options):
        summary = rebuild_all_login_indexes()
        for cid, count in summary.items():
            self.stdout.write(self.style.SUCCESS(f'College {cid}: indexed {count} account(s).'))
