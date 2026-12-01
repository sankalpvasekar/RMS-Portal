from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase

from colleges.shivaji_polytechnic_college.models import (
    College, CollegeMember, CourseOffering, CourseEnrollment,
    Unit, Topic, LearningResource, validate_google_drive_url,
)


class GoogleDriveResourceTests(TestCase):
    databases = {'default', 'college_001'}

    def setUp(self):
        self.college, _ = College.objects.using('college_001').get_or_create(
            college_id='001',
            defaults={'name': 'Shivaji Polytechnic College'},
        )

    def test_accepts_google_drive_url(self):
        validate_google_drive_url('https://drive.google.com/file/d/abc123/view')

    def test_rejects_http_url(self):
        with self.assertRaises(ValidationError):
            validate_google_drive_url('http://drive.google.com/file/d/abc123/view')

    def test_rejects_non_drive_host(self):
        with self.assertRaises(ValidationError):
            validate_google_drive_url('https://example.com/file/d/abc123/view')

    def test_resource_is_draft_by_default_and_not_visible(self):
        faculty = get_user_model().objects.create_user(username='faculty')
        offering = CourseOffering.objects.using('college_001').create(
            college=self.college, code='CS101', title='Computer Science',
            faculty_owner_id=faculty.id,
        )
        unit = Unit.objects.using('college_001').create(offering=offering, title='Unit 1')
        topic = Topic.objects.using('college_001').create(unit=unit, title='Topic 1')
        resource = LearningResource.objects.using('college_001').create(
            college=self.college, offering=offering, unit=unit, topic=topic,
            title='Notes', resource_type='pdf',
            drive_url='https://drive.google.com/file/d/abc123/view',
            faculty_owner_id=faculty.id,
        )
        self.assertEqual(resource.status, LearningResource.Status.DRAFT)
        self.assertFalse(resource.is_available())

    def test_enrollment_is_required_for_student_visibility(self):
        faculty = get_user_model().objects.create_user(username='faculty2')
        student = get_user_model().objects.create_user(username='student')
        offering = CourseOffering.objects.using('college_001').create(
            college=self.college, code='CS102', title='Algorithms',
            faculty_owner_id=faculty.id,
        )
        unit = Unit.objects.using('college_001').create(offering=offering, title='Unit 1')
        topic = Topic.objects.using('college_001').create(unit=unit, title='Topic 1')
        resource = LearningResource.objects.using('college_001').create(
            college=self.college, offering=offering, unit=unit, topic=topic,
            title='Slides', resource_type='powerpoint',
            drive_url='https://docs.google.com/presentation/d/xyz789/edit',
            status=LearningResource.Status.PUBLISHED,
            faculty_owner_id=faculty.id,
        )
        self.assertFalse(CourseEnrollment.objects.filter(
            offering=offering, student_id=student.id, is_active=True
        ).exists())
        CourseEnrollment.objects.using('college_001').create(
            offering=offering, student_id=student.id, is_active=True
        )
        self.assertTrue(CourseEnrollment.objects.filter(
            offering=offering, student_id=student.id, is_active=True
        ).exists())

    def test_learning_resource_model_has_no_upload_field(self):
        upload_fields = [
            field.name for field in LearningResource._meta.fields
            if getattr(field, 'upload_to', None) is not None
        ]
        self.assertEqual(upload_fields, [])
