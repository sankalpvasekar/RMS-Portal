from django import forms
from django.db.models import Q

from ..models import (
    CollegeAccount, CourseEnrollment, CourseOffering, Division,
    FacultyCourseAssignment, QuestionBankQuestion, Quiz, QuizExtension,
    QuizRetakeGrant, StudentProfile, Subject, Topic, Unit,
)


def assigned_offerings(faculty, college):
    assigned_ids = FacultyCourseAssignment.objects.filter(
        faculty=faculty, offering__college=college
    ).values_list('offering_id', flat=True)
    return CourseOffering.objects.filter(
        Q(faculty_owner_id=faculty.id) | Q(id__in=assigned_ids),
        college=college, is_active=True,
    ).distinct()


class QuestionBankForm(forms.ModelForm):
    options_text = forms.CharField(
        required=False, widget=forms.Textarea(attrs={'rows': 4}),
        help_text='Enter one answer option per line.',
    )
    correct_option_numbers = forms.CharField(
        required=False, help_text='One-based option numbers, comma-separated (e.g. 1,3).',
    )
    accepted_answers_text = forms.CharField(
        required=False, widget=forms.Textarea(attrs={'rows': 3}),
        help_text='Enter accepted fill-in answers, one per line.',
    )

    class Meta:
        model = QuestionBankQuestion
        fields = (
            'subject', 'unit', 'topic', 'question_type', 'difficulty',
            'default_marks', 'negative_marks', 'allow_partial_credit',
            'prompt', 'image', 'explanation', 'case_sensitive',
        )
        widgets = {'prompt': forms.Textarea(attrs={'rows': 4})}

    def _post_clean(self):
        self.instance.college = self.college
        self.instance.owner = self.faculty
        super()._post_clean()

    def __init__(self, *args, faculty, college, **kwargs):
        self.faculty, self.college = faculty, college
        super().__init__(*args, **kwargs)
        for opt_field in (
            'difficulty', 'default_marks', 'negative_marks',
            'allow_partial_credit', 'image',
        ):
            if opt_field in self.fields:
                self.fields[opt_field].required = False
        offerings = assigned_offerings(faculty, college)
        subject_ids = offerings.exclude(subject__isnull=True).values_list('subject_id', flat=True)
        self.fields['subject'].queryset = Subject.objects.filter(
            college=college, id__in=subject_ids, is_active=True
        ).distinct()
        unit_ids = Unit.objects.filter(offering__in=offerings).values_list('id', flat=True)
        self.fields['unit'].queryset = Unit.objects.filter(id__in=unit_ids)
        self.fields['topic'].queryset = Topic.objects.filter(unit_id__in=unit_ids)
        if self.instance.pk:
            options = list(self.instance.options.order_by('sequence'))
            self.initial['options_text'] = '\n'.join(item.text for item in options)
            self.initial['correct_option_numbers'] = ','.join(
                str(index + 1) for index, option in enumerate(options) if option.is_correct
            )
            self.initial['accepted_answers_text'] = '\n'.join(self.instance.accepted_answers)

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get('difficulty'):
            cleaned['difficulty'] = QuestionBankQuestion.Difficulty.MEDIUM
        if cleaned.get('default_marks') in (None, ''):
            cleaned['default_marks'] = 1
        if cleaned.get('negative_marks') in (None, ''):
            cleaned['negative_marks'] = 0
        question_type = cleaned.get('question_type')
        options = [line.strip() for line in cleaned.get('options_text', '').splitlines() if line.strip()]
        correct_raw = cleaned.get('correct_option_numbers', '')
        accepted = [line.strip() for line in cleaned.get('accepted_answers_text', '').splitlines() if line.strip()]
        if question_type in (QuestionBankQuestion.Type.SINGLE, QuestionBankQuestion.Type.MULTIPLE):
            if len(options) < 2:
                self.add_error('options_text', 'Provide at least two answer options.')
            try:
                correct = sorted({int(item.strip()) for item in correct_raw.split(',') if item.strip()})
            except ValueError:
                correct = []
                self.add_error('correct_option_numbers', 'Use comma-separated option numbers.')
            if not correct or any(index < 1 or index > len(options) for index in correct):
                self.add_error('correct_option_numbers', 'Select valid one-based option numbers.')
            if question_type == QuestionBankQuestion.Type.SINGLE and len(correct) != 1:
                self.add_error('correct_option_numbers', 'Single-correct MCQ needs exactly one answer.')
            cleaned['parsed_options'] = options
            cleaned['parsed_correct'] = correct
            cleaned['accepted_answers'] = []
        elif question_type == QuestionBankQuestion.Type.TRUE_FALSE:
            try:
                correct = sorted({int(item.strip()) for item in correct_raw.split(',') if item.strip()})
            except ValueError:
                correct = []
            if len(correct) != 1 or correct[0] not in (1, 2):
                self.add_error('correct_option_numbers', 'Choose either True (1) or False (2).')
            cleaned['parsed_options'] = ['True', 'False']
            cleaned['parsed_correct'] = correct
            cleaned['accepted_answers'] = []
        elif question_type == QuestionBankQuestion.Type.FILL_BLANK:
            if not accepted:
                self.add_error('accepted_answers_text', 'Provide at least one accepted answer.')
            cleaned['parsed_options'] = []
            cleaned['parsed_correct'] = []
            cleaned['accepted_answers'] = accepted
        elif question_type in (QuestionBankQuestion.Type.SHORT, QuestionBankQuestion.Type.DESCRIPTIVE):
            cleaned['parsed_options'] = []
            cleaned['parsed_correct'] = []
            cleaned['accepted_answers'] = []
        subject, unit, topic = cleaned.get('subject'), cleaned.get('unit'), cleaned.get('topic')
        if unit and subject and unit.offering.subject_id != subject.id:
            self.add_error('unit', 'Choose a unit from the selected subject.')
        if topic and (not unit or topic.unit_id != unit.id):
            self.add_error('topic', 'Choose a topic from the selected unit.')
        return cleaned


class QuizForm(forms.ModelForm):
    password = forms.CharField(
        required=False, widget=forms.PasswordInput(render_value=False),
        help_text='Enter a password to set or change protection; use the checkbox to remove it.',
    )
    clear_password = forms.BooleanField(required=False, label='Remove quiz password')
    manual_questions = forms.ModelMultipleChoiceField(
        queryset=QuestionBankQuestion.objects.none(), required=False,
        widget=forms.CheckboxSelectMultiple,
    )
    distribution_text = forms.CharField(
        required=False, widget=forms.Textarea(attrs={'rows': 3}),
        help_text='Random distribution: one per line as unit_id,topic_id,count; use 0 for no topic.',
    )

    class Meta:
        model = Quiz
        fields = (
            'course_offering', 'unit', 'topic', 'title', 'description',
            'instructions', 'category', 'status', 'starts_at', 'ends_at',
            'duration_minutes', 'attempt_limit', 'score_mode', 'default_marks',
            'passing_percentage', 'negative_marking_enabled',
            'late_submission_policy', 'shuffle_questions', 'shuffle_options',
            'questions_per_page', 'navigation', 'review_visibility',
            'review_opens_at', 'review_closes_at', 'show_attempt_history',
            'monitoring', 'tab_switch_limit', 'selection_mode',
            'random_question_count',
        )
        widgets = {
            'description': forms.Textarea(attrs={'rows': 2}),
            'instructions': forms.Textarea(attrs={'rows': 4}),
            'starts_at': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
            'ends_at': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
            'review_opens_at': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
            'review_closes_at': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
        }

    def _post_clean(self):
        self.instance.college = self.college
        if not self.instance.pk or not self.instance.faculty_owner_id:
            self.instance.faculty_owner = self.faculty
        super()._post_clean()

    def __init__(self, *args, faculty, college, **kwargs):
        self.faculty, self.college = faculty, college
        super().__init__(*args, **kwargs)
        for opt_field in (
            'description', 'category', 'default_marks', 'passing_percentage',
            'negative_marking_enabled', 'late_submission_policy',
            'questions_per_page', 'review_opens_at', 'review_closes_at',
            'tab_switch_limit',
        ):
            if opt_field in self.fields:
                self.fields[opt_field].required = False
        if self.faculty.role in (CollegeAccount.Role.ADMIN, CollegeAccount.Role.HOD):
            offerings = CourseOffering.objects.filter(college=college, is_active=True)
            if self.faculty.role == CollegeAccount.Role.HOD:
                offerings = offerings.filter(department_id=self.faculty.department_id)
        else:
            offerings = assigned_offerings(faculty, college)
        self.fields['course_offering'].queryset = offerings
        offering_id = (
            self.data.get('course_offering') or
            getattr(self.instance, 'course_offering_id', None)
        )
        offering = offerings.filter(id=offering_id).first() if offering_id else None
        self.fields['unit'].queryset = Unit.objects.filter(offering=offering) if offering else Unit.objects.none()
        self.fields['topic'].queryset = Topic.objects.filter(unit__offering=offering) if offering else Topic.objects.none()
        owner_acc = self.instance.faculty_owner if (self.instance.pk and self.instance.faculty_owner_id) else faculty
        bank = QuestionBankQuestion.objects.filter(
            owner=owner_acc, college=college, is_archived=False,
        )
        if offering:
            bank = bank.filter(subject_id=offering.subject_id)
        else:
            bank = bank.none()
        self.fields['manual_questions'].queryset = bank.order_by('unit__sequence', 'topic__sequence', 'id')
        if self.instance.pk:
            self.initial['manual_questions'] = self.instance.manual_questions.values_list('question_id', flat=True)
            self.initial['password'] = ''
            self.initial['clear_password'] = False
            lines = []
            for row in self.instance.question_distribution:
                lines.append(
                    f"{row.get('unit_id', 0)},{row.get('topic_id', 0)},{row.get('count', 0)}"
                )
            self.initial['distribution_text'] = '\n'.join(lines)

    def clean(self):
        cleaned = super().clean()
        defaults = {
            'category': Quiz.Category.UNIT_TEST,
            'default_marks': 1,
            'passing_percentage': 40,
            'late_submission_policy': Quiz.LatePolicy.AUTO_SUBMIT,
            'questions_per_page': 1,
            'tab_switch_limit': 0,
        }
        for key, fallback in defaults.items():
            if cleaned.get(key) in (None, ''):
                cleaned[key] = fallback
        offering = cleaned.get('course_offering')
        unit, topic = cleaned.get('unit'), cleaned.get('topic')
        if unit and offering and unit.offering_id != offering.id:
            self.add_error('unit', 'Unit must belong to this course.')
        if topic and (not unit or topic.unit_id != unit.id):
            self.add_error('topic', 'Topic must belong to the selected unit.')
        if cleaned.get('starts_at') and cleaned.get('ends_at'):
            if cleaned['ends_at'] <= cleaned['starts_at']:
                self.add_error('ends_at', 'Close time must follow the start time.')
        preserve_manual = bool(
            self.data.get('settings_only') == '1'
            or (self.instance.pk and 'manual_questions' not in self.data)
        )
        cleaned['preserve_manual_questions'] = preserve_manual
        if cleaned.get('selection_mode') == Quiz.Selection.MANUAL:
            if not preserve_manual and not cleaned.get('manual_questions'):
                self.add_error('manual_questions', 'Select at least one private bank question.')
        else:
            distribution = []
            total = 0
            for line_number, line in enumerate(cleaned.get('distribution_text', '').splitlines(), start=1):
                if not line.strip():
                    continue
                try:
                    unit_id, topic_id, count = [int(value.strip()) for value in line.split(',')]
                except (ValueError, TypeError):
                    self.add_error(
                        'distribution_text',
                        f'Line {line_number} must contain unit_id,topic_id,count.',
                    )
                    continue
                if count <= 0 or not unit or not Unit.objects.filter(
                    id=unit_id, offering=offering
                ).exists():
                    self.add_error('distribution_text', f'Line {line_number} has an invalid unit or count.')
                    continue
                if topic_id and not Topic.objects.filter(id=topic_id, unit_id=unit_id).exists():
                    self.add_error('distribution_text', f'Line {line_number} topic is outside its unit.')
                    continue
                distribution.append({'unit_id': unit_id, 'topic_id': topic_id or None, 'count': count})
                total += count
            requested = cleaned.get('random_question_count') or 0
            if distribution and total != requested:
                self.add_error('distribution_text', 'Distribution counts must equal random question count.')
            cleaned['parsed_distribution'] = distribution
        return cleaned


class ManualGradeForm(forms.Form):
    points_awarded = forms.DecimalField(min_value=0, decimal_places=2, max_digits=7)
    feedback = forms.CharField(required=False, widget=forms.Textarea(attrs={'rows': 3}))


class RetakeGrantForm(forms.ModelForm):
    class Meta:
        model = QuizRetakeGrant
        fields = ('student', 'reason')
        widgets = {'reason': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, quiz, **kwargs):
        self.quiz = quiz
        super().__init__(*args, **kwargs)
        enrollments = CourseEnrollment.objects.filter(
            offering=quiz.course_offering, is_active=True,
        )
        profile_ids = enrollments.exclude(
            student_profile__isnull=True
        ).values_list('student_profile_id', flat=True)
        legacy_ids = enrollments.filter(
            student_profile__isnull=True
        ).values_list('student_id', flat=True)
        self.fields['student'].queryset = StudentProfile.objects.filter(
            account__college=quiz.college,
        ).filter(
            Q(id__in=profile_ids) | Q(account_id__in=legacy_ids)
        ).distinct().select_related('account')


class ExtensionForm(forms.ModelForm):
    class Meta:
        model = QuizExtension
        fields = ('division', 'new_ends_at', 'reason')
        widgets = {
            'new_ends_at': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
            'reason': forms.Textarea(attrs={'rows': 3}),
        }

    def __init__(self, *args, quiz, **kwargs):
        self.quiz = quiz
        super().__init__(*args, **kwargs)
        self.fields['division'].queryset = Division.objects.filter(
            college=quiz.college,
            program_class_id=quiz.course_offering.program_class_id,
            academic_year_id=quiz.course_offering.academic_year_id,
        )

    def clean(self):
        cleaned = super().clean()
        ends_at = cleaned.get('new_ends_at')
        division = cleaned.get('division')
        if ends_at:
            current_deadline = self.quiz.ends_at
            if division:
                latest_extension = QuizExtension.objects.filter(
                    quiz=self.quiz,
                ).filter(
                    Q(division__isnull=True) | Q(division=division)
                ).order_by('-new_ends_at').first()
                if latest_extension:
                    current_deadline = max(current_deadline, latest_extension.new_ends_at)
            if ends_at <= current_deadline:
                self.add_error(
                    'new_ends_at',
                    "The extension must end after the selected group's current deadline.",
                )
        return cleaned
