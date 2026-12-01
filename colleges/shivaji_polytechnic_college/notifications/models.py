from django.db import models
from django.utils import timezone
from ..models import College, CollegeAccount


class UnifiedNotification(models.Model):
    class Category(models.TextChoices):
        COURSE = 'course', 'Course'
        QUIZ = 'quiz', 'Quiz'
        ASSIGNMENT = 'assignment', 'Assignment'
        ATTENDANCE = 'attendance', 'Attendance'
        LIVE_CLASS = 'live_class', 'Live Class'
        CERTIFICATE = 'certificate', 'Certificate'
        COLLEGE = 'college', 'College Announcement'
        SYSTEM = 'system', 'System Notice'

    college = models.ForeignKey(College, on_delete=models.CASCADE, related_name='notifications')
    recipient = models.ForeignKey(CollegeAccount, on_delete=models.CASCADE, related_name='notifications')
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.COURSE)
    title = models.CharField(max_length=200)
    message = models.TextField()
    link_url = models.CharField(max_length=255, blank=True)
    is_read = models.BooleanField(default=False)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-created_at',)

    def mark_read(self):
        if not self.is_read:
            self.is_read = True
            self.read_at = timezone.now()
            self.save(update_fields=['is_read', 'read_at'])


class NotificationPreference(models.Model):
    account = models.OneToOneField(CollegeAccount, on_delete=models.CASCADE, related_name='notification_preferences')
    email_enabled = models.BooleanField(default=False)
    in_app_enabled = models.BooleanField(default=True)
    quiz_reminders = models.BooleanField(default=True)
    assignment_reminders = models.BooleanField(default=True)
    live_class_reminders = models.BooleanField(default=True)
    announcement_alerts = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Preferences for {self.account.full_name}"
