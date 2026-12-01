from django.db import models
from django.utils import timezone
from ..models import StudentProfile, CourseOffering


class StudyGoal(models.Model):
    class Period(models.TextChoices):
        DAILY = 'daily', 'Daily Goal'
        WEEKLY = 'weekly', 'Weekly Goal'

    student = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='study_goals')
    period = models.CharField(max_length=10, choices=Period.choices, default=Period.DAILY)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    target_date = models.DateField(default=timezone.localdate)
    is_completed = models.BooleanField(default=False)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-target_date', '-created_at')

    def mark_complete(self):
        self.is_completed = True
        self.completed_at = timezone.now()
        self.save(update_fields=['is_completed', 'completed_at'])


class StudentTask(models.Model):
    class Priority(models.TextChoices):
        LOW = 'low', 'Low'
        MEDIUM = 'medium', 'Medium'
        HIGH = 'high', 'High'
        URGENT = 'urgent', 'Urgent'

    student = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='tasks')
    offering = models.ForeignKey(CourseOffering, null=True, blank=True, on_delete=models.SET_NULL, related_name='student_tasks')
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    priority = models.CharField(max_length=10, choices=Priority.choices, default=Priority.MEDIUM)
    due_date = models.DateField(null=True, blank=True)
    is_completed = models.BooleanField(default=False)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('is_completed', 'due_date', '-created_at')

    def toggle(self):
        self.is_completed = not self.is_completed
        self.completed_at = timezone.now() if self.is_completed else None
        self.save(update_fields=['is_completed', 'completed_at'])


class StudentCourseNote(models.Model):
    student = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='course_notes')
    offering = models.ForeignKey(CourseOffering, on_delete=models.CASCADE, related_name='student_notes')
    title = models.CharField(max_length=200)
    content = models.TextField()
    is_pinned = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-is_pinned', '-updated_at')


class StudentActivityLog(models.Model):
    class ActivityType(models.TextChoices):
        TOPIC_COMPLETE = 'topic_complete', 'Completed Topic'
        QUIZ_ATTEMPT = 'quiz_attempt', 'Attempted Quiz'
        ASSIGNMENT_SUBMIT = 'assignment_submit', 'Submitted Assignment'
        LIVE_JOIN = 'live_join', 'Attended Live Class'
        RESOURCE_VIEW = 'resource_view', 'Viewed Learning Resource'
        NOTE_SAVE = 'note_save', 'Saved Study Note'

    student = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='activity_logs')
    activity_type = models.CharField(max_length=25, choices=ActivityType.choices)
    description = models.CharField(max_length=255)
    reference_id = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-created_at',)
