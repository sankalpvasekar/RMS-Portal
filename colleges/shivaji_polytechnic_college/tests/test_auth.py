from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from colleges.shivaji_polytechnic_college.models import (
    AcademicYear, College, CollegeAccount, Department, Division, Program,
    ProgramClass, Semester, StudentProfile,
)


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
        self.academic_year = AcademicYear.objects.using('college_001').create(
            college=self.college,
            name='2025-2026',
            starts_on=date(2025, 6, 1),
            ends_on=date(2026, 5, 31),
            is_current=True,
            is_active=True,
        )
        self.program = Program.objects.using('college_001').create(
            college=self.college,
            department=self.department,
            code='BTECH-CSE',
            name='Computer Science Engineering',
        )
        self.program_class = ProgramClass.objects.using('college_001').create(
            college=self.college,
            program=self.program,
            name='First Year',
            sequence=1,
        )
        self.semester = Semester.objects.using('college_001').create(
            college=self.college,
            program_class=self.program_class,
            number=1,
            name='Semester 1',
            is_open=True,
            is_active=True,
        )
        self.division = Division.objects.using('college_001').create(
            college=self.college,
            program_class=self.program_class,
            academic_year=self.academic_year,
            name='A',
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
        if role == CollegeAccount.Role.STUDENT:
            StudentProfile.objects.using('college_001').create(
                account=account,
                department=self.department,
                program_class=self.program_class,
                semester=self.semester,
                academic_year=self.academic_year,
                division=self.division,
            )
        return account

    def test_college_admin_logs_in_with_email_only(self):
        account = self.create_account(CollegeAccount.Role.ADMIN, 'email', 'admin@college.edu')
        account.username = 'collegeadmin'
        account.save(using='college_001', update_fields=['username'])

        # Username must be rejected
        bad = self.client.post(reverse('college_001:college_login'), {
            'identifier': 'collegeadmin',
            'password': 'StrongPass!2026',
        })
        self.assertEqual(bad.status_code, 200)
        self.assertNotIn('college_001_account_id', self.client.session)

        # Email succeeds
        response = self.client.post(reverse('college_001:college_login'), {
            'identifier': 'admin@college.edu',
            'password': 'StrongPass!2026',
        })
        self.assertRedirects(response, reverse('college_001:dashboard'))
        self.assertEqual(self.client.session['college_001_account_id'], account.id)
        self.assertEqual(self.client.session['college_001_role'], 'admin')

    def test_faculty_logs_in_with_email_and_employee_id_rejected(self):
        account = self.create_account(CollegeAccount.Role.FACULTY, 'email', 'fac1@college.edu')
        account.employee_id = 'EMP001'
        account.save(using='college_001', update_fields=['employee_id'])

        bad = self.client.post(reverse('college_001:college_login'), {
            'identifier': 'EMP001',
            'password': 'StrongPass!2026',
        })
        self.assertEqual(bad.status_code, 200)
        self.assertNotIn('college_001_account_id', self.client.session)

        response = self.client.post(reverse('college_001:college_login'), {
            'identifier': 'fac1@college.edu',
            'password': 'StrongPass!2026',
        })
        self.assertRedirects(response, reverse('college_001:dashboard'))
        dashboard = self.client.get(reverse('college_001:dashboard'))
        self.assertContains(dashboard, 'Faculty Dashboard')

    def test_student_logs_in_with_phone_only(self):
        account = self.create_account(CollegeAccount.Role.STUDENT, 'phone_number', '9876543210')
        account.enrollment_number = 'ENR001'
        account.save(using='college_001', update_fields=['enrollment_number'])

        bad = self.client.post(reverse('college_001:college_login'), {
            'identifier': 'ENR001',
            'password': 'StrongPass!2026',
        })
        self.assertEqual(bad.status_code, 200)
        self.assertNotIn('college_001_account_id', self.client.session)

        response = self.client.post(reverse('college_001:college_login'), {
            'identifier': '9876543210',
            'password': 'StrongPass!2026',
        })
        self.assertRedirects(response, reverse('college_001:dashboard'))
        self.assertContains(self.client.get(reverse('college_001:dashboard')), 'Student Dashboard')

    def test_inactive_account_cannot_login(self):
        account = self.create_account(CollegeAccount.Role.ADMIN, 'email', 'inactive@college.edu')
        account.is_active = False
        account.save(using='college_001', update_fields=['is_active'])
        response = self.client.post(reverse('college_001:college_login'), {
            'identifier': 'inactive@college.edu',
            'password': 'StrongPass!2026',
        })
        self.assertContains(response, 'Invalid credentials')
        self.assertNotIn('college_001_account_id', self.client.session)

    def test_role_permission_denies_faculty_admin_page(self):
        self.create_account(CollegeAccount.Role.FACULTY, 'email', 'fac2@college.edu')
        self.client.post(reverse('college_001:college_login'), {
            'identifier': 'fac2@college.edu',
            'password': 'StrongPass!2026',
        })
        response = self.client.get(reverse('college_001:account_management'))
        self.assertEqual(response.status_code, 403)

    def test_logout_clears_college_session(self):
        self.create_account(CollegeAccount.Role.STUDENT, 'phone_number', '9876543211')
        self.client.post(reverse('college_001:college_login'), {
            'identifier': '9876543211',
            'password': 'StrongPass!2026',
        })
        response = self.client.get(reverse('college_001:college_logout'))
        self.assertRedirects(
            response,
            reverse('college_001:college_login'),
            target_status_code=302,
        )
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
            email='otheradmin@other.edu',
            is_active=True,
        )
        account.set_password('StrongPass!2026')
        account.save(using='college_001')
        response = self.client.post(reverse('college_001:college_login'), {
            'identifier': 'otheradmin@other.edu',
            'password': 'StrongPass!2026',
        })
        self.assertContains(response, 'Invalid credentials')

    def test_password_change_updates_college_local_password(self):
        account = self.create_account(
            CollegeAccount.Role.STUDENT, 'phone_number', '9876543212'
        )
        account.must_change_password = True
        account.save(using='college_001', update_fields=['must_change_password'])
        self.client.post(reverse('college_001:college_login'), {
            'identifier': '9876543212',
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
