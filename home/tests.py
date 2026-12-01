import atexit
import shutil
import tempfile
import uuid
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.db import connections
from django.test import Client, SimpleTestCase, TransactionTestCase
from django.urls import reverse

from home.models import CollegeProvisioningLog, CollegeRegistry, SupportTicket
from home.services.provisioning import next_college_id, provision_college
from config.tenant_context import register_college_database

TENANT_TEST_ALIASES = (
    'college_provision_test_a',
    'college_provision_test_b',
)
TENANT_TEST_ROOT = Path(tempfile.gettempdir()) / f'rise_lms_tenant_test_{uuid.uuid4().hex}'
TENANT_TEST_ROOT.mkdir(parents=True, exist_ok=True)

for tenant_alias, folder_name in zip(
    TENANT_TEST_ALIASES,
    ('example_technical_college', 'second_example_college'),
):
    database = deepcopy(settings.DATABASES['college_001'])
    database['NAME'] = str(
        TENANT_TEST_ROOT / 'colleges' / folder_name / f'{tenant_alias}.sqlite3'
    )
    Path(database['NAME']).parent.mkdir(parents=True, exist_ok=True)
    database.setdefault('TEST', {})['NAME'] = database['NAME']
    settings.DATABASES[tenant_alias] = database


def cleanup_tenant_test_databases():
    for tenant_alias in TENANT_TEST_ALIASES:
        if tenant_alias in connections.databases:
            connections[tenant_alias].close()
    if TENANT_TEST_ROOT.exists():
        shutil.rmtree(TENANT_TEST_ROOT)


atexit.register(cleanup_tenant_test_databases)


class TenantDatabaseRegistrationTests(SimpleTestCase):
    def test_dynamic_alias_is_registered_with_django_connections(self):
        alias = 'college_routeprobe'
        college = SimpleNamespace(
            college_id='routeprobe',
            name='Route Probe College',
            db_name=f'{alias}.sqlite3',
        )

        with TemporaryDirectory() as temp_dir:
            try:
                with patch('config.tenant_context.settings.BASE_DIR', Path(temp_dir)):
                    self.assertEqual(register_college_database(college), alias)
                    self.assertIn(alias, settings.DATABASES)
                    self.assertIn(alias, connections.databases)
                    self.assertEqual(
                        Path(connections.databases[alias]['NAME']),
                        Path(temp_dir)
                        / 'colleges'
                        / 'route_probe_college'
                        / f'{alias}.sqlite3',
                    )
            finally:
                settings.DATABASES.pop(alias, None)
                connections.databases.pop(alias, None)


class CollegeProvisioningTests(TransactionTestCase):
    databases = {'default', 'college_001', *TENANT_TEST_ALIASES}

    def create_tenant(self, college_id, name):
        return provision_college(
            college_id=college_id,
            college_name=name,
            admin_name='Asha Patil',
            admin_email=f'{college_id}@example.edu',
            creator_user=None,
        )

    def test_dashboard_provisions_college_then_assigns_admin(self):
        college_id = 'provision_test_a'
        alias = TENANT_TEST_ALIASES[0]
        superuser = User.objects.create_superuser(
            'centraladmin', 'central@example.edu', 'CentralPass123!'
        )
        client = Client()
        client.force_login(superuser)

        with (
            patch('home.services.provisioning.settings.BASE_DIR', TENANT_TEST_ROOT),
            patch('home.views.next_college_id', return_value=college_id),
        ):
            form = client.get(reverse('super_admin_provision'))
            self.assertContains(form, 'name="name"')
            self.assertContains(form, 'name="is_active"')
            self.assertNotContains(form, 'name="college_id"')
            self.assertNotContains(form, 'name="admin_email"')
            response = client.post(reverse('super_admin_provision'), {
                'name': 'Example Technical College',
                'is_active': 'on',
            })
            registry = CollegeRegistry.objects.get(name='Example Technical College')
            self.assertEqual(
                response.status_code,
                302,
            )
            self.assertEqual(
                response.url,
                reverse('super_admin_create_college_admin', args=[registry.pk]),
            )
            self.assertTrue(registry.is_active)
            self.assertTrue(registry.database_ready)
            self.assertTrue(registry.portal_ready)
            self.assertEqual(registry.college_id, college_id)
            self.assertEqual(registry.admin_email, '')
            self.assertEqual(
                Path(settings.DATABASES[alias]['NAME']),
                TENANT_TEST_ROOT
                / 'colleges'
                / 'example_technical_college'
                / f'{alias}.sqlite3',
            )
            self.assertTrue(Path(settings.DATABASES[alias]['NAME']).is_file())

            from colleges.shivaji_polytechnic_college.models import (
                College,
                CollegeAccount,
            )

            tenant_college = College.objects.using(alias).get(college_id=college_id)
            self.assertEqual(tenant_college.name, 'Example Technical College')
            self.assertFalse(
                CollegeAccount.objects.using(alias).filter(
                    college=tenant_college,
                    role=CollegeAccount.Role.ADMIN,
                ).exists()
            )

            with connections[alias].cursor() as cursor:
                cursor.execute(
                    "SELECT name FROM sqlite_master WHERE type='trigger'"
                )
                trigger_names = {row[0] for row in cursor.fetchall()}
            self.assertIn('assignmentversion_immutable_update', trigger_names)
            self.assertEqual(
                CollegeProvisioningLog.objects.get(
                    college_id=college_id
                ).status,
                CollegeProvisioningLog.Status.ACTIVE,
            )

            admin_url = reverse('super_admin_create_college_admin', args=[registry.pk])
            admin_form = client.get(admin_url)
            self.assertContains(admin_form, 'used as username')
            self.assertContains(admin_form, 'confirm_password')
            admin_response = client.post(admin_url, {
                'admin_name': 'Asha Patil',
                'admin_email': 'admin@example.edu',
                'password': 'StrongAdminPassword123!',
                'confirm_password': 'StrongAdminPassword123!',
                'is_active': 'on',
            })
            self.assertRedirects(
                admin_response,
                reverse('super_admin_dashboard'),
                fetch_redirect_response=False,
            )
            account = CollegeAccount.objects.using(alias).get(
                college=tenant_college, username='admin@example.edu'
            )
            self.assertEqual(account.email, 'admin@example.edu')
            self.assertTrue(account.check_password('StrongAdminPassword123!'))
            self.assertFalse(account.must_change_password)

            homepage = Client().get(reverse('home'))
            self.assertContains(homepage, 'Example Technical College')
            self.assertContains(homepage, f'href="/{registry.url_slug}/login/"')

            slug = registry.url_slug
            login_response = client.post(f'/{slug}/login/', {
                'identifier': 'admin@example.edu',
                'password': 'StrongAdminPassword123!',
            })
            self.assertEqual(login_response.status_code, 302)
            self.assertEqual(login_response.url, f'/{slug}/dashboard/')
            restricted = client.get(f'/{slug}/admin/accounts/')
            self.assertEqual(restricted.status_code, 200)

    def test_college_name_edit_moves_database_and_updates_portal_slug(self):
        alias = TENANT_TEST_ALIASES[1]
        with patch('home.services.provisioning.settings.BASE_DIR', TENANT_TEST_ROOT):
            provisioned = self.create_tenant(
                'provision_test_b',
                'Second Example College',
            )
            college = provisioned['registry']
            old_path = Path(settings.DATABASES[alias]['NAME'])
            new_name = 'Second Example Science College'
            superuser = User.objects.create_superuser(
                'renameadmin', 'rename@example.edu', 'CentralPass123!'
            )
            client = Client()
            client.force_login(superuser)
            edit_url = reverse('super_admin_edit_college', args=[college.pk])
            edit_form = client.get(edit_url)
            self.assertContains(edit_form, 'name="is_active"')
            self.assertContains(
                client.get(reverse('super_admin_dashboard')),
                'Edit college',
            )
            self.assertRedirects(
                client.post(edit_url, {
                    'name': new_name,
                    'is_active': 'on',
                }),
                reverse('super_admin_dashboard'),
                fetch_redirect_response=False,
            )

            college.refresh_from_db()
            new_path = Path(settings.DATABASES[alias]['NAME'])
            self.assertEqual(college.name, new_name)
            self.assertTrue(college.is_active)
            self.assertEqual(college.url_slug, 'second-example-science-college')
            self.assertFalse(old_path.exists())
            self.assertTrue(new_path.is_file())
            self.assertEqual(
                new_path.parent,
                TENANT_TEST_ROOT / 'colleges' / 'second_example_science_college',
            )
            self.assertEqual(
                Path(college.database_path),
                Path('colleges')
                / 'second_example_science_college'
                / 'college_provision_test_b.sqlite3',
            )
            connections[alias].close()
            settings.DATABASES[alias]['NAME'] = str(old_path)
            register_college_database(college)
            self.assertEqual(
                Path(settings.DATABASES[alias]['NAME']),
                new_path,
            )
            homepage = Client().get(reverse('home'))
            self.assertContains(homepage, new_name)
            self.assertContains(homepage, f'href="/{college.url_slug}/login/"')
            self.assertRedirects(
                client.post(edit_url, {
                    'name': new_name,
                }),
                reverse('super_admin_dashboard'),
                fetch_redirect_response=False,
            )
            college.refresh_from_db()
            self.assertFalse(college.is_active)
            homepage = Client().get(reverse('home'))
            self.assertNotContains(homepage, new_name)

            from colleges.shivaji_polytechnic_college.models import College

            tenant_college = College.objects.using(alias).get(
                college_id=college.college_id
            )
            self.assertEqual(tenant_college.name, new_name)

    def test_next_college_id_uses_next_available_number(self):
        CollegeRegistry.objects.create(
            college_id='007',
            name='Identifier Test College',
            is_active=False,
        )

        self.assertEqual(next_college_id(), '008')

    def test_dashboard_open_ticket_metric_counts_all_open_tickets(self):
        superuser = User.objects.create_superuser(
            'ticketmetricadmin', 'tickets@example.edu', 'CentralPass123!'
        )
        client = Client()
        client.force_login(superuser)

        for ticket_number in range(6):
            SupportTicket.objects.create(
                college_id='001',
                sender_email=f'sender{ticket_number}@example.edu',
                subject=f'Ticket {ticket_number}',
                message='Support request',
            )
        SupportTicket.objects.create(
            college_id='001',
            sender_email='resolved@example.edu',
            subject='Resolved ticket',
            message='Resolved support request',
            status=SupportTicket.Status.RESOLVED,
        )

        dashboard = client.get(reverse('super_admin_dashboard'))

        self.assertEqual(dashboard.context['open_ticket_count'], 6)
        self.assertEqual(len(dashboard.context['tickets']), 5)

    def test_college_session_cannot_be_reused_for_another_tenant(self):
        first_id = 'provision_test_a'
        second_id = 'provision_test_b'
        client = Client()

        with patch('home.services.provisioning.settings.BASE_DIR', TENANT_TEST_ROOT):
            first = self.create_tenant(
                first_id, 'Example Technical College'
            )
            second = self.create_tenant(
                second_id, 'Second Example College'
            )
            login = client.post(f'/{first["registry"].url_slug}/login/', {
                'identifier': first['admin_email'],
                'password': first['temporary_password'],
            })
            self.assertRedirects(
                login,
                f'/{first["registry"].url_slug}/password/change/',
                fetch_redirect_response=False,
            )

            response = client.get(f'/{second["registry"].url_slug}/dashboard/')
            self.assertRedirects(
                response,
                f'/{second["registry"].url_slug}/login/',
                fetch_redirect_response=False,
            )

    def test_dashboard_assigns_additional_college_admin(self):
        college_id = 'provision_test_b'
        alias = TENANT_TEST_ALIASES[1]
        superuser = User.objects.create_superuser(
            'centralassigner', 'assigner@example.edu', 'CentralPass123!'
        )
        client = Client()
        client.force_login(superuser)

        with patch('home.services.provisioning.settings.BASE_DIR', TENANT_TEST_ROOT):
            provision_college(
                college_id,
                'Second Example College',
                'First Admin',
                'first@example.edu',
                superuser,
            )
            college = CollegeRegistry.objects.get(college_id=college_id)
            form = client.get(
                reverse('super_admin_create_college_admin', args=[college.pk])
            )
            self.assertContains(form, 'Assign College Admin')
            self.assertContains(form, 'confirm_password')
            self.assertContains(form, 'name="is_active"')
            self.assertContains(form, 'used as username')
            self.assertNotContains(form, 'name="admin_username"')
            dashboard = client.get(reverse('super_admin_dashboard'))
            self.assertContains(dashboard, 'Edit First Admin')
            response = client.post(
                reverse('super_admin_create_college_admin', args=[college.pk]),
                {
                    'admin_name': 'Second Admin',
                    'admin_email': 'second@example.edu',
                    'password': 'StrongAdminPassword123!',
                    'confirm_password': 'StrongAdminPassword123!',
                    'is_active': 'on',
                },
                follow=True,
            )
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, 'saved for Second Example College')

            from colleges.shivaji_polytechnic_college.models import CollegeAccount

            account = CollegeAccount.objects.using(alias).get(
                username='second@example.edu'
            )
            self.assertEqual(account.full_name, 'Second Admin')
            self.assertEqual(account.email, 'second@example.edu')
            self.assertTrue(account.check_password('StrongAdminPassword123!'))
            self.assertTrue(account.is_active)
            self.assertFalse(account.must_change_password)

            edit_url = reverse(
                'super_admin_edit_college_admin',
                args=[college.pk, account.pk],
            )
            edit_form = client.get(edit_url)
            self.assertContains(edit_form, 'Edit College Admin')
            self.assertContains(edit_form, 'value="second@example.edu"')
            edit_response = client.post(edit_url, {
                'admin_name': 'Updated Second Admin',
                'admin_email': 'updated.second@example.edu',
                'password': 'UpdatedAdminPassword123!',
                'confirm_password': 'UpdatedAdminPassword123!',
                'is_active': 'on',
            }, follow=True)
            self.assertContains(edit_response, 'updated.second@example.edu updated')
            account.refresh_from_db(using=alias)
            self.assertEqual(account.full_name, 'Updated Second Admin')
            self.assertEqual(account.email, 'updated.second@example.edu')
            self.assertEqual(account.username, 'updated.second@example.edu')
            self.assertTrue(account.check_password('UpdatedAdminPassword123!'))
            self.assertTrue(account.is_active)

            inactive_response = client.post(
                reverse('super_admin_create_college_admin', args=[college.pk]),
                {
                    'admin_name': 'Inactive Admin',
                    'admin_email': 'inactive@example.edu',
                    'password': 'AnotherStrongPassword123!',
                    'confirm_password': 'AnotherStrongPassword123!',
                },
                follow=True,
            )
            self.assertContains(inactive_response, 'saved for Second Example College')
            inactive_account = CollegeAccount.objects.using(alias).get(
                username='inactive@example.edu'
            )
            self.assertFalse(inactive_account.is_active)

            mismatch_response = client.post(
                reverse('super_admin_create_college_admin', args=[college.pk]),
                {
                    'admin_name': 'Mismatch Admin',
                    'admin_email': 'mismatch@example.edu',
                    'password': 'StrongAdminPassword123!',
                    'confirm_password': 'DifferentStrongPassword123!',
                    'is_active': 'on',
                },
                follow=True,
            )
            self.assertContains(mismatch_response, 'Password and confirm password do not match.')
            self.assertFalse(
                CollegeAccount.objects.using(alias).filter(
                    username='mismatch@example.edu'
                ).exists()
            )


class LegacyCollegeUrlTests(TransactionTestCase):
    databases = {'default'}

    def test_old_college_path_redirects_to_name_based_url(self):
        response = Client().get('/college_001/login/')

        self.assertEqual(response.status_code, 301)
        self.assertEqual(response['Location'], '/shivaji-polytechnic-college/login/')
