from datetime import date
from io import BytesIO

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook

from colleges.shivaji_polytechnic_college.forms.academic import AcademicYearForm
from colleges.shivaji_polytechnic_college.models import (
    AcademicYear, College, CollegeAccount, CourseEnrollment, CourseOffering,
    Department, Division, FacultyCourseAssignment, LearningResource, Program,
    ProgramClass, Semester, StudentProfile, Subject, Topic, Unit,
)
from colleges.shivaji_polytechnic_college.services.academic import parse_student_workbook


class AcademicWorkflowTests(TestCase):
    databases = {'default', 'college_001'}

    def setUp(self):
        self.college, _ = College.objects.using('college_001').get_or_create(
            college_id='001', defaults={'name': 'Shivaji Polytechnic College'}
        )
        self.department = Department.objects.using('college_001').create(
            college=self.college, code='CSE', name='Computer Science'
        )
        self.year = AcademicYear.objects.using('college_001').create(
            college=self.college, name='2026-27',
            starts_on=date(2026, 6, 1), ends_on=date(2027, 5, 31),
        )
        self.program = Program.objects.using('college_001').create(
            college=self.college, department=self.department,
            code='DCS', name='Diploma in Computer Science',
        )
        self.program_class = ProgramClass.objects.using('college_001').create(
            college=self.college, program=self.program, name='FY', sequence=1,
        )
        self.semester = Semester.objects.using('college_001').create(
            college=self.college, program_class=self.program_class,
            number=1, name='Semester 1',
        )
        self.division = Division.objects.using('college_001').create(
            college=self.college, program_class=self.program_class,
            academic_year=self.year, name='A',
        )
        self.subject = Subject.objects.using('college_001').create(
            college=self.college, department=self.department,
            program_class=self.program_class, semester=self.semester,
            code='CS101', name='Programming',
        )
        self.hod = self.make_account('hod', 'EMP-HOD', 'hod')
        self.department.hod = self.hod
        self.department.save(using='college_001', update_fields=['hod'])
        self.faculty = self.make_account('faculty', 'EMP-FAC', 'faculty')
        self.student = self.make_account('student', 'ENR-001', 'student')
        self.profile = StudentProfile.objects.using('college_001').create(
            account=self.student, department=self.department,
            program_class=self.program_class, academic_year=self.year,
            division=self.division,
        )
        self.offering = CourseOffering.objects.using('college_001').create(
            college=self.college, code='CS101-26', title='Programming I',
            faculty_owner_id=self.faculty.id, department=self.department,
            academic_year=self.year, program_class=self.program_class,
            semester=self.semester, subject=self.subject, status='published',
        )
        FacultyCourseAssignment.objects.using('college_001').create(
            offering=self.offering, faculty=self.faculty, assigned_by=self.hod,
        )
        self.enrollment = CourseEnrollment.objects.using('college_001').create(
            offering=self.offering, student_profile=self.profile, student_id=self.student.id,
        )
        self.unit = Unit.objects.using('college_001').create(
            offering=self.offering, title='Unit 1', status='published',
        )
        self.topic = Topic.objects.using('college_001').create(
            unit=self.unit, title='Introduction', status='published',
        )
        self.resource = LearningResource.objects.using('college_001').create(
            college=self.college, offering=self.offering, unit=self.unit,
            topic=self.topic, title='Lecture notes', resource_type='pdf',
            drive_url='https://drive.google.com/file/d/file-abc/view',
            status='published', faculty_owner_id=self.faculty.id,
        )

    def make_account(self, role, identifier, name):
        account = CollegeAccount(
            college=self.college, department=self.department,
            role=role, full_name=name,
            employee_id=identifier if role in ('hod', 'faculty') else '',
            enrollment_number=identifier if role == 'student' else '',
            username=identifier if role == 'admin' else '',
        )
        account.set_password('StrongPass!2026')
        account.save(using='college_001')
        return account

    def use_account(self, account):
        session = self.client.session
        session['college_001_account_id'] = account.id
        session['college_001_role'] = account.role
        session.save()

    def test_academic_year_rejects_reversed_dates(self):
        form = AcademicYearForm({
            'name': '2027-28', 'starts_on': '2027-06-01', 'ends_on': '2027-05-01',
            'is_current': False, 'is_active': True,
        }, college=self.college)
        self.assertFalse(form.is_valid())
        self.assertIn('ends_on', form.errors)

    def test_college_admin_academic_management_page_renders(self):
        admin = CollegeAccount(
            college=self.college, role=CollegeAccount.Role.ADMIN,
            full_name='College Admin', username='college-admin',
        )
        admin.set_password('StrongPass!2026')
        admin.save(using='college_001')
        self.use_account(admin)
        response = self.client.get(reverse('college_001:admin_academics'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Academic Management')

    def test_hod_can_only_open_assigned_department(self):
        other_department = Department.objects.using('college_001').create(
            college=self.college, code='CIV', name='Civil Engineering'
        )
        other_hod = self.make_account('hod', 'EMP-OTHER-HOD', 'other-hod')
        other_hod.department = other_department
        other_hod.save(using='college_001', update_fields=['department'])
        self.use_account(other_hod)
        response = self.client.get(reverse('college_001:hod_academics'))
        self.assertEqual(response.status_code, 403)

    def test_student_has_persistent_identity_and_course_enrollment_fk(self):
        self.assertEqual(self.profile.account_id, self.student.id)
        self.assertEqual(self.enrollment.student_profile_id, self.profile.id)
        self.assertEqual(self.student.student_profile, self.profile)

    def test_faculty_can_open_assigned_course_builder(self):
        self.use_account(self.faculty)
        response = self.client.get(reverse(
            'college_001:course_builder', args=(self.offering.id,)
        ))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Programming I')

    def test_faculty_can_reorder_and_archive_topics_without_deleting_resources(self):
        second = Topic.objects.using('college_001').create(
            unit=self.unit, title='Second topic', sequence=2, status='published',
        )
        self.use_account(self.faculty)
        url = reverse('college_001:course_builder', args=(self.offering.id,))
        self.client.post(url, {
            'action': 'move_topic', 'topic_id': second.id, 'direction': 'up',
        })
        self.topic.refresh_from_db(using='college_001')
        second.refresh_from_db(using='college_001')
        self.assertEqual(second.sequence, 1)
        self.assertEqual(self.topic.sequence, 2)
        self.client.post(url, {'action': 'delete_topic', 'topic_id': self.topic.id})
        self.topic.refresh_from_db(using='college_001')
        self.resource.refresh_from_db(using='college_001')
        self.assertFalse(self.topic.is_active)
        self.assertTrue(LearningResource.objects.using('college_001').filter(
            id=self.resource.id
        ).exists())

    def test_unassigned_faculty_cannot_open_another_course_builder(self):
        other = self.make_account('faculty', 'EMP-OTHER', 'other-faculty')
        self.use_account(other)
        response = self.client.get(reverse(
            'college_001:course_builder', args=(self.offering.id,)
        ))
        self.assertEqual(response.status_code, 403)

    def test_student_course_view_requires_active_enrollment(self):
        self.use_account(self.student)
        response = self.client.get(reverse(
            'college_001:student_course', args=(self.offering.id,)
        ))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Lecture notes')
        self.enrollment.is_active = False
        self.enrollment.save(using='college_001', update_fields=['is_active'])
        response = self.client.get(reverse(
            'college_001:student_course', args=(self.offering.id,)
        ))
        self.assertEqual(response.status_code, 404)

    def test_student_cannot_read_other_college_course(self):
        other_college = College.objects.using('college_001').create(
            college_id='002', name='Other College'
        )
        other_department = Department.objects.using('college_001').create(
            college=other_college, code='CSE', name='Other CSE'
        )
        other_course = CourseOffering.objects.using('college_001').create(
            college=other_college, department=other_department,
            code='OTH101', title='Other College Course', faculty_owner_id=1000,
        )
        self.use_account(self.student)
        response = self.client.get(reverse(
            'college_001:student_course', args=(other_course.id,)
        ))
        self.assertEqual(response.status_code, 404)

    def test_student_viewer_rejects_resource_without_enrollment(self):
        outsider = self.make_account('student', 'ENR-OUT', 'outsider')
        StudentProfile.objects.using('college_001').create(
            account=outsider, department=self.department, program_class=self.program_class,
            academic_year=self.year, division=self.division,
        )
        self.use_account(outsider)
        response = self.client.get(reverse(
            'college_001:learning_viewer', args=(self.resource.id,)
        ))
        self.assertEqual(response.status_code, 403)

    def test_enrolled_student_can_view_bookmark_note_and_explicitly_complete_resource(self):
        self.use_account(self.student)
        url = reverse('college_001:learning_viewer', args=(self.resource.id,))
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['progress'].completed)
        self.client.post(url, {'action': 'bookmark'})
        self.client.post(url, {'action': 'note', 'note': 'Review chapter one'})
        response = self.client.get(url)
        self.assertContains(response, 'Review chapter one')
        self.assertContains(response, 'Google Drive')
        self.client.post(url, {'action': 'complete'})
        response = self.client.get(url)
        self.assertTrue(response.context['progress'].completed)

    def test_scheduled_resource_is_hidden_until_availability_start(self):
        from django.utils import timezone
        from datetime import timedelta

        self.resource.status = LearningResource.Status.SCHEDULED
        self.resource.availability_start = timezone.now() + timedelta(days=2)
        self.resource.save(using='college_001', update_fields=['status', 'availability_start'])
        self.use_account(self.student)
        response = self.client.get(reverse(
            'college_001:student_course', args=(self.offering.id,)
        ))
        self.assertNotContains(response, 'Lecture notes')

    def test_hod_registration_creates_account_profile_and_enrollment_identity(self):
        self.use_account(self.hod)
        response = self.client.post(reverse('college_001:hod_academics'), {
            'action': 'register_student',
            'enrollment_number': 'ENR-NEW',
            'full_name': 'New Student',
            'email': 'new-student@example.com',
            'program_class': self.program_class.id,
            'academic_year': self.year.id,
            'division': self.division.id,
            'phone': '123',
            'temporary_password': 'StrongNew!2026',
        })
        self.assertEqual(response.status_code, 302)
        account = CollegeAccount.objects.using('college_001').get(enrollment_number='ENR-NEW')
        profile = StudentProfile.objects.using('college_001').get(account=account)
        self.assertTrue(CourseEnrollment.objects.using('college_001').filter(
            student_profile=profile, offering=self.offering, is_active=True
        ).exists())
        self.assertTrue(account.must_change_password)

    def test_hod_course_creation_allocates_faculty_and_enrolls_matching_students(self):
        self.use_account(self.hod)
        response = self.client.post(reverse('college_001:hod_academics'), {
            'action': 'create_course',
            'code': 'CS102-26',
            'title': 'Data Structures',
            'department': self.department.id,
            'academic_year': self.year.id,
            'program_class': self.program_class.id,
            'semester': self.semester.id,
            'subject': self.subject.id,
            'description': 'Core course',
            'objectives': 'Learn core structures',
            'completion_rule': 'all_resources',
            'status': 'published',
            'faculty': [self.faculty.id],
        })
        self.assertEqual(response.status_code, 302)
        offering = CourseOffering.objects.using('college_001').get(code='CS102-26')
        self.assertTrue(FacultyCourseAssignment.objects.using('college_001').filter(
            offering=offering, faculty=self.faculty, assigned_by=self.hod
        ).exists())
        self.assertTrue(CourseEnrollment.objects.using('college_001').filter(
            offering=offering, student_profile=self.profile
        ).exists())

    def test_topic_completion_is_explicit_and_scoped_to_enrolled_student(self):
        self.offering.completion_rule = CourseOffering.CompletionRule.ALL_TOPICS
        self.offering.save(using='college_001', update_fields=['completion_rule'])
        self.use_account(self.student)
        response = self.client.post(
            reverse('college_001:student_course', args=(self.offering.id,)),
            {'action': 'complete_topic', 'topic_id': self.topic.id},
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.topic.topicprogress_set.filter(student=self.profile).exists())

    def test_excel_preview_validates_rows_before_creating_accounts(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.append(['enrollment_number', 'full_name', 'program_class', 'academic_year', 'division'])
        sheet.append(['ENR-XLSX', 'Excel Student', 'FY', '2026-27', 'A'])
        output = BytesIO()
        workbook.save(output)
        uploaded = SimpleUploadedFile(
            'students.xlsx', output.getvalue(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        rows, errors = parse_student_workbook(uploaded, self.college, self.department)
        self.assertEqual(errors, [])
        self.assertEqual(rows[0]['enrollment_number'], 'ENR-XLSX')
        self.assertFalse(CollegeAccount.objects.using('college_001').filter(
            enrollment_number='ENR-XLSX'
        ).exists())

    def test_excel_import_confirmation_uses_college_local_expiring_preview(self):
        from colleges.shivaji_polytechnic_college.models import StudentImportPreview

        workbook = Workbook()
        sheet = workbook.active
        sheet.append(['enrollment_number', 'full_name', 'program_class', 'academic_year', 'division'])
        sheet.append(['ENR-IMPORT', 'Imported Student', 'FY', '2026-27', 'A'])
        output = BytesIO()
        workbook.save(output)
        upload = SimpleUploadedFile(
            'students.xlsx', output.getvalue(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        self.use_account(self.hod)
        preview = self.client.post(reverse('college_001:hod_academics'), {
            'action': 'preview_import', 'student_file': upload,
        })
        self.assertEqual(preview.status_code, 200)
        batch = StudentImportPreview.objects.using('college_001').get(created_by=self.hod)
        self.assertEqual(batch.rows[0]['enrollment_number'], 'ENR-IMPORT')
        confirmation = self.client.post(reverse('college_001:hod_academics'), {
            'action': 'confirm_import', 'batch_id': batch.id,
            'temporary_password': 'StrongImport!2026',
        })
        self.assertEqual(confirmation.status_code, 302)
        self.assertFalse(StudentImportPreview.objects.using('college_001').filter(id=batch.id).exists())
        account = CollegeAccount.objects.using('college_001').get(enrollment_number='ENR-IMPORT')
        profile = StudentProfile.objects.using('college_001').get(account=account)
        self.assertTrue(CourseEnrollment.objects.using('college_001').filter(
            student_profile=profile, offering=self.offering
        ).exists())
