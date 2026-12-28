import uuid

from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from ..models import (
    College, CollegeAccount, CourseOffering, Division, StudentProfile,
    Subject, Topic, Unit,
)


class QuestionBankQuestion(models.Model):
    class Type(models.TextChoices):
        SINGLE = 'single', 'Single correct MCQ'
        MULTIPLE = 'multiple', 'Multiple correct MCQ'
        TRUE_FALSE = 'true_false', 'True / False'
        FILL_BLANK = 'fill_blank', 'Fill in the blanks'
        SHORT = 'short', 'Short answer'
        DESCRIPTIVE = 'descriptive', 'Descriptive answer'

    class Difficulty(models.TextChoices):
        EASY = 'easy', 'Easy'
        MEDIUM = 'medium', 'Medium'
        HARD = 'hard', 'Hard'

    college = models.ForeignKey(College, on_delete=models.CASCADE)
    owner = models.ForeignKey(
        CollegeAccount, on_delete=models.CASCADE, related_name='quiz_bank_questions'
    )
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT)
    unit = models.ForeignKey(Unit, null=True, blank=True, on_delete=models.SET_NULL)
    topic = models.ForeignKey(Topic, null=True, blank=True, on_delete=models.SET_NULL)
    question_type = models.CharField(max_length=16, choices=Type.choices)
    difficulty = models.CharField(
        max_length=12, choices=Difficulty.choices, default=Difficulty.MEDIUM
    )
    prompt = models.TextField()
    image = models.ImageField(upload_to='quiz_question_images/', null=True, blank=True)
    default_marks = models.DecimalField(max_digits=7, decimal_places=2, default=1)
    negative_marks = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    allow_partial_credit = models.BooleanField(default=False)
    explanation = models.TextField(blank=True)
    accepted_answers = models.JSONField(default=list, blank=True)
    case_sensitive = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1)
    is_archived = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('subject__code', 'unit__sequence', 'topic__sequence', 'id')
        indexes = [models.Index(fields=('owner', 'subject', 'is_archived'))]

    def clean(self):
        if self.owner_id and self.owner.role != CollegeAccount.Role.FACULTY:
            raise ValidationError({'owner': 'Only faculty may own private bank questions.'})
        if self.owner_id and self.owner.college_id != self.college_id:
            raise ValidationError({'owner': 'Question owner must belong to this college.'})
        if self.subject_id and self.subject.college_id != self.college_id:
            raise ValidationError({'subject': 'Question subject must belong to this college.'})
        if self.unit_id and (
            self.unit.offering.subject_id != self.subject_id
            or self.unit.offering.college_id != self.college_id
        ):
            raise ValidationError({'unit': 'Unit and question subject must belong to the same course.'})
        if self.topic_id and (
            self.topic.unit_id != self.unit_id or self.topic.unit.offering.subject_id != self.subject_id
        ):
            raise ValidationError({'topic': 'Topic must belong to the selected unit and subject.'})


class QuestionOption(models.Model):
    question = models.ForeignKey(
        QuestionBankQuestion, on_delete=models.CASCADE, related_name='options'
    )
    text = models.CharField(max_length=1000)
    sequence = models.PositiveSmallIntegerField()
    is_correct = models.BooleanField(default=False)

    class Meta:
        ordering = ('sequence',)
        unique_together = ('question', 'sequence')


class QuestionVersion(models.Model):
    question = models.ForeignKey(
        QuestionBankQuestion, on_delete=models.CASCADE, related_name='versions'
    )
    version_number = models.PositiveIntegerField()
    snapshot = models.JSONField()
    changed_by = models.ForeignKey(CollegeAccount, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('question', 'version_number')
        ordering = ('-version_number',)


class Quiz(models.Model):
    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        PUBLISHED = 'published', 'Published'
        SCHEDULED = 'scheduled', 'Scheduled'
        ARCHIVED = 'archived', 'Archived'

    class Category(models.TextChoices):
        UNIT_TEST = 'unit_test', 'Unit Test'
        PRACTICE = 'practice', 'Practice Test'
        CLASS_TEST = 'class_test', 'Class Test'
        INTERNAL_EXAM = 'internal_exam', 'Internal Examination'
        ASSIGNMENT_QUIZ = 'assignment_quiz', 'Assignment Quiz'
        MOCK_EXAM = 'mock_exam', 'Mock Examination'
        CUSTOM = 'custom', 'Custom Examination'

    class ScoreMode(models.TextChoices):
        HIGHEST = 'highest', 'Highest score'
        LATEST = 'latest', 'Latest attempt'
        FIRST = 'first', 'First attempt'
        AVERAGE = 'average', 'Average score'

    class Navigation(models.TextChoices):
        FREE = 'free', 'Free navigation'
        SEQUENTIAL = 'sequential', 'Sequential navigation'

    class Monitoring(models.TextChoices):
        NORMAL = 'normal', 'Normal'
        TAB_SWITCH = 'tab_switch', 'Tab-switch warning and log'

    class Selection(models.TextChoices):
        MANUAL = 'manual', 'Manually selected questions'
        RANDOM = 'random', 'Random question pool'

    class LatePolicy(models.TextChoices):
        AUTO_SUBMIT = 'auto_submit', 'Auto-submit saved answers at deadline'
        REJECT_LATE = 'reject_late', 'Strict deadline lock'

    class Review(models.TextChoices):
        IMMEDIATE = 'immediate', 'Immediately after submission'
        AFTER_CLOSE = 'after_close', 'After quiz closing time'
        AFTER_PUBLICATION = 'after_publication', 'Review after result publication'
        CUSTOM_WINDOW = 'custom_window', 'During custom review window'
        SCORE_ONLY = 'score_only', 'Score only'
        HIDDEN = 'hidden', 'No result review'

    college = models.ForeignKey(College, on_delete=models.CASCADE)
    course_offering = models.ForeignKey(CourseOffering, on_delete=models.CASCADE)
    unit = models.ForeignKey(Unit, null=True, blank=True, on_delete=models.SET_NULL)
    topic = models.ForeignKey(Topic, null=True, blank=True, on_delete=models.SET_NULL)
    faculty_owner = models.ForeignKey(
        CollegeAccount, on_delete=models.PROTECT, related_name='owned_quizzes'
    )
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    instructions = models.TextField(blank=True)
    category = models.CharField(
        max_length=24, choices=Category.choices, default=Category.UNIT_TEST
    )
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    duration_minutes = models.PositiveSmallIntegerField()
    attempt_limit = models.PositiveSmallIntegerField(default=1)
    score_mode = models.CharField(
        max_length=10, choices=ScoreMode.choices, default=ScoreMode.HIGHEST
    )
    default_marks = models.DecimalField(max_digits=7, decimal_places=2, default=1)
    passing_percentage = models.DecimalField(max_digits=5, decimal_places=2, default=40)
    negative_marking_enabled = models.BooleanField(default=False)
    late_submission_policy = models.CharField(
        max_length=16, choices=LatePolicy.choices, default=LatePolicy.AUTO_SUBMIT
    )
    shuffle_questions = models.BooleanField(default=False)
    shuffle_options = models.BooleanField(default=False)
    questions_per_page = models.PositiveSmallIntegerField(default=1)
    navigation = models.CharField(
        max_length=12, choices=Navigation.choices, default=Navigation.FREE
    )
    review_visibility = models.CharField(
        max_length=24, choices=Review.choices, default=Review.AFTER_PUBLICATION
    )
    review_opens_at = models.DateTimeField(null=True, blank=True)
    review_closes_at = models.DateTimeField(null=True, blank=True)
    review_options = models.JSONField(default=dict, blank=True)
    show_attempt_history = models.BooleanField(default=True)
    monitoring = models.CharField(
        max_length=12, choices=Monitoring.choices, default=Monitoring.NORMAL
    )
    tab_switch_limit = models.PositiveSmallIntegerField(default=0)
    selection_mode = models.CharField(
        max_length=10, choices=Selection.choices, default=Selection.MANUAL
    )
    random_question_count = models.PositiveSmallIntegerField(default=0)
    question_distribution = models.JSONField(default=list, blank=True)
    password_hash = models.CharField(max_length=128, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-starts_at', 'id')
        indexes = [models.Index(fields=('course_offering', 'status', 'starts_at'))]

    def clean(self):
        if self.faculty_owner_id and (
            self.faculty_owner.role not in (
                CollegeAccount.Role.FACULTY, CollegeAccount.Role.HOD, CollegeAccount.Role.ADMIN
            )
            or self.faculty_owner.college_id != self.college_id
        ):
            raise ValidationError({'faculty_owner': 'Quiz owner must be staff in this college.'})
        if self.course_offering_id and (
            self.course_offering.college_id != self.college_id
        ):
            raise ValidationError({'course_offering': 'Course must belong to this college.'})
        if self.course_offering_id and not self.course_offering.subject_id:
            raise ValidationError({'course_offering': 'Assign a subject before creating its quiz.'})
        if self.ends_at and self.starts_at and self.ends_at <= self.starts_at:
            raise ValidationError({'ends_at': 'Quiz close time must be after its start time.'})
        if self.duration_minutes is not None and self.duration_minutes <= 0:
            raise ValidationError({'duration_minutes': 'Quiz duration must be at least one minute.'})
        if self.unit_id and self.unit.offering_id != self.course_offering_id:
            raise ValidationError({'unit': 'Unit must belong to the selected course.'})
        if self.topic_id and (
            not self.unit_id or self.topic.unit_id != self.unit_id
        ):
            raise ValidationError({'topic': 'Topic must belong to the selected unit.'})
        if self.attempt_limit is not None and self.attempt_limit < 0:
            raise ValidationError({'attempt_limit': 'Attempts must be 0 (unlimited) or a positive number.'})
        if self.selection_mode == self.Selection.RANDOM and not self.random_question_count and not self.sections.exists():
            raise ValidationError({'random_question_count': 'Set a positive number of random questions.'})

    @property
    def lifecycle_status(self):
        if self.status == self.Status.ARCHIVED:
            return 'archived'
        if self.status == self.Status.DRAFT:
            return 'draft'
        now = timezone.now()
        if now < self.starts_at:
            return 'upcoming'
        if now <= self.ends_at:
            return 'active'
        return 'completed'

    def effective_review_options(self):
        defaults = {
            'show_summary': True,
            'show_marks': True,
            'show_percentage': True,
            'show_question_marks': True,
            'show_student_answer': True,
            'show_correct_status': True,
            'show_correct_answer': True,
            'show_explanation': True,
            'show_feedback': True,
        }
        opts = dict(defaults)
        if isinstance(self.review_options, dict):
            for k, v in self.review_options.items():
                if k in opts:
                    opts[k] = bool(v)
        return opts

    def set_password(self, raw_password):
        self.password_hash = make_password(raw_password) if raw_password else ''

    def check_password(self, raw_password):
        return bool(self.password_hash) and check_password(raw_password, self.password_hash)

    def closing_time_for(self, student):
        ends_at = self.ends_at
        extensions = self.extensions.filter(models.Q(division__isnull=True) | models.Q(
            division=student.division
        )).order_by('-new_ends_at')
        latest = extensions.first()
        return max(ends_at, latest.new_ends_at) if latest else ends_at


class QuizSection(models.Model):
    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE, related_name='sections')
    title = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    instructions = models.TextField(blank=True)
    sequence = models.PositiveSmallIntegerField(default=1)
    selection_mode = models.CharField(
        max_length=10, choices=Quiz.Selection.choices, default=Quiz.Selection.MANUAL
    )
    question_count = models.PositiveSmallIntegerField(default=0)
    marks_per_question = models.DecimalField(max_digits=7, decimal_places=2, default=1)
    shuffle_questions = models.BooleanField(default=False)

    class Meta:
        ordering = ('sequence', 'id')
        unique_together = ('quiz', 'sequence')


class QuizQuestion(models.Model):
    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE, related_name='manual_questions')
    section = models.ForeignKey(
        QuizSection, null=True, blank=True, on_delete=models.SET_NULL, related_name='questions'
    )
    question = models.ForeignKey(QuestionBankQuestion, on_delete=models.PROTECT)
    points = models.DecimalField(max_digits=7, decimal_places=2, default=1)
    uses_default_marks = models.BooleanField(default=True)
    negative_marks = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    sequence = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ('sequence',)
        unique_together = (('quiz', 'question'), ('quiz', 'sequence'))


class QuizAttempt(models.Model):
    class State(models.TextChoices):
        IN_PROGRESS = 'in_progress', 'In progress'
        SUBMITTED = 'submitted', 'Submitted'
        EXPIRED = 'expired', 'Expired'

    quiz = models.ForeignKey(Quiz, on_delete=models.PROTECT, related_name='attempts')
    student = models.ForeignKey(StudentProfile, on_delete=models.PROTECT, related_name='quiz_attempts')
    attempt_number = models.PositiveSmallIntegerField()
    state = models.CharField(max_length=12, choices=State.choices, default=State.IN_PROGRESS)
    started_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    submitted_at = models.DateTimeField(null=True, blank=True)
    random_seed = models.UUIDField(default=uuid.uuid4, editable=False)
    earned_points = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    possible_points = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    evaluation_complete = models.BooleanField(default=False)
    auto_submitted = models.BooleanField(default=False)
    retake_grant = models.ForeignKey(
        'QuizRetakeGrant', null=True, blank=True, on_delete=models.PROTECT
    )
    submission_key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    class Meta:
        ordering = ('attempt_number',)
        unique_together = ('quiz', 'student', 'attempt_number')
        indexes = [models.Index(fields=('state', 'expires_at'))]


class AttemptQuestion(models.Model):
    attempt = models.ForeignKey(
        QuizAttempt, on_delete=models.CASCADE, related_name='questions'
    )
    bank_question = models.ForeignKey(QuestionBankQuestion, on_delete=models.PROTECT)
    sequence = models.PositiveSmallIntegerField()
    section_title = models.CharField(max_length=160, blank=True)
    points = models.DecimalField(max_digits=7, decimal_places=2)
    negative_marks = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    question_snapshot = models.JSONField()
    option_order = models.JSONField(default=list)

    class Meta:
        ordering = ('sequence',)
        unique_together = (('attempt', 'bank_question'), ('attempt', 'sequence'))


class AttemptAnswer(models.Model):
    attempt_question = models.OneToOneField(
        AttemptQuestion, on_delete=models.CASCADE, related_name='answer'
    )
    answer = models.JSONField(null=True, blank=True)
    is_flagged = models.BooleanField(default=False)
    points_awarded = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    is_correct = models.BooleanField(null=True, blank=True)
    feedback = models.TextField(blank=True)
    graded_by = models.ForeignKey(
        CollegeAccount, null=True, blank=True, on_delete=models.PROTECT
    )
    saved_at = models.DateTimeField(auto_now=True)
    graded_at = models.DateTimeField(null=True, blank=True)


class QuizRetakeGrant(models.Model):
    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE, related_name='retake_grants')
    student = models.ForeignKey(StudentProfile, on_delete=models.CASCADE)
    granted_by = models.ForeignKey(CollegeAccount, on_delete=models.PROTECT)
    reason = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    consumed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=('quiz', 'student', 'consumed_at'))]


class QuizExtension(models.Model):
    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE, related_name='extensions')
    division = models.ForeignKey(Division, null=True, blank=True, on_delete=models.PROTECT)
    previous_ends_at = models.DateTimeField()
    new_ends_at = models.DateTimeField()
    reason = models.TextField()
    extended_by = models.ForeignKey(CollegeAccount, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        if self.new_ends_at and self.previous_ends_at and self.new_ends_at <= self.previous_ends_at:
            raise ValidationError({'new_ends_at': 'The extension must move the deadline later.'})
        if self.division_id and self.quiz_id and (
            self.division.college_id != self.quiz.college_id
            or self.division.program_class_id != self.quiz.course_offering.program_class_id
        ):
            raise ValidationError({'division': 'Division must belong to the quiz course.'})


class ImmutableRecordQuerySet(models.QuerySet):
    def update(self, **kwargs):
        fields = ', '.join(kwargs)
        raise ValidationError(f'Published quiz records are immutable; rejected fields: {fields}.')

    def delete(self):
        raise ValidationError('Published quiz records cannot be deleted.')


class ImmutableRecordManager(models.Manager.from_queryset(ImmutableRecordQuerySet)):
    pass


class QuizPublicationEvent(models.Model):
    class Scope(models.TextChoices):
        ALL = 'all', 'Publish all evaluated results'
        INDIVIDUAL = 'individual', 'Publish individual result'

    quiz = models.ForeignKey(Quiz, on_delete=models.PROTECT, related_name='publication_events')
    scope = models.CharField(max_length=12, choices=Scope.choices)
    published_by = models.ForeignKey(CollegeAccount, on_delete=models.PROTECT)
    published_student_ids = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)
    confirmation_text = models.CharField(max_length=100, default='CONFIRM')

    objects = ImmutableRecordManager()

    def save(self, force_insert=False, force_update=False, using=None, update_fields=None):
        if self.pk:
            raise ValidationError('Publication audit records are immutable.')
        super().save(
            force_insert=force_insert, force_update=force_update, using=using,
            update_fields=update_fields,
        )

    def delete(self, using=None, keep_parents=False):
        raise ValidationError(
            'Publication audit records cannot be deleted '
            f'(using={using or "default"}, keep_parents={keep_parents}).'
        )


class QuizResult(models.Model):
    quiz = models.ForeignKey(Quiz, on_delete=models.PROTECT, related_name='published_results')
    student = models.ForeignKey(StudentProfile, on_delete=models.PROTECT)
    attempt = models.ForeignKey(QuizAttempt, on_delete=models.PROTECT)
    earned_points = models.DecimalField(max_digits=9, decimal_places=2)
    possible_points = models.DecimalField(max_digits=9, decimal_places=2)
    published_by = models.ForeignKey(CollegeAccount, on_delete=models.PROTECT)
    published_at = models.DateTimeField(auto_now_add=True)
    publication_event = models.ForeignKey(QuizPublicationEvent, on_delete=models.PROTECT)

    class Meta:
        unique_together = ('quiz', 'student')
        ordering = ('student__account__full_name',)

    objects = ImmutableRecordManager()

    def save(self, force_insert=False, force_update=False, using=None, update_fields=None):
        if self.pk:
            raise ValidationError('Published quiz marks are permanently locked.')
        super().save(
            force_insert=force_insert, force_update=force_update, using=using,
            update_fields=update_fields,
        )

    def delete(self, using=None, keep_parents=False):
        raise ValidationError(
            'Published quiz marks cannot be deleted '
            f'(using={using or "default"}, keep_parents={keep_parents}).'
        )


class QuizMonitoringEvent(models.Model):
    attempt = models.ForeignKey(
        QuizAttempt, on_delete=models.CASCADE, related_name='monitoring_events'
    )
    event_type = models.CharField(max_length=24, default='tab_hidden')
    event_data = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class QuizAuditLog(models.Model):
    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE, related_name='audit_logs')
    actor = models.ForeignKey(CollegeAccount, on_delete=models.PROTECT)
    target_student = models.ForeignKey(
        StudentProfile, null=True, blank=True, on_delete=models.SET_NULL
    )
    action = models.CharField(max_length=40)
    reason = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-created_at',)


class QuizNotification(models.Model):
    class Type(models.TextChoices):
        NEW_QUIZ = 'new_quiz', 'New quiz'
        UPCOMING = 'upcoming', 'Upcoming quiz'
        EXTENSION = 'extension', 'Quiz deadline extended'
        RETAKE = 'retake', 'Special retake granted'
        RESULT = 'result', 'Quiz result published'

    college = models.ForeignKey(College, on_delete=models.CASCADE)
    recipient = models.ForeignKey(StudentProfile, on_delete=models.CASCADE)
    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE)
    notification_type = models.CharField(max_length=16, choices=Type.choices)
    event_key = models.CharField(max_length=80)
    message = models.CharField(max_length=300)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ('recipient', 'quiz', 'event_key')
        ordering = ('-created_at',)
