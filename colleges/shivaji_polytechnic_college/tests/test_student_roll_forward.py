from datetime import date

from django.test import TestCase

from config.tenant_context import CollegeTenant, reset_current_tenant, set_current_tenant
from colleges.shivaji_polytechnic_college.models import (
    AcademicYear, College, CollegeAccount, CourseEnrollment, Department, Division,
    Program, ProgramClass, Semester, StudentProfile, StudentTermEnrollment, Subject,
)
from colleges.shivaji_polytechnic_college.services.academic import (
    attach_unassigned_division_students_to_semester,
    create_students,
    ensure_department_semesters,
    list_division_students,
    list_roll_forward_sources,
    normalize_division_name,
    roll_forward_students_to_semester,
)
from colleges.shivaji_polytechnic_college.services.auth_service import authenticate_college_account


class StudentRollForwardTests(TestCase):
    databases = {'default', 'college_001'}

    def setUp(self):
        self.token = set_current_tenant(
            CollegeTenant(college_id='001', slug='shivaji-polytechnic-college', database_alias='college_001')
        )
        self.college, _ = College.objects.get_or_create(
            college_id='001', defaults={'name': 'Shivaji Polytechnic College'}
        )
        self.dept = Department.objects.create(college=self.college, code='FY', name='First Year')
        self.year = AcademicYear.objects.create(
            college=self.college,
            name='2025-2026',
            starts_on=date(2025, 6, 1),
            ends_on=date(2026, 5, 31),
            is_current=True,
            is_active=True,
        )
        self.program = Program.objects.create(
            college=self.college, department=self.dept, code='BTECH-FY', name='First Year Engg'
        )
        self.pclass = ProgramClass.objects.create(
            college=self.college, program=self.program, name='FY', sequence=1
        )
        self.sem1 = Semester.objects.create(
            college=self.college, program_class=self.pclass, number=1, name='Semester 1', is_open=True, is_active=True
        )
        self.sem2 = Semester.objects.create(
            college=self.college, program_class=self.pclass, number=2, name='Semester 2', is_open=False, is_active=True
        )
        self.div_a = Division.objects.create(
            college=self.college, program_class=self.pclass, academic_year=self.year, name='Division A'
        )
        self.sub1 = Subject.objects.create(
            college=self.college, department=self.dept, program_class=self.pclass,
            semester=self.sem1, code='FY101', name='Maths I', credits=4, is_active=True,
        )
        self.sub2 = Subject.objects.create(
            college=self.college, department=self.dept, program_class=self.pclass,
            semester=self.sem2, code='FY201', name='Maths II', credits=4, is_active=True,
        )

    def tearDown(self):
        reset_current_tenant(self.token)
        super().tearDown()

    def test_roll_forward_preserves_login_password_and_history(self):
        rows = [
            {
                'enrollment_number': '2025FY001',
                'full_name': 'Aarav Kulkarni',
                'phone': '9820010001',
                'password': 'OriginalPass@1',
                'program_class_id': self.pclass.id,
                'academic_year_id': self.year.id,
                'semester_id': self.sem1.id,
                'division_id': self.div_a.id,
            },
            {
                'enrollment_number': '2025FY002',
                'full_name': 'Ananya Sharma',
                'phone': '9820010002',
                'password': 'OriginalPass@2',
                'program_class_id': self.pclass.id,
                'academic_year_id': self.year.id,
                'semester_id': self.sem1.id,
                'division_id': self.div_a.id,
            },
        ]
        create_students(rows, self.college, self.dept)
        orig_acc = CollegeAccount.objects.get(college=self.college, enrollment_number='2025FY001')
        orig_hash = orig_acc.password

        # Close Sem 1 & open Sem 2
        self.sem1.is_open = False
        self.sem1.save(update_fields=['is_open'])
        self.sem2.is_open = True
        self.sem2.save(update_fields=['is_open'])

        sources = list_roll_forward_sources(
            self.college, self.sem2, target_year=self.year, target_division=self.div_a, department=self.dept
        )
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]['student_count'], 2)

        # Roll forward Sem 1 -> Sem 2
        moved, skipped = roll_forward_students_to_semester(
            self.college, self.year, self.dept, self.sem1,
            self.year, self.dept, self.sem2,
            target_division=self.div_a, source_division=self.div_a,
        )
        self.assertEqual((moved, skipped), (2, 0))

        # Idempotent second run
        moved2, skipped2 = roll_forward_students_to_semester(
            self.college, self.year, self.dept, self.sem1,
            self.year, self.dept, self.sem2,
            target_division=self.div_a, source_division=self.div_a,
        )
        self.assertEqual((moved2, skipped2), (0, 2))

        # Exact same account & password hash preserved
        after_acc = CollegeAccount.objects.get(college=self.college, enrollment_number='2025FY001')
        self.assertEqual(after_acc.id, orig_acc.id)
        self.assertEqual(after_acc.password, orig_hash)

        # Both Sem 1 history and Sem 2 active enrollment exist
        profile = StudentProfile.objects.get(account=after_acc)
        self.assertEqual(profile.semester_id, self.sem2.id)
        self.assertTrue(
            StudentTermEnrollment.objects.filter(student_profile=profile, semester=self.sem1).exists()
        )
        self.assertTrue(
            StudentTermEnrollment.objects.filter(student_profile=profile, semester=self.sem2).exists()
        )
        self.assertTrue(
            CourseEnrollment.objects.filter(student_profile=profile, offering__subject=self.sub1).exists()
        )
        self.assertTrue(
            CourseEnrollment.objects.filter(student_profile=profile, offering__subject=self.sub2).exists()
        )

        # Student logs in cleanly with phone number and original password
        authed, err = authenticate_college_account(self.college, '9820010001', 'OriginalPass@1')
        self.assertIsNotNone(authed)
        self.assertIsNone(err)

    def test_closed_semester_student_login_does_not_mutate_profile(self):
        create_students(
            [{
                'enrollment_number': '2025FY099',
                'full_name': 'Locked Student',
                'phone': '9820010099',
                'password': 'LockedPass@1',
                'program_class_id': self.pclass.id,
                'academic_year_id': self.year.id,
                'semester_id': self.sem1.id,
                'division_id': self.div_a.id,
            }],
            self.college,
            self.dept,
        )
        self.sem1.is_open = False
        self.sem1.save(update_fields=['is_open'])
        self.sem2.is_open = True
        self.sem2.save(update_fields=['is_open'])

        authed, err = authenticate_college_account(self.college, '9820010099', 'LockedPass@1')
        self.assertIsNone(authed)
        self.assertIn('no active semester', err.lower())
        profile = StudentProfile.objects.get(account__enrollment_number='2025FY099')
        self.assertEqual(profile.semester_id, self.sem1.id)

    def test_division_upload_before_open_semester_and_auto_attach(self):
        self.assertEqual(normalize_division_name('a'), 'Division A')
        self.assertEqual(normalize_division_name('div b'), 'Division B')
        self.assertEqual(normalize_division_name('Division c'), 'Division C')

        # Brand-new branch department gets default Semesters 3..8 automatically
        entc = Department.objects.create(college=self.college, code='ENTC', name='Electronics')
        sems = ensure_department_semesters(self.college, entc)
        self.assertEqual(sorted(s.number for s in sems), [3, 4, 5, 6, 7, 8])

        # Close Sem 1 & upload directly to Division A (no active semester)
        self.sem1.is_open = False
        self.sem1.save(update_fields=['is_open'])
        create_students(
            [{
                'enrollment_number': '2025DIV001',
                'full_name': 'Pre Term Student',
                'phone': '9820020001',
                'password': 'DivPass@1',
                'program_class_id': self.pclass.id,
                'academic_year_id': self.year.id,
                'semester_id': None,
                'division_id': self.div_a.id,
            }],
            self.college,
            self.dept,
        )
        div_roster = list_division_students(self.college, self.dept, self.year, self.div_a)
        self.assertEqual(len(div_roster), 1)
        self.assertIsNone(div_roster[0].semester_id)
        self.assertEqual(CourseEnrollment.objects.filter(student_profile=div_roster[0]).count(), 0)

        # Opening Sem 1 auto-attaches waiting Division A students
        self.sem1.is_open = True
        self.sem1.save(update_fields=['is_open'])
        attached = attach_unassigned_division_students_to_semester(self.college, self.dept, self.sem1)
        self.assertEqual(attached, 1)

        div_roster[0].refresh_from_db()
        self.assertEqual(div_roster[0].semester_id, self.sem1.id)
        self.assertTrue(
            StudentTermEnrollment.objects.filter(student_profile=div_roster[0], semester=self.sem1).exists()
        )
        self.assertTrue(
            CourseEnrollment.objects.filter(student_profile=div_roster[0], offering__subject=self.sub1).exists()
        )
