from datetime import date

from django.test import TestCase
from django.urls import reverse

from colleges.shivaji_polytechnic_college.models import (
    AcademicYear, College, CollegeAccount, Department, Division, Semester, StudentProfile,
)
from colleges.shivaji_polytechnic_college.permissions import (
    COLLEGE_ROLE_KEY, COLLEGE_SESSION_KEY,
)
from colleges.shivaji_polytechnic_college.services.academic import (
    create_students, ensure_department_semesters,
)


class AdminActiveSemestersTests(TestCase):
    databases = {'default', 'college_001'}

    def setUp(self):
        self.college, _ = College.objects.using('college_001').get_or_create(
            college_id='001', defaults={'name': 'Shivaji Polytechnic College'}
        )
        self.year = AcademicYear.objects.using('college_001').create(
            college=self.college,
            name='2025-2029',
            starts_on=date(2025, 6, 1),
            ends_on=date(2029, 5, 31),
            is_current=True,
            is_active=True,
        )
        self.fy = Department.objects.using('college_001').create(college=self.college, code='FY', name='First Year')
        self.cse = Department.objects.using('college_001').create(college=self.college, code='CSE', name='Computer Science')
        self.entc = Department.objects.using('college_001').create(college=self.college, code='ENTC', name='Electronics')

        ensure_department_semesters(self.college, self.fy)
        ensure_department_semesters(self.college, self.cse)
        ensure_department_semesters(self.college, self.entc)

        self.admin = CollegeAccount(
            college=self.college, role=CollegeAccount.Role.ADMIN,
            full_name='College Admin', username='admin_test', is_active=True,
        )
        self.admin.set_password('AdminPass!123')
        self.admin.save(using='college_001')

        self.hod = CollegeAccount(
            college=self.college, department=self.cse, role=CollegeAccount.Role.HOD,
            full_name='CSE HOD', username='hod_test', is_active=True,
        )
        self.hod.set_password('HodPass!123')
        self.hod.save(using='college_001')
        self.cse.hod = self.hod
        self.cse.save(using='college_001', update_fields=['hod'])

    def _login(self, account):
        session = self.client.session
        session[COLLEGE_SESSION_KEY] = account.id
        session[COLLEGE_ROLE_KEY] = account.role
        session['college_tenant_id'] = '001'
        session.save()

    def test_hod_cannot_access_active_semesters_or_toggle_semester(self):
        self._login(self.hod)
        sem3 = Semester.objects.using('college_001').get(
            college=self.college, program_class__program__department=self.cse, number=3
        )
        resp_page = self.client.get(reverse('college_001:admin_active_semesters'))
        self.assertEqual(resp_page.status_code, 403)

        resp_toggle = self.client.post(reverse('college_001:toggle_semester_status', args=[sem3.id]))
        self.assertEqual(resp_toggle.status_code, 403)
        sem3.refresh_from_db(using='college_001')
        self.assertFalse(sem3.is_open)

        hod_page = self.client.get(reverse('college_001:hod_academics'))
        self.assertEqual(hod_page.status_code, 200)
        self.assertNotContains(hod_page, 'toggle_semester_status')

    def test_admin_toggle_is_scoped_to_class_and_bulk_modes_work(self):
        self._login(self.admin)

        # Render Active Semesters control page cleanly
        page = self.client.get(reverse('college_001:admin_active_semesters'))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'Select Single Active Semester')

        cse_s3 = Semester.objects.using('college_001').get(
            college=self.college, program_class__program__department=self.cse, number=3
        )
        cse_s4 = Semester.objects.using('college_001').get(
            college=self.college, program_class__program__department=self.cse, number=4
        )
        entc_s3 = Semester.objects.using('college_001').get(
            college=self.college, program_class__program__department=self.entc, number=3
        )
        fy_s1 = Semester.objects.using('college_001').get(
            college=self.college, program_class__program__department=self.fy, number=1
        )
        fy_s2 = Semester.objects.using('college_001').get(
            college=self.college, program_class__program__department=self.fy, number=2
        )
        div_a = Division.objects.using('college_001').create(
            college=self.college, program_class=fy_s1.program_class, academic_year=self.year, name='Division A'
        )
        create_students(
            [{
                'enrollment_number': '2025WAIT01',
                'full_name': 'Waiting Student',
                'phone': '9820030001',
                'password': 'WaitPass@1',
                'program_class_id': fy_s1.program_class_id,
                'academic_year_id': self.year.id,
                'semester_id': None,
                'division_id': div_a.id,
            }],
            self.college,
            self.fy,
        )

        # Activate Sem 1 -> ONLY FY Sem 1 is open; waiting student auto-attaches; all others closed
        self.client.post(
            reverse('college_001:admin_active_semesters'),
            {'mode': 'set_single_global', 'semester_number': 1, 'year_id': self.year.id},
        )
        fy_s1.refresh_from_db(using='college_001')
        fy_s2.refresh_from_db(using='college_001')
        cse_s3.refresh_from_db(using='college_001')
        self.assertTrue(fy_s1.is_open)
        self.assertFalse(fy_s2.is_open)
        self.assertFalse(cse_s3.is_open)
        waiting = StudentProfile.objects.using('college_001').get(account__enrollment_number='2025WAIT01')
        self.assertEqual(waiting.semester_id, fy_s1.id)

        # Activate Sem 3 -> opens Sem 3 across CSE & ENTC AND closes FY Sem 1 automatically
        self.client.post(
            reverse('college_001:admin_active_semesters'),
            {'mode': 'set_single_global', 'semester_number': 3, 'year_id': self.year.id},
        )
        fy_s1.refresh_from_db(using='college_001')
        cse_s3.refresh_from_db(using='college_001')
        cse_s4.refresh_from_db(using='college_001')
        entc_s3.refresh_from_db(using='college_001')
        self.assertFalse(fy_s1.is_open)
        self.assertTrue(cse_s3.is_open)
        self.assertTrue(entc_s3.is_open)
        self.assertFalse(cse_s4.is_open)

        # Close all
        self.client.post(reverse('college_001:admin_active_semesters'), {'mode': 'close_all', 'year_id': self.year.id})
        self.assertEqual(
            Semester.objects.using('college_001').filter(college=self.college, is_open=True).count(), 0
        )

    def test_closed_batch_blocks_bulk_activation(self):
        self._login(self.admin)
        self.client.post(reverse('college_001:admin_active_semesters'), {'mode': 'odd', 'year_id': self.year.id})
        self.assertGreater(
            Semester.objects.using('college_001').filter(college=self.college, is_open=True).count(), 0
        )
        # Closing the only active year automatically closes all active semesters
        self.client.post(reverse('college_001:toggle_academic_year_status', args=[self.year.id]))
        self.assertEqual(
            Semester.objects.using('college_001').filter(college=self.college, is_open=True).count(), 0
        )
        self.client.post(reverse('college_001:admin_active_semesters'), {'mode': 'odd', 'year_id': self.year.id})
        self.assertEqual(
            Semester.objects.using('college_001').filter(college=self.college, is_open=True).count(), 0
        )
