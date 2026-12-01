import uuid
import os
from pathlib import Path
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.storage import FileSystemStorage
from django.db import models
from django.utils import timezone
from ..models import College, CollegeAccount, CourseOffering, Unit, Topic, StudentProfile, Division, validate_google_drive_url
from ..quizzes.models import ImmutableRecordManager


class PrivateSubmissionStorage(FileSystemStorage):
    @property
    def base_location(self):
        return getattr(settings, 'ASSIGNMENT_PRIVATE_ROOT', settings.BASE_DIR / 'colleges' / 'shivaji_polytechnic_college' / 'private_submissions')

    @property
    def location(self):
        return os.path.abspath(self.base_location)

    def url(self, name):
        raise ValueError('Private submissions have no public URL. Use the authorized download view.')


def private_storage():
    return PrivateSubmissionStorage()


def private_path(instance, filename):
    return f'{instance.version.submission.assignment_id}/{uuid.uuid4().hex}{Path(filename).suffix.lower()}'


class Assignment(models.Model):
    college = models.ForeignKey(College, on_delete=models.PROTECT)
    owner = models.ForeignKey(CollegeAccount, on_delete=models.PROTECT)
    offering = models.ForeignKey(CourseOffering, on_delete=models.PROTECT)
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT)
    topic = models.ForeignKey(Topic, on_delete=models.PROTECT)
    title = models.CharField(max_length=200)
    instructions_url = models.URLField(max_length=2000, validators=[validate_google_drive_url])
    reference_urls = models.JSONField(default=list, blank=True)
    maximum_marks = models.DecimalField(max_digits=9, decimal_places=2)
    deadline = models.DateTimeField()
    status = models.CharField(max_length=12, choices=[(s,s.title()) for s in ('draft','scheduled','published','archived')], default='draft')
    scheduled_at = models.DateTimeField(null=True, blank=True)
    submission_type = models.CharField(max_length=8, choices=[('file','File'),('text','Online text'),('both','Both')], default='text')
    permitted_extensions = models.JSONField(default=list, blank=True)
    max_file_bytes = models.PositiveIntegerField(default=10485760)
    max_files = models.PositiveSmallIntegerField(default=3)
    group_mode = models.CharField(max_length=12, choices=[('individual','Individual'),('faculty','Faculty groups'),('self','Self selection')], default='individual')
    min_group_size = models.PositiveSmallIntegerField(default=1)
    max_group_size = models.PositiveSmallIntegerField(default=5)
    membership_locked = models.BooleanField(default=False)
    individual_grading = models.BooleanField(default=False)
    resubmission_limit = models.SmallIntegerField(choices=[(0,'None'),(1,'1'),(2,'2'),(3,'3'),(-1,'Unlimited')], default=0)
    discussion_mode = models.CharField(max_length=8, choices=[('disabled','Disabled'),('private','Private Q&A'),('class','Class discussion')], default='disabled')
    completion_rule = models.CharField(max_length=10, choices=[('submission','Final submission'),('result','Result published')], default='submission')
    criteria = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def available(self):
        return self.offering.is_available() and self.unit.is_active and self.unit.is_available() and self.topic.is_active and self.topic.is_available() and (self.status == 'published' or (self.status == 'scheduled' and self.scheduled_at and self.scheduled_at <= timezone.now()))

    def clean(self):
        if self.offering_id and (self.offering.college_id != self.college_id or self.owner.college_id != self.college_id):
            raise ValidationError('College mismatch.')
        if self.unit_id and self.unit.offering_id != self.offering_id:
            raise ValidationError('Unit must belong to the course.')
        if self.topic_id and self.topic.unit_id != self.unit_id:
            raise ValidationError('Topic must belong to the unit.')
        from decimal import Decimal, InvalidOperation
        try:
            maximum = Decimal(str(self.maximum_marks))
            if not maximum.is_finite() or maximum <= 0:
                raise ValueError()
        except (ValueError, InvalidOperation):
            raise ValidationError('Maximum marks must be finite and positive.')
        if not 1 <= self.min_group_size <= self.max_group_size:
            raise ValidationError('Invalid group size range.')
        if self.status == 'scheduled' and (not self.scheduled_at or self.scheduled_at >= self.deadline):
            raise ValidationError('Schedule must precede the deadline.')
        if self.resubmission_limit not in (-1,0,1,2,3):
            raise ValidationError('Invalid resubmission limit.')
        if not self.max_files or not self.max_file_bytes or self.max_file_bytes > 52428800 or self.max_files > 20:
            raise ValidationError('Use 1?20 files of at most 50 MB each.')
        safe = {'pdf','docx','txt','png','jpg','jpeg','csv','xlsx','pptx','zip'}
        if not isinstance(self.permitted_extensions, list) or any(not isinstance(x,str) or x not in safe for x in self.permitted_extensions):
            raise ValidationError('Unsupported file extension.')
        if self.submission_type != 'text' and not self.permitted_extensions:
            raise ValidationError('Specify permitted file extensions.')
        if not isinstance(self.reference_urls, list):
            raise ValidationError('Reference links must be a list.')
        for url in self.reference_urls:
            if not isinstance(url,str):
                raise ValidationError('Reference links must be URLs.')
            validate_google_drive_url(url)
        from decimal import Decimal, InvalidOperation
        try:
            names = [c['name'] for c in self.criteria]
            points = [Decimal(str(c['maximum'])) for c in self.criteria]
            if len(set(names)) != len(names) or any(not n for n in names) or any(not x.is_finite() or x <= 0 for x in points) or (points and sum(points) != self.maximum_marks):
                raise ValueError()
        except (KeyError, TypeError, ValueError, InvalidOperation):
            raise ValidationError('Criteria need unique names and positive maxima totaling maximum marks.')


class AssignmentGroup(models.Model):
    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE, related_name='groups')
    name = models.CharField(max_length=100)
    class Meta:
        unique_together = ('assignment','name')


class AssignmentMembership(models.Model):
    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE)
    group = models.ForeignKey(AssignmentGroup, on_delete=models.CASCADE, related_name='memberships')
    student = models.ForeignKey(StudentProfile, on_delete=models.PROTECT)
    class Meta:
        unique_together = ('assignment','student')


class AssignmentSubmission(models.Model):
    assignment = models.ForeignKey(Assignment, on_delete=models.PROTECT, related_name='submissions')
    student = models.ForeignKey(StudentProfile, null=True, blank=True, on_delete=models.PROTECT)
    group = models.ForeignKey(AssignmentGroup, null=True, blank=True, on_delete=models.PROTECT)
    draft_text = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        constraints = [
            models.CheckConstraint(condition=(models.Q(student__isnull=False,group__isnull=True)|models.Q(student__isnull=True,group__isnull=False)), name='assignment_submission_owner'),
            models.UniqueConstraint(fields=['assignment','student'],condition=models.Q(student__isnull=False),name='assignment_student_submission'),
            models.UniqueConstraint(fields=['assignment','group'],condition=models.Q(group__isnull=False),name='assignment_group_submission'),
        ]


class ImmutableAssignmentRecord(models.Model):
    objects = ImmutableRecordManager()
    class Meta:
        abstract = True
    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError('This assignment record is permanently locked.')
        return super().save(*args, **kwargs)
    def delete(self, *args, **kwargs):
        raise ValidationError('Immutable assignment records cannot be deleted.')


class AssignmentVersion(ImmutableAssignmentRecord):
    submission = models.ForeignKey(AssignmentSubmission, on_delete=models.PROTECT, related_name='versions')
    number = models.PositiveIntegerField()
    text = models.TextField(blank=True)
    extracted_text = models.TextField(blank=True)
    submitted_by = models.ForeignKey(CollegeAccount, on_delete=models.PROTECT)
    submitted_at = models.DateTimeField(auto_now_add=True)
    receipt = models.UUIDField(default=uuid.uuid4, unique=True)
    member_ids = models.JSONField(default=list)
    class Meta:
        unique_together = ('submission','number')
        ordering = ['-number']


class AssignmentFile(ImmutableAssignmentRecord):
    version = models.ForeignKey(AssignmentVersion, on_delete=models.PROTECT, related_name='files')
    file = models.FileField(storage=private_storage, upload_to=private_path)
    original_name = models.CharField(max_length=255)
    size = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)


class AssignmentExtension(ImmutableAssignmentRecord):
    assignment = models.ForeignKey(Assignment, on_delete=models.PROTECT, related_name='extensions')
    division = models.ForeignKey(Division, null=True, blank=True, on_delete=models.PROTECT)
    deadline = models.DateTimeField()
    previous_deadline = models.DateTimeField()
    reason = models.TextField()
    actor = models.ForeignKey(CollegeAccount, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)


class AssignmentResubmission(ImmutableAssignmentRecord):
    submission = models.ForeignKey(AssignmentSubmission, on_delete=models.PROTECT, related_name='grants')
    for_version = models.PositiveIntegerField()
    reason = models.TextField()
    actor = models.ForeignKey(CollegeAccount, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        unique_together = ('submission','for_version')


class AssignmentEvaluation(models.Model):
    version = models.ForeignKey(AssignmentVersion, on_delete=models.PROTECT, related_name='evaluations')
    student = models.ForeignKey(StudentProfile, on_delete=models.PROTECT)
    marks = models.DecimalField(max_digits=9, decimal_places=2)
    criteria_marks = models.JSONField(default=dict, blank=True)
    feedback = models.TextField()
    evaluator = models.ForeignKey(CollegeAccount, on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        unique_together = ('version','student')
    def save(self,*args,**kwargs):
        if AssignmentResult.objects.filter(assignment=self.version.submission.assignment,student=self.student).exists():
            raise ValidationError('Published evaluation is locked.')
        return super().save(*args,**kwargs)


class AssignmentPublication(ImmutableAssignmentRecord):
    assignment = models.ForeignKey(Assignment, on_delete=models.PROTECT)
    actor = models.ForeignKey(CollegeAccount, on_delete=models.PROTECT)
    student_ids = models.JSONField()
    scope = models.CharField(max_length=12)
    created_at = models.DateTimeField(auto_now_add=True)


class AssignmentResult(ImmutableAssignmentRecord):
    assignment = models.ForeignKey(Assignment, on_delete=models.PROTECT, related_name='results')
    student = models.ForeignKey(StudentProfile, on_delete=models.PROTECT)
    version = models.ForeignKey(AssignmentVersion, on_delete=models.PROTECT)
    marks = models.DecimalField(max_digits=9, decimal_places=2)
    maximum_marks = models.DecimalField(max_digits=9, decimal_places=2)
    feedback = models.TextField()
    criteria_marks = models.JSONField(default=dict, blank=True)
    publication = models.ForeignKey(AssignmentPublication, on_delete=models.PROTECT)
    class Meta:
        unique_together = ('assignment','student')


class AssignmentCompletion(models.Model):
    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE)
    student = models.ForeignKey(StudentProfile, on_delete=models.CASCADE)
    completed_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        unique_together = ('assignment','student')


class AssignmentDiscussion(models.Model):
    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE)
    author = models.ForeignKey(CollegeAccount, on_delete=models.PROTECT)
    private_student = models.ForeignKey(StudentProfile, null=True, blank=True, on_delete=models.PROTECT)
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class AssignmentNotification(models.Model):
    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE)
    student = models.ForeignKey(StudentProfile, on_delete=models.CASCADE)
    event_key = models.CharField(max_length=120)
    message = models.CharField(max_length=300)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        unique_together = ('assignment','student','event_key')
