from django.db import models
from ..models import CourseOffering, Division, CollegeAccount, StudentProfile, validate_google_drive_url
from ..services.audit import ImmutableCollegeRecord


class LiveClass(models.Model):
    offering = models.ForeignKey(CourseOffering, on_delete=models.PROTECT, related_name='live_classes')
    owner = models.ForeignKey(CollegeAccount, on_delete=models.PROTECT)
    division = models.ForeignKey(Division, null=True, blank=True, on_delete=models.PROTECT)
    title = models.CharField(max_length=200)
    topic = models.CharField(max_length=200)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    meeting_url = models.URLField(max_length=2000)
    announcement = models.TextField(blank=True)
    recording_url = models.URLField(max_length=2000, blank=True, validators=[validate_google_drive_url])
    status = models.CharField(max_length=10, choices=[('scheduled','Scheduled'),('completed','Completed'),('cancelled','Cancelled')], default='scheduled')
    revision = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('starts_at', 'pk')
        constraints = [models.CheckConstraint(condition=models.Q(ends_at__gt=models.F('starts_at')), name='live_class_time_range')]


class LiveClassAudit(ImmutableCollegeRecord):
    live_class = models.ForeignKey(LiveClass, on_delete=models.PROTECT)
    actor = models.ForeignKey(CollegeAccount, on_delete=models.PROTECT)
    before = models.JSONField()
    after = models.JSONField()
    reason = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class LiveClassVisit(ImmutableCollegeRecord):
    live_class = models.ForeignKey(LiveClass, on_delete=models.PROTECT)
    student = models.ForeignKey(StudentProfile, on_delete=models.PROTECT)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('live_class', 'student')


class LiveClassNotification(models.Model):
    live_class = models.ForeignKey(LiveClass, on_delete=models.CASCADE)
    student = models.ForeignKey(StudentProfile, on_delete=models.CASCADE)
    event_key = models.CharField(max_length=100)
    message = models.CharField(max_length=300)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('live_class', 'student', 'event_key')
