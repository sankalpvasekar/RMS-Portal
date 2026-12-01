from django.db import models
from django.utils import timezone
from ..models import College, CollegeAccount, Department, CourseOffering, StudentProfile, Topic


class Announcement(models.Model):
    class Scope(models.TextChoices):
        COLLEGE = 'college', 'College-Wide'
        DEPARTMENT = 'department', 'Department'
        COURSE = 'course', 'Course Specific'

    college = models.ForeignKey(College, on_delete=models.CASCADE, related_name='announcements')
    author = models.ForeignKey(CollegeAccount, on_delete=models.CASCADE, related_name='authored_announcements')
    scope = models.CharField(max_length=20, choices=Scope.choices, default=Scope.COLLEGE)
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.CASCADE)
    offering = models.ForeignKey(CourseOffering, null=True, blank=True, on_delete=models.CASCADE)
    title = models.CharField(max_length=200)
    content = models.TextField()
    is_pinned = models.BooleanField(default=False)
    scheduled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-is_pinned', '-created_at')

    def is_visible(self, now=None):
        now = now or timezone.now()
        if self.scheduled_at and self.scheduled_at > now:
            return False
        return True


class AnnouncementReadReceipt(models.Model):
    announcement = models.ForeignKey(Announcement, on_delete=models.CASCADE, related_name='read_receipts')
    account = models.ForeignKey(CollegeAccount, on_delete=models.CASCADE)
    read_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('announcement', 'account')


class AcademicQueryThread(models.Model):
    class Status(models.TextChoices):
        OPEN = 'open', 'Open'
        RESOLVED = 'resolved', 'Resolved'
        CLOSED = 'closed', 'Closed'

    offering = models.ForeignKey(CourseOffering, on_delete=models.CASCADE, related_name='academic_queries')
    topic = models.ForeignKey(Topic, null=True, blank=True, on_delete=models.SET_NULL)
    student = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='academic_queries')
    faculty = models.ForeignKey(CollegeAccount, on_delete=models.CASCADE, related_name='student_queries_received')
    subject = models.CharField(max_length=200)
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.OPEN)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-updated_at',)


class AcademicQueryMessage(models.Model):
    thread = models.ForeignKey(AcademicQueryThread, on_delete=models.CASCADE, related_name='messages')
    sender = models.ForeignKey(CollegeAccount, on_delete=models.CASCADE)
    body = models.TextField()
    is_faculty_reply = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('created_at',)
