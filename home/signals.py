"""Database concurrency and tenant routing cache signals."""
from django.core.cache import cache
from django.db.backends.signals import connection_created
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

TENANT_SLUG_CACHE_KEY = 'home:active_college_slug_map'


def configure_sqlite_connection(sender, connection, **kwargs):
    """Enable WAL mode and busy timeout for concurrent multi-user SQLite access."""
    if getattr(connection, 'vendor', None) != 'sqlite':
        return
    db_name = str(connection.settings_dict.get('NAME', ''))
    if not db_name or db_name == ':memory:' or db_name.startswith('file::memory:'):
        return
    try:
        with connection.cursor() as cursor:
            cursor.execute('PRAGMA journal_mode=WAL;')
            cursor.execute('PRAGMA synchronous=NORMAL;')
            cursor.execute('PRAGMA busy_timeout=15000;')
            cursor.execute('PRAGMA temp_store=MEMORY;')
    except Exception:
        # Ignore transient lock during startup/migration probe.
        pass


def invalidate_tenant_slug_cache(sender, **kwargs):
    """Clear cached slug-to-college map whenever CollegeRegistry changes."""
    cache.delete(TENANT_SLUG_CACHE_KEY)


def register_signals():
    from .models import CollegeRegistry

    connection_created.connect(
        configure_sqlite_connection,
        dispatch_uid='rise_lms_sqlite_wal',
    )
    post_save.connect(
        invalidate_tenant_slug_cache,
        sender=CollegeRegistry,
        dispatch_uid='rise_lms_college_cache_save',
    )
    post_delete.connect(
        invalidate_tenant_slug_cache,
        sender=CollegeRegistry,
        dispatch_uid='rise_lms_college_cache_delete',
    )
