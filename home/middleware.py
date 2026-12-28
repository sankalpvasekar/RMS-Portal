from types import SimpleNamespace

from django.core.cache import cache
from django.http import HttpResponseNotFound
from django.urls import get_script_prefix, get_urlconf, set_script_prefix, set_urlconf

from config.tenant_context import (
    CollegeTenant,
    college_database_ready,
    college_url_slug,
    register_college_database,
    reset_current_tenant,
    set_current_tenant,
)
from .models import CollegeRegistry
from .signals import TENANT_SLUG_CACHE_KEY


def _get_cached_college_by_slug(requested_slug: str):
    """Resolve an active CollegeRegistry record via cache to eliminate per-request scans."""
    slug_map = cache.get(TENANT_SLUG_CACHE_KEY)
    if slug_map is None:
        slug_map = {}
        for item in CollegeRegistry.objects.filter(is_active=True).only(
            'college_id', 'name', 'db_name', 'database_path'
        ):
            slug_map[college_url_slug(item.name)] = {
                'college_id': item.college_id,
                'name': item.name,
                'db_name': item.db_name,
                'database_path': item.database_path,
            }
        cache.set(TENANT_SLUG_CACHE_KEY, slug_map, 300)
    data = slug_map.get(requested_slug)
    return SimpleNamespace(**data) if data else None


class CollegeTenantMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path_parts = request.path_info.lstrip('/').split('/', 1)
        requested_slug = path_parts[0]
        if not requested_slug:
            return self.get_response(request)

        college = _get_cached_college_by_slug(requested_slug)
        if college is None:
            return self.get_response(request)

        alias = register_college_database(college)
        if not college_database_ready(college):
            return HttpResponseNotFound('College portal setup is incomplete.')

        tenant = CollegeTenant(
            college_id=college.college_id,
            slug=requested_slug,
            database_alias=alias,
        )
        tenant_token = set_current_tenant(tenant)
        old_urlconf = get_urlconf()
        old_script_prefix = get_script_prefix()

        if requested_slug != 'shivaji-polytechnic-college':
            request.path_info = '/' + path_parts[1] if len(path_parts) == 2 else '/'
            request.META['PATH_INFO'] = request.path_info
            request.urlconf = 'config.tenant_urls'
            set_urlconf('config.tenant_urls')
            set_script_prefix(f'/{requested_slug}/')

        try:
            return self.get_response(request)
        finally:
            set_urlconf(old_urlconf)
            set_script_prefix(old_script_prefix)
            reset_current_tenant(tenant_token)
