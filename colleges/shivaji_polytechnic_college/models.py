from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from urllib.parse import parse_qs, urlparse
import re
from django.contrib.auth.hashers import check_password, make_password


def validate_google_drive_url(value):
    parsed = urlparse(value.strip())
    if parsed.scheme not in {'http', 'https'}:
        raise ValidationError('Please provide a valid web URL or Google Drive link (http or https).')
    if parsed.hostname in {'drive.google.com', 'docs.google.com'}:
        match = re.search(r'/d/(?:e/)?([^/]+)', parsed.path)
        file_id = match.group(1) if match else parse_qs(parsed.query).get('id', [None])[0]
        if not file_id:
            raise ValidationError('Enter a direct Google Drive file or folder sharing link.')


class College(models.Model):
    college_id = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=200)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.name


class Department(models.Model):
    college = models.ForeignKey(College, on_delete=models.CASCADE)
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=200)
    is_active = models.BooleanField(default=True)
    hod = models.ForeignKey(
        'CollegeAccount', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='headed_departments',
    )

    class Meta:
        unique_together = ('college', 'code')

    def __str__(self):
        return self.name


class CollegeAccount(models.Model):
    class Role(models.TextChoices):
        ADMIN = 'admin', 'College Admin'
        HOD = 'hod', 'HOD'
        FACULTY = 'faculty', 'Faculty'
        STUDENT = 'student', 'Student'

    college = models.ForeignKey(College, on_delete=models.CASCADE)
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT, null=True, blank=True
    )
    role = models.CharField(max_length=20, choices=Role.choices)
    full_name = models.CharField(max_length=200)
    username = models.CharField(max_length=150, blank=True)
    email = models.EmailField(blank=True)
    employee_id = models.CharField(max_length=100, blank=True)
    enrollment_number = models.CharField(max_length=100, blank=True)
    phone_number = models.CharField(max_length=30, blank=True)
    password = models.CharField(max_length=128)
    visible_password = models.CharField(max_length=128, blank=True, default='')
    is_active = models.BooleanField(default=True)
    must_change_password = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=('college', 'username'),
                condition=~models.Q(username=''),
                name='unique_college_account_username',
            ),
            models.UniqueConstraint(
                fields=('college', 'email'),
                condition=~models.Q(email=''),
                name='unique_college_account_email',
            ),
            models.UniqueConstraint(
                fields=('college', 'employee_id'),
                condition=~models.Q(employee_id=''),
                name='unique_college_account_employee_id',
            ),
            models.UniqueConstraint(
                fields=('college', 'enrollment_number'),
                condition=~models.Q(enrollment_number=''),
                name='unique_college_account_enrollment',
            ),
            models.UniqueConstraint(
                fields=('college', 'phone_number'),
                condition=~models.Q(phone_number=''),
                name='unique_college_account_phone',
            ),
        ]

    def set_password(self, raw_password):
        self.password = make_password(raw_password)

    def check_password(self, raw_password):
        return check_password(raw_password, self.password)


class StudentImportPreview(models.Model):
    college = models.ForeignKey(College, on_delete=models.CASCADE)
    created_by = models.ForeignKey(CollegeAccount, on_delete=models.CASCADE)
    rows = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        ordering = ('-created_at',)

    def is_expired(self):
        return self.expires_at <= timezone.now()


class AcademicYear(models.Model):
    college = models.ForeignKey(College, on_delete=models.CASCADE)
    name = models.CharField(max_length=20)
    starts_on = models.DateField()
    ends_on = models.DateField()
    is_current = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = ('college', 'name')
        ordering = ('-starts_on', '-id')
        constraints = [
            models.UniqueConstraint(
                fields=('college',), condition=models.Q(is_current=True),
                name='one_current_academic_year_per_college',
            ),
        ]

    def clean(self):
        if self.starts_on and self.ends_on and self.ends_on <= self.starts_on:
            raise ValidationError({'ends_on': 'Academic year end must be after its start.'})


class Program(models.Model):
    college = models.ForeignKey(College, on_delete=models.CASCADE)
    department = models.ForeignKey(Department, on_delete=models.PROTECT)
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=160)
    duration_years = models.PositiveSmallIntegerField(default=3)
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = ('college', 'code')


class ProgramClass(models.Model):
    college = models.ForeignKey(College, on_delete=models.CASCADE)
    program = models.ForeignKey(Program, on_delete=models.CASCADE)
    name = models.CharField(max_length=60)
    sequence = models.PositiveSmallIntegerField()

    class Meta:
        unique_together = ('program', 'sequence')
        ordering = ('sequence',)


class Semester(models.Model):
    college = models.ForeignKey(College, on_delete=models.CASCADE)
    program_class = models.ForeignKey(ProgramClass, on_delete=models.CASCADE)
    number = models.PositiveSmallIntegerField()
    name = models.CharField(max_length=60)
    starts_on = models.DateField(null=True, blank=True)
    ends_on = models.DateField(null=True, blank=True)
    is_open = models.BooleanField(default=False)
    closed_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = ('program_class', 'number')
        ordering = ('number',)


class Division(models.Model):
    college = models.ForeignKey(College, on_delete=models.CASCADE)
    program_class = models.ForeignKey(ProgramClass, on_delete=models.CASCADE)
    academic_year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT)
    name = models.CharField(max_length=30)
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = ('program_class', 'academic_year', 'name')


class Subject(models.Model):
    college = models.ForeignKey(College, on_delete=models.CASCADE)
    department = models.ForeignKey(Department, on_delete=models.PROTECT)
    program_class = models.ForeignKey(ProgramClass, on_delete=models.CASCADE)
    semester = models.ForeignKey(Semester, on_delete=models.CASCADE)
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=160)
    credits = models.PositiveSmallIntegerField(default=0)
    has_theory = models.BooleanField(default=True)
    has_practical = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = ('program_class', 'semester', 'code')


class StudentProfile(models.Model):
    account = models.OneToOneField(
        CollegeAccount, on_delete=models.CASCADE, related_name='student_profile'
    )
    department = models.ForeignKey(Department, on_delete=models.PROTECT)
    program_class = models.ForeignKey(ProgramClass, on_delete=models.PROTECT)
    semester = models.ForeignKey('Semester', null=True, blank=True, on_delete=models.PROTECT)
    academic_year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT)
    division = models.ForeignKey(Division, on_delete=models.PROTECT)
    date_of_birth = models.DateField(null=True, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class StudentTermEnrollment(models.Model):
    """Historical per-semester enrollment record preserved across promotions and closed terms."""
    college = models.ForeignKey(College, on_delete=models.CASCADE)
    student_profile = models.ForeignKey(
        StudentProfile, on_delete=models.CASCADE, related_name='term_enrollments'
    )
    department = models.ForeignKey(Department, on_delete=models.PROTECT)
    program_class = models.ForeignKey(ProgramClass, on_delete=models.PROTECT)
    academic_year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT)
    semester = models.ForeignKey('Semester', on_delete=models.PROTECT)
    division = models.ForeignKey(Division, null=True, blank=True, on_delete=models.SET_NULL)
    enrolled_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('student_profile', 'academic_year', 'semester')


class FacultyCourseAssignment(models.Model):
    offering = models.ForeignKey(
        'CourseOffering', on_delete=models.CASCADE, related_name='faculty_assignments'
    )
    faculty = models.ForeignKey(
        CollegeAccount, on_delete=models.PROTECT, related_name='course_assignments'
    )
    assigned_by = models.ForeignKey(
        CollegeAccount, on_delete=models.PROTECT, related_name='faculty_allocations_made'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('offering', 'faculty')


class CollegeMember(models.Model):
    class Role(models.TextChoices):
        ADMIN = 'admin', 'College Admin'
        HOD = 'hod', 'HOD'
        FACULTY = 'faculty', 'Faculty'
        STUDENT = 'student', 'Student'

    user_id = models.PositiveIntegerField(unique=True)
    college = models.ForeignKey(College, on_delete=models.CASCADE)
    role = models.CharField(max_length=20, choices=Role.choices)


class CourseOffering(models.Model):
    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        PUBLISHED = 'published', 'Published'
        SCHEDULED = 'scheduled', 'Scheduled'

    class CompletionRule(models.TextChoices):
        ALL_RESOURCES = 'all_resources', 'Complete all course resources'
        ALL_TOPICS = 'all_topics', 'Complete all course topics'

    college = models.ForeignKey(College, on_delete=models.CASCADE)
    code = models.CharField(max_length=30)
    title = models.CharField(max_length=200)
    faculty_owner_id = models.PositiveIntegerField()
    department = models.ForeignKey(
        Department, null=True, blank=True, on_delete=models.PROTECT
    )
    academic_year = models.ForeignKey(
        AcademicYear, null=True, blank=True, on_delete=models.PROTECT
    )
    program_class = models.ForeignKey(
        ProgramClass, null=True, blank=True, on_delete=models.PROTECT
    )
    semester = models.ForeignKey(
        Semester, null=True, blank=True, on_delete=models.PROTECT
    )
    subject = models.ForeignKey(Subject, null=True, blank=True, on_delete=models.PROTECT)
    description = models.TextField(blank=True)
    objectives = models.TextField(blank=True)
    completion_rule = models.CharField(
        max_length=20, choices=CompletionRule.choices,
        default=CompletionRule.ALL_RESOURCES,
    )
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    scheduled_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = ('college', 'code')

    def is_available(self, now=None):
        now = now or timezone.now()
        if not self.is_active or self.status == self.Status.DRAFT:
            return False
        if self.status == self.Status.SCHEDULED:
            return bool(self.scheduled_at and self.scheduled_at <= now)
        return True


class CourseEnrollment(models.Model):
    offering = models.ForeignKey(CourseOffering, on_delete=models.CASCADE)
    student_id = models.PositiveIntegerField()
    student_profile = models.ForeignKey(
        StudentProfile, null=True, blank=True, on_delete=models.CASCADE,
        related_name='course_enrollments',
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=('offering', 'student_profile'),
                condition=models.Q(student_profile__isnull=False),
                name='unique_offering_student_profile',
            ),
            models.UniqueConstraint(
                fields=('offering', 'student_id'),
                condition=models.Q(student_profile__isnull=True),
                name='unique_legacy_offering_student',
            ),
        ]


class Unit(models.Model):
    class Type(models.TextChoices):
        UNIT = 'unit', 'Unit'
        WEEK = 'week', 'Week'
        CUSTOM = 'custom', 'Custom'

    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        PUBLISHED = 'published', 'Published'
        SCHEDULED = 'scheduled', 'Scheduled'

    offering = models.ForeignKey(CourseOffering, on_delete=models.CASCADE)
    title = models.CharField(max_length=200)
    sequence = models.PositiveIntegerField(default=1)
    section_type = models.CharField(max_length=12, choices=Type.choices, default=Type.UNIT)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    scheduled_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ('sequence',)

    def is_available(self, now=None):
        now = now or timezone.now()
        if self.status == self.Status.DRAFT:
            return False
        if self.status == self.Status.SCHEDULED:
            return bool(self.scheduled_at and self.scheduled_at <= now)
        return True


class Topic(models.Model):
    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        PUBLISHED = 'published', 'Published'
        SCHEDULED = 'scheduled', 'Scheduled'

    unit = models.ForeignKey(Unit, on_delete=models.CASCADE)
    title = models.CharField(max_length=200)
    sequence = models.PositiveIntegerField(default=1)
    content = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    scheduled_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ('sequence',)

    def is_available(self, now=None):
        now = now or timezone.now()
        if self.status == self.Status.DRAFT:
            return False
        if self.status == self.Status.SCHEDULED:
            return bool(self.scheduled_at and self.scheduled_at <= now)
        return True


class TopicProgress(models.Model):
    topic = models.ForeignKey(Topic, on_delete=models.CASCADE)
    student = models.ForeignKey(StudentProfile, on_delete=models.CASCADE)
    completed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('topic', 'student')


class LearningResource(models.Model):
    class Type(models.TextChoices):
        PDF = 'pdf', 'PDF document'
        WORD = 'word', 'Microsoft Word'
        POWERPOINT = 'powerpoint', 'PowerPoint'
        EXCEL = 'excel', 'Excel'
        VIDEO = 'video', 'Video'
        IMAGE = 'image', 'Image'
        ZIP = 'zip', 'ZIP archive'
        OTHER = 'other', 'Other'

    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        PUBLISHED = 'published', 'Published'
        SCHEDULED = 'scheduled', 'Scheduled'

    college = models.ForeignKey(College, on_delete=models.CASCADE)
    offering = models.ForeignKey(CourseOffering, on_delete=models.CASCADE)
    unit = models.ForeignKey(Unit, on_delete=models.CASCADE)
    topic = models.ForeignKey(Topic, on_delete=models.CASCADE)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    resource_type = models.CharField(max_length=20, choices=Type.choices)
    drive_url = models.URLField(max_length=2000, validators=[validate_google_drive_url])
    drive_file_id = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    availability_start = models.DateTimeField(null=True, blank=True)
    availability_end = models.DateTimeField(null=True, blank=True)
    faculty_owner_id = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def is_available(self, now=None):
        if self.status == self.Status.DRAFT:
            return False
        now = now or timezone.now()
        if self.status == self.Status.SCHEDULED:
            if not self.availability_start or self.availability_start > now:
                return False
        return (not self.availability_start or self.availability_start <= now) and (
            not self.availability_end or now <= self.availability_end
        )

    def get_preview_url(self):
        if 'drive.google.com' in self.drive_url or 'docs.google.com' in self.drive_url:
            match = re.search(r'/d/(?:e/)?([^/]+)', urlparse(self.drive_url).path)
            file_id = match.group(1) if match else parse_qs(urlparse(self.drive_url).query).get('id', [None])[0]
            return f'https://drive.google.com/file/d/{file_id}/preview' if file_id else self.drive_url
        return self.drive_url


class LearningBookmark(models.Model):
    resource = models.ForeignKey(LearningResource, on_delete=models.CASCADE)
    student_id = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('resource', 'student_id')


class LearningNote(models.Model):
    resource = models.ForeignKey(LearningResource, on_delete=models.CASCADE)
    student_id = models.PositiveIntegerField()
    note = models.TextField()
    updated_at = models.DateTimeField(auto_now=True)


class LearningProgress(models.Model):
    resource = models.ForeignKey(LearningResource, on_delete=models.CASCADE)
    student_id = models.PositiveIntegerField()
    completed = models.BooleanField(default=False)
    opened_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ('resource', 'student_id')


from .quizzes.models import (  # noqa: E402,F401
    AttemptAnswer, AttemptQuestion, QuestionBankQuestion, QuestionOption,
    QuestionVersion, Quiz, QuizAttempt, QuizExtension, QuizMonitoringEvent,
    QuizNotification, QuizPublicationEvent, QuizQuestion, QuizResult,
    QuizRetakeGrant,
)

from .assignments.models import (  # noqa: E402,F401
    Assignment, AssignmentGroup, AssignmentMembership, AssignmentSubmission,
    AssignmentVersion, AssignmentFile, AssignmentExtension, AssignmentResubmission,
    AssignmentEvaluation, AssignmentPublication, AssignmentResult, AssignmentCompletion,
    AssignmentDiscussion, AssignmentNotification,
)

from .gradebook.models import GradebookPolicy, GradePolicyAudit, GradeCalculationAudit
from .attendance.models import (
    AttendancePolicy, AttendancePolicyAudit, AttendanceSession, AttendanceRecord, AttendanceAudit,
)
from .live_classes.models import LiveClass, LiveClassAudit, LiveClassVisit, LiveClassNotification

from .workspace.models import StudyGoal, StudentTask, StudentCourseNote, StudentActivityLog
from .certificates.models import (
    CertificateTemplate, CourseCertificateRule, IssuedCertificate, CertificateAudit,
    AchievementBadge, StudentBadge,
)
from .notifications.models import UnifiedNotification, NotificationPreference
from .communication.models import (
    Announcement, AnnouncementReadReceipt, AcademicQueryThread, AcademicQueryMessage,
)
