from django.db import models
from ..models import CourseOffering, Division, StudentProfile, CollegeAccount
from ..services.audit import ImmutableCollegeRecord


class AttendancePolicy(models.Model):
    offering = models.OneToOneField(CourseOffering, on_delete=models.PROTECT)
    threshold = models.DecimalField(max_digits=5, decimal_places=2, default=75)
    revision = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(threshold__gte=0, threshold__lte=100), name='attendance_threshold_range')]


class AttendancePolicyAudit(ImmutableCollegeRecord):
    offering = models.ForeignKey(CourseOffering, on_delete=models.PROTECT)
    actor = models.ForeignKey(CollegeAccount, on_delete=models.PROTECT)
    old_threshold = models.DecimalField(max_digits=5, decimal_places=2)
    new_threshold = models.DecimalField(max_digits=5, decimal_places=2)
    reason = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class AttendanceSession(models.Model):
    offering = models.ForeignKey(CourseOffering, on_delete=models.PROTECT, related_name='attendance_sessions')
    owner = models.ForeignKey(CollegeAccount, on_delete=models.PROTECT)
    division = models.ForeignKey(Division, null=True, blank=True, on_delete=models.PROTECT)
    date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    topic = models.CharField(max_length=200)
    status = models.CharField(max_length=10, choices=[('open','Open register'),('completed','Completed'),('cancelled','Cancelled')], default='open')
    revision = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-date', '-start_time', '-pk')
        constraints = [
            models.CheckConstraint(condition=models.Q(end_time__gt=models.F('start_time')), name='attendance_session_time_range'),
            models.UniqueConstraint(fields=['offering','date','start_time'], condition=models.Q(division__isnull=True), name='unique_class_attendance_session'),
            models.UniqueConstraint(fields=['offering','division','date','start_time'], condition=models.Q(division__isnull=False), name='unique_division_attendance_session'),
        ]


class AttendanceRecord(models.Model):
    session = models.ForeignKey(AttendanceSession, on_delete=models.PROTECT, related_name='records')
    student = models.ForeignKey(StudentProfile, on_delete=models.PROTECT)
    status = models.CharField(max_length=8, choices=[('','Unmarked'),('present','Present'),('absent','Absent'),('late','Late'),('excused','Excused')], blank=True, default='')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('session', 'student')
        constraints = [models.CheckConstraint(condition=models.Q(status__in=['','present','absent','late','excused']), name='attendance_status_allowed')]


class AttendanceAudit(ImmutableCollegeRecord):
    session = models.ForeignKey(AttendanceSession, on_delete=models.PROTECT)
    student = models.ForeignKey(StudentProfile, null=True, blank=True, on_delete=models.PROTECT)
    actor = models.ForeignKey(CollegeAccount, on_delete=models.PROTECT)
    action = models.CharField(max_length=20)
    before = models.JSONField()
    after = models.JSONField()
    reason = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
