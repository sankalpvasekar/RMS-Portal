"""Keep central TenantLoginIndex synchronized with isolated tenant CollegeAccount changes."""
from django.db.models.signals import post_delete, post_save

from config.tenant_context import get_current_database_alias


def _sync_college_account(sender, instance, raw=False, using=None, **kwargs):
    if raw:
        return
    from home.services.login_index import sync_account_login_index

    sync_account_login_index(instance, db_alias=using or instance._state.db)


def _delete_college_account(sender, instance, using=None, **kwargs):
    from home.services.login_index import remove_account_login_index
    from .models import College

    db_alias = using or instance._state.db or get_current_database_alias()
    college_id = (
        College.objects.using(db_alias)
        .filter(pk=instance.college_id)
        .values_list('college_id', flat=True)
        .first()
    )
    if college_id:
        remove_account_login_index(college_id, instance.pk)


def _sync_student_profile_phone(sender, instance, raw=False, using=None, **kwargs):
    if raw or not instance.account_id:
        return
    from home.services.login_index import sync_account_login_index
    from .models import CollegeAccount

    db_alias = using or instance._state.db or get_current_database_alias()
    account = CollegeAccount.objects.using(db_alias).filter(pk=instance.account_id).first()
    if account is not None:
        sync_account_login_index(account, db_alias=db_alias, phone_override=instance.phone or '')


def register_tenant_signals():
    from .models import CollegeAccount, StudentProfile

    post_save.connect(
        _sync_college_account,
        sender=CollegeAccount,
        dispatch_uid='tenant_login_index_account_save',
    )
    post_delete.connect(
        _delete_college_account,
        sender=CollegeAccount,
        dispatch_uid='tenant_login_index_account_delete',
    )
    post_save.connect(
        _sync_student_profile_phone,
        sender=StudentProfile,
        dispatch_uid='tenant_login_index_profile_save',
    )
