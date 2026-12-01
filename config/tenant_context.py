from __future__ import annotations
from contextvars import ContextVar, Token
from dataclasses import dataclass
from functools import wraps
from pathlib import Path
from typing import Callable, TypeVar
try:
    from typing import ParamSpec
except ImportError:
    try:
        from typing_extensions import ParamSpec
    except ImportError:
        ParamSpec = lambda *args, **kwargs: None

from django.conf import settings
from django.db import connections, transaction
from django.utils.text import slugify


@dataclass(frozen=True)
class CollegeTenant:
    college_id: str
    slug: str
    database_alias: str


_current_tenant: ContextVar[CollegeTenant | None] = ContextVar(
    'current_college_tenant', default=None
)
P = ParamSpec('P')
R = TypeVar('R')


def get_current_tenant() -> CollegeTenant | None:
    return _current_tenant.get()


def set_current_tenant(tenant: CollegeTenant) -> Token:
    return _current_tenant.set(tenant)


def reset_current_tenant(token: Token) -> None:
    _current_tenant.reset(token)


def get_current_college_id() -> str:
    tenant = get_current_tenant()
    return tenant.college_id if tenant else '001'


def get_current_database_alias() -> str:
    tenant = get_current_tenant()
    return tenant.database_alias if tenant else 'college_001'


def college_url_slug(name: str) -> str:
    return slugify(name)


def college_folder_name(name: str) -> str:
    return college_url_slug(name).replace('-', '_')


def college_database_alias(college_id: str) -> str:
    return f'college_{college_id.lower()}'


def college_database_path(college) -> Path:
    stored_path = getattr(college, 'database_path', '')
    if stored_path:
        path = Path(stored_path)
        return path if path.is_absolute() else settings.BASE_DIR / path

    alias = college_database_alias(college.college_id)
    configured = settings.DATABASES.get(alias)
    if configured and configured['ENGINE'].endswith('sqlite3'):
        return Path(configured['NAME'])

    filename = Path(college.db_name or f'{alias}.sqlite3').name
    return settings.BASE_DIR / 'colleges' / college_folder_name(college.name) / filename


def register_college_database(college) -> str:
    alias = college_database_alias(college.college_id)
    if alias in settings.DATABASES:
        database = settings.DATABASES[alias]
        if (
            database['ENGINE'].endswith('sqlite3')
            and getattr(college, 'database_path', '')
        ):
            database['NAME'] = str(college_database_path(college))
        connections.databases[alias] = database
        return alias

    base = settings.DATABASES.get('college_001')
    if base is None:
        raise RuntimeError('The base college database configuration is missing.')

    database = base.copy()
    if database['ENGINE'].endswith('sqlite3'):
        database['NAME'] = str(college_database_path(college))
        database.setdefault('OPTIONS', {})
        database['OPTIONS'].setdefault('timeout', 30.0)
    else:
        database['NAME'] = college.db_name or alias
    settings.DATABASES[alias] = database
    connections.databases[alias] = database
    return alias


def college_database_ready(college) -> bool:
    alias = college_database_alias(college.college_id)
    database = settings.DATABASES.get(alias)
    if database and database['ENGINE'].endswith('sqlite3'):
        if getattr(college, 'database_path', ''):
            return college_database_path(college).is_file()
        database_name = connections[alias].settings_dict['NAME']
        if database_name == ':memory:' or (
            database_name.startswith('file:') and 'mode=memory' in database_name
        ):
            return 'college_001_college' in connections[alias].introspection.table_names()
        return Path(database_name).is_file()
    base = settings.DATABASES.get('college_001')
    if base and base['ENGINE'].endswith('sqlite3'):
        return college_database_path(college).is_file()
    return database is not None


def tenant_atomic(function: Callable[P, R]) -> Callable[P, R]:
    @wraps(function)
    def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
        with transaction.atomic(using=get_current_database_alias()):
            return function(*args, **kwargs)

    return wrapped
