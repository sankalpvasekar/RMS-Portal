"""Central O(1) multi-tenant login routing index helpers."""
import re
from django.db import OperationalError, ProgrammingError, connections

from config.tenant_context import get_current_database_alias, register_college_database
from home.models import CollegeRegistry, TenantLoginIndex


def extract_identifier_keys(identifier: str) -> list[str]:
    """Return normalized lookup keys for an entered login identifier."""
    clean = (identifier or '').strip()
    if not clean:
        return []
    keys = [clean.lower()]
    digits = re.sub(r'\D', '', clean)
    if digits:
        if digits not in keys:
            keys.append(digits)
        if len(digits) >= 10:
            phone_key = f'phone:{digits[-10:]}'
            if phone_key not in keys:
                keys.append(phone_key)
    return keys


def _account_keys(account, profile_phone: str = '') -> set[str]:
    """Index only email for staff (Admin/HOD/Faculty) and phone number for students."""
    keys = set()
    if account.role == 'student':
        for phone_val in (account.phone_number, profile_phone):
            clean = (phone_val or '').strip()
            if clean:
                digits = re.sub(r'\D', '', clean)
                if len(digits) >= 10:
                    keys.add(digits)
                    keys.add(f'phone:{digits[-10:]}')
    else:
        email = (account.email or '').strip().lower()
        if email:
            keys.add(email)
    return keys


def _index_ready() -> bool:
    try:
        return TenantLoginIndex._meta.db_table in connections['default'].introspection.table_names()
    except (OperationalError, ProgrammingError):
        return False


def sync_account_login_index(account, db_alias=None, phone_override=None):
    """Synchronize central TenantLoginIndex pointers for a single CollegeAccount."""
    if account is None or account.pk is None or not _index_ready():
        return
    using = db_alias or account._state.db or get_current_database_alias()
    from colleges.shivaji_polytechnic_college.models import College, StudentProfile

    college_row = (
        College.objects.using(using)
        .filter(pk=account.college_id)
        .values_list('college_id', 'is_active')
        .first()
    )
    if not college_row:
        return
    college_id, college_active = college_row
    profile_phone = (
        phone_override
        if phone_override is not None
        else (
            StudentProfile.objects.using(using)
            .filter(account_id=account.pk)
            .values_list('phone', flat=True)
            .first()
            or ''
        )
    )
    keys = _account_keys(account, profile_phone=profile_phone)
    is_active = bool(account.is_active and college_active)

    existing_qs = TenantLoginIndex.objects.using('default').filter(
        college_id=college_id,
        account_id=account.pk,
    )
    if not keys:
        existing_qs.delete()
        return

    existing_qs.exclude(identifier_key__in=keys).delete()
    existing_keys = set(existing_qs.values_list('identifier_key', flat=True))
    existing_qs.exclude(is_active=is_active, role=account.role).update(
        is_active=is_active,
        role=account.role,
    )
    missing = keys - existing_keys
    if missing:
        TenantLoginIndex.objects.using('default').bulk_create(
            [
                TenantLoginIndex(
                    identifier_key=k,
                    college_id=college_id,
                    account_id=account.pk,
                    role=account.role,
                    is_active=is_active,
                )
                for k in missing
            ],
            ignore_conflicts=True,
        )


def remove_account_login_index(college_id: str, account_id: int):
    """Remove all central index rows belonging to a deleted tenant account."""
    if not college_id or not account_id or not _index_ready():
        return
    TenantLoginIndex.objects.using('default').filter(
        college_id=college_id,
        account_id=account_id,
    ).delete()


def rebuild_login_index_for_college(registry: CollegeRegistry) -> int:
    """Rebuild central TenantLoginIndex pointers cleanly for one registered college."""
    if not _index_ready() or not registry.database_ready:
        return 0
    alias = register_college_database(registry)
    from colleges.shivaji_polytechnic_college.models import CollegeAccount, StudentProfile

    profiles_by_acc = dict(
        StudentProfile.objects.using(alias).values_list('account_id', 'phone')
    )
    accounts = list(
        CollegeAccount.objects.using(alias)
        .filter(college__college_id=registry.college_id)
        .select_related('college')
    )
    rows = []
    for acc in accounts:
        is_active = bool(acc.is_active and acc.college.is_active)
        for key in _account_keys(acc, profile_phone=profiles_by_acc.get(acc.pk, '') or ''):
            rows.append(
                TenantLoginIndex(
                    identifier_key=key,
                    college_id=registry.college_id,
                    account_id=acc.pk,
                    role=acc.role,
                    is_active=is_active,
                )
            )
    TenantLoginIndex.objects.using('default').filter(college_id=registry.college_id).delete()
    if rows:
        TenantLoginIndex.objects.using('default').bulk_create(rows, ignore_conflicts=True)
    return len(accounts)


def rebuild_all_login_indexes() -> dict[str, int]:
    """Rebuild central TenantLoginIndex across every registered college database."""
    summary = {}
    for reg in CollegeRegistry.objects.using('default').all().order_by('college_id'):
        summary[reg.college_id] = rebuild_login_index_for_college(reg)
    return summary
