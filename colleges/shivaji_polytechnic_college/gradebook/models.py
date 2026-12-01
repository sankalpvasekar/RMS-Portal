from django.db import models
from ..models import CourseOffering, StudentProfile, CollegeAccount
from ..services.audit import ImmutableCollegeRecord


class GradebookPolicy(models.Model):
    offering = models.OneToOneField(CourseOffering, on_delete=models.PROTECT)
    categories = models.JSONField()
    revision = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)


class GradePolicyAudit(ImmutableCollegeRecord):
    offering = models.ForeignKey(CourseOffering, on_delete=models.PROTECT)
    actor = models.ForeignKey(CollegeAccount, on_delete=models.PROTECT)
    before = models.JSONField()
    after = models.JSONField()
    revision = models.PositiveIntegerField()
    reason = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('offering', 'revision')


class GradeCalculationAudit(ImmutableCollegeRecord):
    offering = models.ForeignKey(CourseOffering, on_delete=models.PROTECT)
    student = models.ForeignKey(StudentProfile, on_delete=models.PROTECT)
    actor = models.ForeignKey(CollegeAccount, on_delete=models.PROTECT)
    fingerprint = models.CharField(max_length=64)
    snapshot = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('offering', 'student', 'fingerprint')
