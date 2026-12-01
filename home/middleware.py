from django.http import HttpResponseNotFound
from django.urls import get_script_prefix, get_urlconf, set_script_prefix, set_urlconf
from django.utils.text import slugify

from config.tenant_context import (
    CollegeTenant,
    college_database_ready,
    college_url_slug,
    register_college_database,
    reset_current_tenant,
    set_current_tenant,
)
from .models import CollegeRegistry


class CollegeTenantMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path_parts = request.path_info.lstrip('/').split('/', 1)
        requested_slug = path_parts[0]
        if not requested_slug:
            return self.get_response(request)

        college = next(
            (
                item for item in CollegeRegistry.objects.filter(is_active=True).only(
                    'college_id', 'name', 'db_name'
                )
                if college_url_slug(item.name) == requested_slug
            ),
            None,
        )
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
