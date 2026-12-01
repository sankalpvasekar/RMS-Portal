from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from colleges.shivaji_polytechnic_college.models import College, Department, CollegeAccount


class CollegeAuthenticationTests(TestCase):
    databases = {'default', 'college_001'}

    def setUp(self):
        self.college, _ = College.objects.using('college_001').get_or_create(
            college_id='001',
            defaults={'name': 'Shivaji Polytechnic College'},
        )
        self.department = Department.objects.using('college_001').create(
            college=self.college, code='CSE', name='Computer Science'
        )

    def create_account(self, role, identifier_field, identifier):
        account = CollegeAccount(
            college=self.college,
            department=self.department if role != CollegeAccount.Role.ADMIN else None,
            role=role,
            full_name=f'Test {role}',
            is_active=True,
        )
        setattr(account, identifier_field, identifier)
        account.set_password('StrongPass!2026')
        account.save(using='college_001')
        return account

    def test_college_admin_logs_in_with_username(self):
        account = self.create_account(CollegeAccount.Role.ADMIN, 'username', 'collegeadmin')
        response = self.client.post(reverse('college_001:college_login'), {
            'identifier': 'collegeadmin',
            'password': 'StrongPass!2026',
        })
        self.assertRedirects(response, reverse('college_001:dashboard'))
        self.assertEqual(self.client.session['college_001_account_id'], account.id)
        self.assertEqual(self.client.session['college_001_role'], 'admin')

    def test_employee_id_login_and_role_redirect(self):
        account = self.create_account(CollegeAccount.Role.FACULTY, 'employee_id', 'EMP001')
        response = self.client.post(reverse('college_001:college_login'), {
            'identifier': 'EMP001',
            'password': 'StrongPass!2026',
        })
        self.assertRedirects(response, reverse('college_001:dashboard'))
        dashboard = self.client.get(reverse('college_001:dashboard'))
        self.assertContains(dashboard, 'Faculty Dashboard')

    def test_student_logs_in_with_enrollment_number(self):
        self.create_account(CollegeAccount.Role.STUDENT, 'enrollment_number', 'ENR001')
        response = self.client.post(reverse('college_001:college_login'), {
            'identifier': 'ENR001',
            'password': 'StrongPass!2026',
        })
        self.assertRedirects(response, reverse('college_001:dashboard'))
        self.assertContains(self.client.get(reverse('college_001:dashboard')), 'Student Dashboard')

    def test_inactive_account_cannot_login(self):
        account = self.create_account(CollegeAccount.Role.ADMIN, 'username', 'inactive')
        account.is_active = False
        account.save(using='college_001', update_fields=['is_active'])
        response = self.client.post(reverse('college_001:college_login'), {
            'identifier': 'inactive',
            'password': 'StrongPass!2026',
        })
        self.assertContains(response, 'Invalid credentials')
        self.assertNotIn('college_001_account_id', self.client.session)

    def test_role_permission_denies_faculty_admin_page(self):
        self.create_account(CollegeAccount.Role.FACULTY, 'employee_id', 'EMP002')
        self.client.post(reverse('college_001:college_login'), {
            'identifier': 'EMP002',
            'password': 'StrongPass!2026',
        })
        response = self.client.get(reverse('college_001:account_management'))
        self.assertEqual(response.status_code, 403)

    def test_logout_clears_college_session(self):
        self.create_account(CollegeAccount.Role.STUDENT, 'enrollment_number', 'ENR002')
        self.client.post(reverse('college_001:college_login'), {
            'identifier': 'ENR002',
            'password': 'StrongPass!2026',
        })
        response = self.client.get(reverse('college_001:college_logout'))
        self.assertRedirects(response, reverse('college_001:college_login'))
        self.assertNotIn('college_001_account_id', self.client.session)

    def test_central_super_admin_is_not_college_account(self):
        super_admin = get_user_model().objects.create_superuser(
            username='central-admin', email='central@example.com',
            password='StrongCentral!2026',
        )
        response = self.client.post(reverse('super_admin_login'), {
            'username': 'central-admin',
            'password': 'StrongCentral!2026',
        })
        self.assertRedirects(response, reverse('super_admin_dashboard'))
        self.assertTrue(CollegeAccount.objects.using('college_001').count() == 0)

    def test_account_from_another_college_is_denied(self):
        other_college = College.objects.using('college_001').create(
            college_id='002', name='Other Polytechnic College'
        )
        account = CollegeAccount(
            college=other_college,
            role=CollegeAccount.Role.ADMIN,
            full_name='Other Admin',
            username='otheradmin',
            is_active=True,
        )
        account.set_password('StrongPass!2026')
        account.save(using='college_001')
        response = self.client.post(reverse('college_001:college_login'), {
            'identifier': 'otheradmin',
            'password': 'StrongPass!2026',
        })
        self.assertContains(response, 'Invalid credentials')

    def test_password_change_updates_college_local_password(self):
        account = self.create_account(
            CollegeAccount.Role.STUDENT, 'enrollment_number', 'ENR003'
        )
        account.must_change_password = True
        account.save(using='college_001', update_fields=['must_change_password'])
        self.client.post(reverse('college_001:college_login'), {
            'identifier': 'ENR003',
            'password': 'StrongPass!2026',
        })
        response = self.client.post(reverse('college_001:password_change'), {
            'current_password': 'StrongPass!2026',
            'new_password': 'NewStrongPass!2026',
            'confirm_password': 'NewStrongPass!2026',
        })
        self.assertRedirects(response, reverse('college_001:dashboard'))
        account.refresh_from_db(using='college_001')
        self.assertTrue(account.check_password('NewStrongPass!2026'))
        self.assertFalse(account.must_change_password)
