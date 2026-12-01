import logging
import re
import secrets
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.contrib.auth.password_validation import validate_password
from django.core.validators import validate_email
from django.db import connections, transaction
from django.db.models import Q

from config.tenant_context import (
    college_database_alias,
    college_database_path,
    college_folder_name,
    college_url_slug,
    register_college_database,
)
from ..models import CollegeProvisioningLog, CollegeRegistry

logger = logging.getLogger(__name__)


def next_college_id():
    numeric_ids = [
        int(college_id)
        for college_id in CollegeRegistry.objects.values_list('college_id', flat=True)
        if college_id.isdigit()
    ]
    next_id = max(numeric_ids, default=1) + 1
    if len(str(next_id)) > 20:
        raise ValueError('No more college identifiers are available.')
    return str(next_id).zfill(3)


def provision_college(
    college_id,
    college_name,
    admin_name=None,
    admin_email=None,
    creator_user=None,
    is_active=True,
):
    clean_id = re.sub(r'[^a-zA-Z0-9_]', '', college_id.lower())
    if not clean_id or clean_id != college_id.lower():
        raise ValueError('College ID may contain only letters, numbers, and underscores.')
    if len(clean_id) > 20:
        raise ValueError('College ID cannot be longer than 20 characters.')

    college_name = college_name.strip()
    admin_name = (admin_name or '').strip()
    admin_email = (admin_email or '').strip().lower()
    if not college_name:
        raise ValueError('College name is required.')
    if bool(admin_name) != bool(admin_email):
        raise ValueError('Provide both College Admin name and email, or leave both blank.')
    if len(college_name) > 200 or len(admin_name) > 200:
        raise ValueError('College name and admin name cannot be longer than 200 characters.')
    if admin_email:
        if len(admin_email) > 150:
            raise ValueError('Admin email cannot be longer than 150 characters because it is also the username.')
        try:
            validate_email(admin_email)
        except ValidationError as error:
            raise ValueError('Enter a valid College Admin email address.') from error

    folder_name = college_folder_name(college_name)
    if not folder_name:
        raise ValueError('College name must include at least one valid character.')

    alias = college_database_alias(clean_id)
    db_name = f'{alias}.sqlite3'
    registry = CollegeRegistry.objects.filter(college_id=clean_id).first()
    if clean_id == '001':
        raise ValueError('The primary college is already configured and cannot be provisioned again.')
    if registry and college_url_slug(registry.name) != college_url_slug(college_name):
        raise ValueError(
            f'College ID {clean_id} already belongs to {registry.name}.'
        )
    if registry and college_database_path(registry).is_file():
        existing_alias = register_college_database(registry)
        try:
            from colleges.shivaji_polytechnic_college.models import CollegeAccount

            if CollegeAccount._meta.db_table in connections[existing_alias].introspection.table_names():
                if CollegeAccount.objects.using(existing_alias).filter(
                    role=CollegeAccount.Role.ADMIN
                ).exists():
                    raise ValueError(
                        'A College Admin already exists. Do not provision this college again.'
                    )
        finally:
            connections[existing_alias].close()
    slug_conflict = CollegeRegistry.objects.filter(name__iexact=college_name).exclude(
        college_id=clean_id
    ).first()
    if slug_conflict:
        raise ValueError(f'This name is already registered for {slug_conflict.college_id}.')
    if any(
        college_url_slug(item.name) == college_url_slug(college_name)
        for item in CollegeRegistry.objects.exclude(college_id=clean_id).only('name')
    ):
        raise ValueError('Another college already uses this portal URL.')

    registry, _ = CollegeRegistry.objects.get_or_create(
        college_id=clean_id,
        defaults={
            'name': college_name,
            'admin_email': admin_email,
            'db_name': db_name,
            'is_active': False,
        },
    )
    folder_path = settings.BASE_DIR / 'colleges' / folder_name
    folder_path.mkdir(parents=True, exist_ok=True)
    registry.db_name = db_name
    registry.is_active = False
    registry.is_provisioned = False
    registry.save(update_fields=['db_name', 'is_active', 'is_provisioned'])

    log = CollegeProvisioningLog.objects.create(
        college_id=clean_id,
        college_name=college_name,
        status=CollegeProvisioningLog.Status.PENDING,
        folder_path=str(folder_path),
        db_alias=alias,
        created_by=creator_user,
        log_details=(
            'Creating isolated database and initial College Admin.'
            if admin_email
            else 'Creating isolated college database and portal.'
        ),
    )

    try:
        register_college_database(registry)
        database_path = college_database_path(registry)
        database_path.parent.mkdir(parents=True, exist_ok=True)
        call_command('migrate', database=alias, interactive=False, verbosity=0)

        from colleges.shivaji_polytechnic_college.models import (
            College,
            CollegeAccount,
            Department,
        )

        with transaction.atomic(using=alias):
            college = College.objects.using(alias).filter(college_id=clean_id).first()
            if college is None:
                seeded_colleges = list(College.objects.using(alias).all()[:2])
                if len(seeded_colleges) > 1:
                    raise ValueError('Tenant database contains multiple college records.')
                if seeded_colleges:
                    college = seeded_colleges[0]
                    college.college_id = clean_id
                    college.name = college_name
                    college.save(using=alias, update_fields=['college_id', 'name'])
                else:
                    college = College.objects.using(alias).create(
                        college_id=clean_id,
                        name=college_name,
                        is_active=True,
                    )
            else:
                college.name = college_name
                college.save(using=alias, update_fields=['name'])

            temporary_password = None
            if admin_email:
                if CollegeAccount.objects.using(alias).filter(
                    college=college, role=CollegeAccount.Role.ADMIN
                ).exists():
                    raise ValueError('A College Admin already exists for this college.')
                if CollegeAccount.objects.using(alias).filter(college_id=college.pk).filter(
                    Q(username__iexact=admin_email) | Q(email__iexact=admin_email)
                ).exists():
                    raise ValueError('That College Admin email is already in use at this college.')

                department, _ = Department.objects.using(alias).get_or_create(
                    college_id=college.pk,
                    code='GENERAL',
                    defaults={'name': 'General', 'is_active': True},
                )
                temporary_password = secrets.token_urlsafe(15)
                admin = CollegeAccount(
                    college_id=college.pk,
                    department_id=department.pk,
                    role=CollegeAccount.Role.ADMIN,
                    full_name=admin_name,
                    username=admin_email,
                    email=admin_email,
                    must_change_password=True,
                    is_active=True,
                )
                admin.set_password(temporary_password)
                admin.save(using=alias)

        registry.name = college_name
        registry.admin_email = admin_email
        registry.db_name = db_name
        registry.is_provisioned = True
        registry.is_active = is_active
        registry.save(update_fields=[
            'name', 'admin_email', 'db_name', 'is_provisioned', 'is_active',
        ])

        log.status = CollegeProvisioningLog.Status.ACTIVE
        log.log_details = (
            'Dedicated database migrated and initial College Admin created.'
            if admin_email
            else 'Dedicated database migrated and college portal created.'
        )
        log.save(update_fields=['status', 'log_details'])
        return {
            'registry': registry,
            'log': log,
            'folder_path': str(folder_path),
            'database_path': str(database_path),
            'db_alias': alias,
            'admin_email': admin_email,
            'temporary_password': temporary_password,
        }
    except Exception:
        registry.is_active = False
        registry.is_provisioned = False
        registry.save(update_fields=['is_active', 'is_provisioned'])
        log.status = CollegeProvisioningLog.Status.FAILED
        log.log_details = 'Provisioning failed. Check server logs and retry from the dashboard.'
        log.save(update_fields=['status', 'log_details'])
        logger.exception('College provisioning failed for college ID %s.', clean_id)
        raise
    finally:
        if alias in settings.DATABASES:
            connections[alias].close()


def update_college(college, college_name, is_active):
    college_name = college_name.strip()
    if not college_name:
        raise ValueError('College name is required.')
    if len(college_name) > 200:
        raise ValueError('College name cannot be longer than 200 characters.')

    new_slug = college_url_slug(college_name)
    if not new_slug:
        raise ValueError('College name must include at least one valid character.')
    for other in CollegeRegistry.objects.exclude(pk=college.pk).only('college_id', 'name'):
        if college_url_slug(other.name) == new_slug:
            raise ValueError(f'This name is already registered for {other.college_id}.')

    old_name = college.name
    old_is_active = college.is_active
    old_database_path_value = college.database_path
    old_folder = settings.BASE_DIR / 'colleges' / college_folder_name(old_name)
    new_folder = settings.BASE_DIR / 'colleges' / college_folder_name(college_name)
    alias = college_database_alias(college.college_id)
    register_college_database(college)
    database_config = settings.DATABASES[alias]
    old_database_setting = database_config['NAME']
    database_is_sqlite = database_config['ENGINE'].endswith('sqlite3')
    old_database_path = college_database_path(college)
    database_filename = Path(college.db_name or f'{alias}.sqlite3').name
    new_database_path = new_folder / database_filename
    same_folder = old_folder.resolve() == new_folder.resolve()
    move_folder = (
        database_is_sqlite
        and not same_folder
        and old_database_path.parent.resolve() == old_folder.resolve()
        and old_folder.exists()
    )
    move_database = (
        database_is_sqlite
        and not same_folder
        and not move_folder
        and old_database_path.is_file()
    )
    if not same_folder and new_folder.exists():
        raise ValueError('The destination college folder already exists.')

    moved_folder = False
    moved_database = False
    registry_saved = False
    try:
        connections[alias].close()
        if move_folder:
            new_folder.parent.mkdir(parents=True, exist_ok=True)
            old_folder.replace(new_folder)
            moved_folder = True
        elif move_database:
            new_folder.mkdir(parents=True, exist_ok=True)
            old_database_path.replace(new_database_path)
            moved_database = True

        if database_is_sqlite and not same_folder:
            database_config['NAME'] = str(new_database_path)
            connections.databases[alias] = database_config
            college.database_path = str(
                Path('colleges') / college_folder_name(college_name) / database_filename
            )

        college.name = college_name
        college.is_active = is_active
        update_fields = ['name', 'is_active']
        if database_is_sqlite and not same_folder:
            update_fields.append('database_path')
        college.save(update_fields=update_fields)
        registry_saved = True

        if database_is_sqlite and new_database_path.is_file():
            from colleges.shivaji_polytechnic_college.models import College

            with transaction.atomic(using=alias):
                tenant_college = College.objects.using(alias).filter(
                    college_id=college.college_id
                ).first()
                if tenant_college is not None:
                    tenant_college.name = college_name
                    tenant_college.save(using=alias, update_fields=['name'])
    except Exception:
        college.name = old_name
        college.is_active = old_is_active
        college.database_path = old_database_path_value
        if registry_saved:
            try:
                college.save(update_fields=[
                    'name',
                    'is_active',
                    'database_path',
                ])
            except Exception:
                logger.exception('Could not restore college registry after a failed rename.')
        try:
            connections[alias].close()
            if moved_folder:
                new_folder.replace(old_folder)
            elif moved_database:
                old_database_path.parent.mkdir(parents=True, exist_ok=True)
                new_database_path.replace(old_database_path)
            database_config['NAME'] = old_database_setting
            connections.databases[alias] = database_config
        except Exception:
            logger.exception('Could not restore the college database after a failed rename.')
        raise
    finally:
        connections[alias].close()


def create_college_admin(
    college,
    admin_name,
    admin_email,
    password,
    confirm_password,
    is_active,
    creator_user,
):
    admin_name = admin_name.strip()
    admin_email = admin_email.strip().lower()
    if not all((admin_name, admin_email)):
        raise ValueError('Admin name and email are required.')
    if not password or not confirm_password:
        raise ValueError('Password and confirm password are required.')
    if password != confirm_password:
        raise ValueError('Password and confirm password do not match.')
    if len(admin_name) > 200 or len(admin_email) > 150:
        raise ValueError('An admin field is longer than the supported limit.')
    try:
        validate_email(admin_email)
    except ValidationError as error:
        raise ValueError('Enter a valid College Admin email address.') from error
    if not college.portal_ready:
        raise ValueError('Complete this college setup before assigning an admin.')

    alias = register_college_database(college)
    try:
        from colleges.shivaji_polytechnic_college.models import (
            College as TenantCollege,
            CollegeAccount,
            Department,
        )

        with transaction.atomic(using=alias):
            tenant_college = TenantCollege.objects.using(alias).filter(
                college_id=college.college_id,
                is_active=True,
            ).first()
            if tenant_college is None:
                raise ValueError('The tenant college record is missing or inactive.')
            if CollegeAccount.objects.using(alias).filter(
                college_id=tenant_college.pk
            ).filter(
                Q(username__iexact=admin_email) | Q(email__iexact=admin_email)
            ).exists():
                raise ValueError('That email is already in use at this college.')

            department, _ = Department.objects.using(alias).get_or_create(
                college_id=tenant_college.pk,
                code='GENERAL',
                defaults={'name': 'General', 'is_active': True},
            )
            account = CollegeAccount(
                college_id=tenant_college.pk,
                department_id=department.pk,
                role=CollegeAccount.Role.ADMIN,
                full_name=admin_name,
                username=admin_email,
                email=admin_email,
                must_change_password=False,
                is_active=is_active,
            )
            try:
                validate_password(password, user=account)
            except ValidationError as error:
                raise ValueError(' '.join(error.messages)) from error
            account.set_password(password)
            account.save(using=alias)

        CollegeProvisioningLog.objects.create(
            college_id=college.college_id,
            college_name=college.name,
            status=CollegeProvisioningLog.Status.ACTIVE,
            folder_path=str(college_database_path(college).parent),
            db_alias=alias,
            created_by=creator_user,
            log_details=f'College Admin account assigned to {admin_email}.',
        )
        if not college.admin_email:
            college.admin_email = admin_email
            college.save(update_fields=['admin_email'])
        return {
            'admin_email': admin_email,
        }
    except ValueError:
        raise
    except Exception:
        logger.exception(
            'College Admin assignment failed for college ID %s.',
            college.college_id,
        )
        raise
    finally:
        connections[alias].close()


def list_college_admins(college):
    if not college.portal_ready:
        return []

    alias = register_college_database(college)
    try:
        from colleges.shivaji_polytechnic_college.models import College, CollegeAccount

        tenant_college = College.objects.using(alias).filter(
            college_id=college.college_id
        ).first()
        if tenant_college is None:
            return []
        return list(
            CollegeAccount.objects.using(alias).filter(
                college_id=tenant_college.pk,
                role=CollegeAccount.Role.ADMIN,
            ).order_by('full_name', 'id').values(
                'id', 'full_name', 'email', 'is_active',
            )
        )
    finally:
        connections[alias].close()


def update_college_admin(
    college,
    account_id,
    admin_name,
    admin_email,
    password,
    confirm_password,
    is_active,
    creator_user,
):
    admin_name = admin_name.strip()
    admin_email = admin_email.strip().lower()
    if not admin_name or not admin_email:
        raise ValueError('Admin name and email are required.')
    if len(admin_name) > 200 or len(admin_email) > 150:
        raise ValueError('Admin name or email is longer than the supported limit.')
    try:
        validate_email(admin_email)
    except ValidationError as error:
        raise ValueError('Enter a valid College Admin email address.') from error
    if bool(password) != bool(confirm_password):
        raise ValueError('Enter and confirm the new password, or leave both blank.')
    if password and password != confirm_password:
        raise ValueError('Password and confirm password do not match.')

    alias = register_college_database(college)
    try:
        from colleges.shivaji_polytechnic_college.models import (
            College as TenantCollege,
            CollegeAccount,
        )

        with transaction.atomic(using=alias):
            tenant_college = TenantCollege.objects.using(alias).filter(
                college_id=college.college_id
            ).first()
            if tenant_college is None:
                raise ValueError('The tenant college record is missing.')
            account = CollegeAccount.objects.using(alias).filter(
                pk=account_id,
                college_id=tenant_college.pk,
                role=CollegeAccount.Role.ADMIN,
            ).first()
            if account is None:
                raise ValueError('College Admin account was not found.')
            if CollegeAccount.objects.using(alias).filter(
                college_id=tenant_college.pk,
            ).filter(
                Q(username__iexact=admin_email) | Q(email__iexact=admin_email)
            ).exclude(pk=account.pk).exists():
                raise ValueError('That email is already in use at this college.')

            account.full_name = admin_name
            account.email = admin_email
            account.username = admin_email
            account.is_active = is_active
            update_fields = ['full_name', 'email', 'username', 'is_active', 'updated_at']
            if password:
                try:
                    validate_password(password, user=account)
                except ValidationError as error:
                    raise ValueError(' '.join(error.messages)) from error
                account.set_password(password)
                account.must_change_password = False
                update_fields.extend(['password', 'must_change_password'])
            account.save(using=alias, update_fields=update_fields)

        CollegeProvisioningLog.objects.create(
            college_id=college.college_id,
            college_name=college.name,
            status=CollegeProvisioningLog.Status.ACTIVE,
            folder_path=str(college_database_path(college).parent),
            db_alias=alias,
            created_by=creator_user,
            log_details=f'College Admin account updated: {admin_email}.',
        )
        return {'admin_email': admin_email}
    except ValueError:
        raise
    except Exception:
        logger.exception(
            'College Admin update failed for college ID %s and account %s.',
            college.college_id,
            account_id,
        )
        raise
    finally:
        connections[alias].close()
