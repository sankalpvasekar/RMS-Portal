import random
import uuid
import unicodedata
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.utils import timezone
from config.tenant_context import get_current_database_alias, tenant_atomic

from ..models import (
    CourseEnrollment, CourseOffering, FacultyCourseAssignment,
    StudentProfile,
)
from .models import (
    AttemptAnswer, AttemptQuestion, QuestionBankQuestion, QuestionVersion,
    QuestionOption, Quiz, QuizAttempt, QuizExtension, QuizMonitoringEvent,
    QuizRetakeGrant, QuizNotification, QuizPublicationEvent, QuizQuestion,
    QuizResult,
)


def _snapshot_question(question):
    return {
        'bank_question_id': question.id,
        'version': question.version,
        'type': question.question_type,
        'prompt': question.prompt,
        'explanation': question.explanation,
        'accepted_answers': list(question.accepted_answers or []),
        'case_sensitive': question.case_sensitive,
        'options': [
            {'text': option.text, 'is_correct': option.is_correct}
            for option in question.options.order_by('sequence')
        ],
    }


@tenant_atomic
def save_bank_question(form, faculty, college):
    question = form.save(commit=False)
    if question.pk:
        question = QuestionBankQuestion.objects.using(get_current_database_alias()).select_for_update().get(
            pk=question.pk, owner=faculty, college=college,
        )
        question.subject = form.cleaned_data['subject']
        question.unit = form.cleaned_data.get('unit')
        question.topic = form.cleaned_data.get('topic')
        question.question_type = form.cleaned_data['question_type']
        question.prompt = form.cleaned_data['prompt']
        question.explanation = form.cleaned_data['explanation']
        question.case_sensitive = form.cleaned_data['case_sensitive']
        old_snapshot = _snapshot_question(question)
        QuestionVersion.objects.using(get_current_database_alias()).get_or_create(
            question=question, version_number=question.version,
            defaults={'snapshot': old_snapshot, 'changed_by': faculty},
        )
        question.version += 1
    else:
        question.college = college
        question.owner = faculty
    question.accepted_answers = form.cleaned_data['accepted_answers']
    question.full_clean()
    question.save()
    QuestionOption.objects.using(get_current_database_alias()).filter(question=question).delete()
    for sequence, text in enumerate(form.cleaned_data['parsed_options'], start=1):
        QuestionOption.objects.using(get_current_database_alias()).create(
            question=question, text=text, sequence=sequence,
            is_correct=sequence in form.cleaned_data['parsed_correct'],
        )
    QuestionVersion.objects.using(get_current_database_alias()).get_or_create(
        question=question, version_number=question.version,
        defaults={'snapshot': _snapshot_question(question), 'changed_by': faculty},
    )
    return question


@tenant_atomic
def save_quiz_form(form, faculty, college, *, instance=None):
    quiz = form.save(commit=False)
    quiz.college = college
    quiz.faculty_owner = faculty
    quiz.question_distribution = form.cleaned_data.get('parsed_distribution', [])
    password = form.cleaned_data.get('password', '')
    if form.cleaned_data.get('clear_password'):
        quiz.set_password('')
    elif password:
        quiz.set_password(password)
    elif not quiz.pk:
        quiz.password_hash = ''
    quiz.full_clean()
    if quiz.pk:
        Quiz.objects.using(get_current_database_alias()).select_for_update().get(
            pk=quiz.pk, college=college, faculty_owner=faculty,
        )
        if QuizAttempt.objects.using(get_current_database_alias()).filter(quiz_id=quiz.pk).exists():
            raise ValidationError('Quiz configuration cannot change after an attempt has started.')
    old_status = instance.status if instance and instance.pk else None
    quiz.save()
    quiz.manual_questions.all().delete()
    if quiz.selection_mode == Quiz.Selection.MANUAL:
        for sequence, question in enumerate(form.cleaned_data['manual_questions'], start=1):
            QuizQuestion.objects.using(get_current_database_alias()).create(
                quiz=quiz, question=question, sequence=sequence, points=1,
            )
    if quiz.status in (Quiz.Status.PUBLISHED, Quiz.Status.SCHEDULED) and old_status not in (
        Quiz.Status.PUBLISHED, Quiz.Status.SCHEDULED,
    ):
        notify_new_quiz(quiz)
    return quiz


def _faculty_offering_ids(faculty, college):
    assigned = FacultyCourseAssignment.objects.filter(
        faculty=faculty, offering__college=college,
    ).values_list('offering_id', flat=True)
    return CourseOffering.objects.filter(
        college=college, is_active=True,
    ).filter(Q(faculty_owner_id=faculty.id) | Q(id__in=assigned)).values_list('id', flat=True)


def faculty_quiz(quiz_id, faculty, college, *, lock=False):
    query = Quiz.objects.select_related('course_offering', 'faculty_owner')
    if lock:
        query = query.select_for_update()
    quiz = query.filter(
        id=quiz_id, college=college, faculty_owner=faculty,
        course_offering_id__in=_faculty_offering_ids(faculty, college),
    ).first()
    if quiz is None:
        raise PermissionDenied
    return quiz


def _is_enrolled(student, offering):
    return CourseEnrollment.objects.filter(
        offering=offering, is_active=True,
    ).filter(
        Q(student_profile=student) |
        Q(student_profile__isnull=True, student_id=student.account_id)
    ).exists()


def student_quiz(quiz_id, student, college):
    quiz = Quiz.objects.select_related('course_offering', 'faculty_owner').filter(
        id=quiz_id, college=college,
        status__in=(Quiz.Status.PUBLISHED, Quiz.Status.SCHEDULED, Quiz.Status.ARCHIVED),
        course_offering__college=college, course_offering__is_active=True,
    ).first()
    if quiz is None or student.account.college_id != college.id:
        raise PermissionDenied
    if not _is_enrolled(student, quiz.course_offering):
        raise PermissionDenied
    if quiz.status == Quiz.Status.ARCHIVED and not (
        QuizAttempt.objects.filter(quiz=quiz, student=student).exists()
        or QuizResult.objects.filter(quiz=quiz, student=student).exists()
    ):
        raise PermissionDenied
    if not quiz.course_offering.is_available():
        raise PermissionDenied
    return quiz


def _eligible_questions(quiz, *, unit_id=None, topic_id=None):
    questions = QuestionBankQuestion.objects.filter(
        college=quiz.college, owner=quiz.faculty_owner,
        subject_id=quiz.course_offering.subject_id, is_archived=False,
    ).select_for_update().prefetch_related('options')
    if unit_id is not None:
        questions = questions.filter(unit_id=unit_id)
    elif quiz.unit_id:
        questions = questions.filter(unit_id=quiz.unit_id)
    if topic_id is not None:
        questions = questions.filter(topic_id=topic_id)
    elif quiz.topic_id:
        questions = questions.filter(topic_id=quiz.topic_id)
    return questions


def _select_questions(quiz, seed):
    if quiz.selection_mode == Quiz.Selection.MANUAL:
        selected = list(QuizQuestion.objects.filter(
            quiz=quiz,
            question__owner=quiz.faculty_owner,
            question__college=quiz.college,
            question__subject_id=quiz.course_offering.subject_id,
        ).select_related('question').prefetch_related('question__options').order_by('sequence'))
        if not selected:
            raise ValidationError('The quiz has no available manual questions.')
        list(QuestionBankQuestion.objects.select_for_update().filter(
            id__in=[item.question_id for item in selected]
        ).order_by('id'))
        questions = [(item.question, item.points) for item in selected]
    else:
        rng = random.Random(seed.hex)
        questions = []
        distribution = quiz.question_distribution or []
        if distribution:
            selected_ids = set()
            for row in distribution:
                pool = list(_eligible_questions(
                    quiz, unit_id=row['unit_id'], topic_id=row.get('topic_id')
                ).exclude(id__in=selected_ids))
                count = int(row['count'])
                if len(pool) < count:
                    raise ValidationError(
                        'A random question distribution has insufficient unique questions.'
                    )
                chosen = rng.sample(pool, count)
                selected_ids.update(question.id for question in chosen)
                questions.extend((question, 1) for question in chosen)
        else:
            pool = list(_eligible_questions(quiz))
            if len(pool) < quiz.random_question_count:
                raise ValidationError('The private question bank has too few questions for this quiz.')
            questions = [(question, 1) for question in rng.sample(pool, quiz.random_question_count)]
    if quiz.shuffle_questions:
        random.Random(seed.hex + 'questions').shuffle(questions)
    if not questions:
        raise ValidationError('The quiz must contain at least one question.')
    return questions


def _effective_closing(quiz, student):
    return quiz.closing_time_for(student)


@tenant_atomic
def start_attempt(quiz_id, student, college, *, password='', now=None):
    now = now or timezone.now()
    quiz = student_quiz(quiz_id, student, college)
    quiz = Quiz.objects.using(get_current_database_alias()).select_for_update().get(pk=quiz.pk)
    if quiz.status == Quiz.Status.ARCHIVED:
        raise ValidationError('Archived quizzes do not accept new attempts.')
    if now < quiz.starts_at:
        raise ValidationError('This quiz is not open yet.')
    closing = _effective_closing(quiz, student)
    if now >= closing:
        raise ValidationError('The quiz has closed.')
    if quiz.password_hash and not quiz.check_password(password):
        raise ValidationError('The quiz password is incorrect.')

    active = QuizAttempt.objects.using(get_current_database_alias()).select_for_update().filter(
        quiz=quiz, student=student, state=QuizAttempt.State.IN_PROGRESS,
    ).first()
    if active:
        if now >= min(active.expires_at, closing):
            return _submit_locked(active, now, expired=True)
        return active

    attempts = list(QuizAttempt.objects.using(get_current_database_alias()).select_for_update().filter(
        quiz=quiz, student=student,
    ).order_by('attempt_number'))
    grant = None
    limit_reached = quiz.attempt_limit and len(attempts) >= quiz.attempt_limit
    if limit_reached:
        if QuizResult.objects.filter(quiz=quiz, student=student).exists():
            raise ValidationError('A published result prevents additional attempts.')
        grant = QuizRetakeGrant.objects.using(get_current_database_alias()).select_for_update().filter(
            quiz=quiz, student=student, consumed_at__isnull=True,
        ).order_by('created_at').first()
        if grant is None:
            raise ValidationError('The allowed number of attempts has been used.')
    if QuizResult.objects.filter(quiz=quiz, student=student).exists():
        raise ValidationError('This quiz result has already been published.')

    number = (attempts[-1].attempt_number if attempts else 0) + 1
    seed = uuid.uuid4()
    selected = _select_questions(quiz, seed)
    expiry = min(now + timedelta(minutes=quiz.duration_minutes), closing)
    attempt = QuizAttempt.objects.using(get_current_database_alias()).create(
        quiz=quiz, student=student, attempt_number=number,
        started_at=now, expires_at=expiry, random_seed=seed, retake_grant=grant,
    )
    if grant:
        grant.consumed_at = now
        grant.save(update_fields=['consumed_at'])
    for sequence, (question, points) in enumerate(selected, start=1):
        snapshot = _snapshot_question(question)
        option_order = list(range(len(snapshot['options'])))
        if quiz.shuffle_options:
            random.Random(f'{seed.hex}:{sequence}:options').shuffle(option_order)
        attempt_question = AttemptQuestion.objects.using(get_current_database_alias()).create(
            attempt=attempt, bank_question=question, sequence=sequence,
            points=points, question_snapshot=snapshot, option_order=option_order,
        )
        AttemptAnswer.objects.using(get_current_database_alias()).create(attempt_question=attempt_question)
    return attempt


def _normalized_text(value, case_sensitive=False):
    value = unicodedata.normalize('NFKC', str(value)).strip()
    return value if case_sensitive else value.casefold()


def _grade_objective(attempt_question, answer):
    snapshot = attempt_question.question_snapshot
    kind = snapshot['type']
    if kind in (QuestionBankQuestion.Type.SINGLE, QuestionBankQuestion.Type.TRUE_FALSE):
        try:
            selected = {int(answer)}
        except (TypeError, ValueError):
            selected = set()
        correct = {
            index for index, option in enumerate(snapshot['options']) if option['is_correct']
        }
        return selected == correct
    if kind == QuestionBankQuestion.Type.MULTIPLE:
        try:
            selected = {int(value) for value in answer}
        except (TypeError, ValueError):
            selected = set()
        correct = {
            index for index, option in enumerate(snapshot['options']) if option['is_correct']
        }
        return selected == correct
    if kind == QuestionBankQuestion.Type.FILL_BLANK:
        accepted = snapshot.get('accepted_answers') or []
        case_sensitive = snapshot.get('case_sensitive', False)
        candidate = _normalized_text(answer or '', case_sensitive)
        return bool(candidate) and any(
            candidate == _normalized_text(value, case_sensitive) for value in accepted
        )
    return None


@tenant_atomic
def save_answer(attempt_id, student, question_sequence, answer, *, now=None):
    now = now or timezone.now()
    attempt = QuizAttempt.objects.using(get_current_database_alias()).select_for_update().select_related(
        'quiz', 'student__account'
    ).filter(pk=attempt_id, student=student).first()
    if attempt is None:
        raise PermissionDenied
    if attempt.quiz.college_id != student.account.college_id:
        raise PermissionDenied
    if attempt.state != QuizAttempt.State.IN_PROGRESS:
        raise ValidationError('This attempt is no longer in progress.')
    closing = min(attempt.expires_at, attempt.quiz.closing_time_for(student))
    if now >= closing:
        _submit_locked(attempt, now, expired=True)
        return None
    target = AttemptQuestion.objects.using(get_current_database_alias()).select_related(
        'attempt__quiz'
    ).filter(attempt=attempt, sequence=question_sequence).first()
    if target is None:
        raise PermissionDenied
    if attempt.quiz.navigation == Quiz.Navigation.SEQUENTIAL:
        earlier_unanswered = AttemptQuestion.objects.using(get_current_database_alias()).filter(
            attempt=attempt, sequence__lt=question_sequence, answer__answer__isnull=True,
        ).exists()
        if earlier_unanswered:
            raise PermissionDenied
    kind = target.question_snapshot['type']
    options_count = len(target.question_snapshot['options'])
    if kind != QuestionBankQuestion.Type.MULTIPLE and isinstance(answer, list):
        if len(answer) > 1:
            raise ValidationError('Submit only one answer for this question.')
        answer = answer[0] if answer else ''
    if kind in (QuestionBankQuestion.Type.SINGLE, QuestionBankQuestion.Type.TRUE_FALSE):
        if answer in ('', None):
            answer = None
        else:
            try:
                answer = int(answer)
            except (TypeError, ValueError):
                raise ValidationError('Select one of the displayed options.')
            if answer < 0 or answer >= options_count:
                raise ValidationError('Select one of the displayed options.')
    elif kind == QuestionBankQuestion.Type.MULTIPLE:
        if not isinstance(answer, list):
            raise ValidationError('Select zero or more displayed options.')
        try:
            answer = sorted({int(item) for item in answer})
        except (TypeError, ValueError):
            raise ValidationError('Select valid displayed options.')
        if any(index < 0 or index >= options_count for index in answer):
            raise ValidationError('Select valid displayed options.')
    elif kind in (QuestionBankQuestion.Type.FILL_BLANK, QuestionBankQuestion.Type.SHORT):
        if not isinstance(answer, str) or len(answer) > 5000:
            raise ValidationError('Enter an answer of no more than 5000 characters.')
    result = target.answer
    result.answer = answer
    result.is_correct = _grade_objective(target, answer)
    result.points_awarded = target.points if result.is_correct else 0
    result.graded_at = now if result.is_correct is not None else None
    result.save()
    return result


def _submit_locked(attempt, now, *, expired=False):
    if attempt.state != QuizAttempt.State.IN_PROGRESS:
        return attempt
    questions = list(AttemptQuestion.objects.using(get_current_database_alias()).filter(
        attempt=attempt
    ).select_related('answer'))
    earned = sum((item.answer.points_awarded for item in questions), start=0)
    possible = sum((item.points for item in questions), start=0)
    complete = True
    for item in questions:
        if item.question_snapshot['type'] == QuestionBankQuestion.Type.SHORT:
            if item.answer.answer is None:
                item.answer.points_awarded = 0
                item.answer.save(update_fields=['points_awarded'])
            if item.answer.graded_at is None:
                complete = False
        elif item.answer.answer is None:
            item.answer.points_awarded = 0
            item.answer.is_correct = False
            item.answer.save(update_fields=['points_awarded', 'is_correct'])
    earned = sum((item.answer.points_awarded for item in questions), start=0)
    attempt.earned_points = earned
    attempt.possible_points = possible
    attempt.evaluation_complete = complete
    attempt.state = QuizAttempt.State.EXPIRED if expired else QuizAttempt.State.SUBMITTED
    attempt.submitted_at = now
    attempt.auto_submitted = expired
    attempt.save(update_fields=(
        'earned_points', 'possible_points', 'evaluation_complete', 'state',
        'submitted_at', 'auto_submitted',
    ))
    return attempt


@tenant_atomic
def submit_attempt(attempt_id, student, *, now=None, submission_key=None):
    now = now or timezone.now()
    attempt = QuizAttempt.objects.using(get_current_database_alias()).select_for_update().filter(
        pk=attempt_id, student=student,
    ).first()
    if attempt is None:
        raise PermissionDenied
    if attempt.quiz.college_id != student.account.college_id:
        raise PermissionDenied
    if submission_key and str(attempt.submission_key) != str(submission_key):
        raise PermissionDenied
    expired = now >= min(attempt.expires_at, attempt.quiz.closing_time_for(student))
    return _submit_locked(attempt, now, expired=expired)


@tenant_atomic
def submit_expired_attempts(*, now=None):
    now = now or timezone.now()
    submitted = 0
    attempts = QuizAttempt.objects.using(get_current_database_alias()).select_for_update().filter(
        state=QuizAttempt.State.IN_PROGRESS,
    )
    for attempt in attempts.select_related('quiz', 'student__division'):
        if now >= min(attempt.expires_at, attempt.quiz.closing_time_for(attempt.student)):
            _submit_locked(attempt, now, expired=True)
            submitted += 1
    return submitted


def record_tab_switch(attempt, student):
    if (
        attempt.student_id != student.id
        or attempt.quiz.college_id != student.account.college_id
        or attempt.quiz.monitoring != Quiz.Monitoring.TAB_SWITCH
    ):
        raise PermissionDenied
    if attempt.state != QuizAttempt.State.IN_PROGRESS:
        return None
    return QuizMonitoringEvent.objects.using(get_current_database_alias()).create(attempt=attempt)


@tenant_atomic
def grade_short_answer(attempt_answer_id, faculty, college, points, feedback=''):
    answer_scope = AttemptAnswer.objects.using(get_current_database_alias()).filter(
        pk=attempt_answer_id,
        attempt_question__attempt__quiz__college=college,
        attempt_question__attempt__quiz__faculty_owner=faculty,
    ).values_list(
        'attempt_question__attempt__quiz_id',
        'attempt_question__attempt_id',
    ).first()
    if answer_scope is None:
        raise PermissionDenied
    quiz_id, attempt_id = answer_scope
    Quiz.objects.using(get_current_database_alias()).select_for_update().get(
        pk=quiz_id, college=college, faculty_owner=faculty
    )
    attempt = QuizAttempt.objects.using(get_current_database_alias()).select_for_update().select_related(
        'quiz', 'student'
    ).get(pk=attempt_id, quiz_id=quiz_id)
    answer = AttemptAnswer.objects.using(get_current_database_alias()).select_for_update().select_related(
        'attempt_question'
    ).get(pk=attempt_answer_id, attempt_question__attempt=attempt)
    if attempt.state == QuizAttempt.State.IN_PROGRESS:
        raise ValidationError('Answers can be graded only after submission.')
    if QuizResult.objects.filter(quiz=attempt.quiz, student=attempt.student).exists():
        raise ValidationError('Published quiz marks cannot be changed.')
    if answer.attempt_question.question_snapshot['type'] != QuestionBankQuestion.Type.SHORT:
        raise ValidationError('Only short answers require manual grading.')
    if points < 0 or points > answer.attempt_question.points:
        raise ValidationError('Awarded points must be within the question point limit.')
    answer.points_awarded = points
    answer.feedback = feedback
    answer.graded_by = faculty
    answer.graded_at = timezone.now()
    answer.is_correct = points == answer.attempt_question.points
    answer.save()
    items = list(AttemptQuestion.objects.using(get_current_database_alias()).filter(
        attempt=attempt
    ).select_related('answer'))
    attempt.earned_points = sum((item.answer.points_awarded for item in items), start=0)
    attempt.evaluation_complete = all(
        item.question_snapshot['type'] != QuestionBankQuestion.Type.SHORT
        or item.answer.graded_at is not None for item in items
    )
    attempt.save(update_fields=['earned_points', 'evaluation_complete'])
    return attempt


def _selected_result_attempt(quiz, student):
    if QuizAttempt.objects.filter(
        quiz=quiz, student=student, state=QuizAttempt.State.IN_PROGRESS,
    ).exists():
        return None
    attempts = QuizAttempt.objects.filter(
        quiz=quiz, student=student,
        state__in=(QuizAttempt.State.SUBMITTED, QuizAttempt.State.EXPIRED),
    )
    if quiz.score_mode == Quiz.ScoreMode.LATEST:
        latest = attempts.order_by('-attempt_number').first()
        return latest if latest and latest.evaluation_complete else None
    if attempts.filter(evaluation_complete=False).exists():
        return None
    return attempts.order_by('-earned_points', '-attempt_number').first()


def _publish_result(event, quiz, student, publisher):
    if QuizResult.objects.filter(quiz=quiz, student=student).exists():
        return None
    attempt = _selected_result_attempt(quiz, student)
    if attempt is None:
        return None
    result = QuizResult.objects.using(get_current_database_alias()).create(
        quiz=quiz, student=student, attempt=attempt,
        earned_points=attempt.earned_points,
        possible_points=attempt.possible_points,
        published_by=publisher, publication_event=event,
    )
    QuizNotification.objects.using(get_current_database_alias()).get_or_create(
        recipient=student, quiz=quiz, event_key=f'result:{event.id}',
        defaults={
            'college': quiz.college,
            'notification_type': QuizNotification.Type.RESULT,
            'message': f'Results are available for {quiz.title}.',
        },
    )
    return result


@tenant_atomic
def publish_results(quiz_id, faculty, college, *, student_ids=None, confirmation=''):
    quiz = faculty_quiz(quiz_id, faculty, college, lock=True)
    if confirmation != 'PUBLISH':
        raise ValidationError('Type PUBLISH to confirm result publication.')
    scope = (
        QuizPublicationEvent.Scope.INDIVIDUAL
        if student_ids is not None else QuizPublicationEvent.Scope.ALL
    )
    if student_ids is not None:
        students = list(StudentProfile.objects.using(get_current_database_alias()).filter(
            id__in=student_ids, account__college=college,
        ))
        if len(students) != len(set(student_ids)):
            raise PermissionDenied
        if any(not _is_enrolled(student, quiz.course_offering) for student in students):
            raise PermissionDenied
    else:
        enrolled_ids = CourseEnrollment.objects.using(get_current_database_alias()).filter(
            offering=quiz.course_offering, is_active=True,
        ).values_list('student_profile_id', flat=True)
        legacy_ids = CourseEnrollment.objects.using(get_current_database_alias()).filter(
            offering=quiz.course_offering, is_active=True,
            student_profile__isnull=True,
        ).values_list('student_id', flat=True)
        students = list(StudentProfile.objects.using(get_current_database_alias()).filter(
            account__college=college,
        ).filter(Q(id__in=enrolled_ids) | Q(account_id__in=legacy_ids)).distinct())
    eligible = [
        student for student in students
        if _selected_result_attempt(quiz, student) is not None
        and not QuizResult.objects.filter(quiz=quiz, student=student).exists()
    ]
    if not eligible:
        raise ValidationError('No fully evaluated unpublished results are available.')
    event = QuizPublicationEvent.objects.using(get_current_database_alias()).create(
        quiz=quiz, scope=scope, published_by=faculty,
        published_student_ids=[student.id for student in eligible],
        confirmation_text='PUBLISH',
    )
    results = [
        _publish_result(event, quiz, student, faculty) for student in eligible
    ]
    return [result for result in results if result]


@tenant_atomic
def grant_retake(quiz_id, faculty, college, student, reason):
    quiz = faculty_quiz(quiz_id, faculty, college, lock=True)
    if quiz.status == Quiz.Status.ARCHIVED:
        raise ValidationError('Archived quizzes cannot receive special retakes.')
    if QuizResult.objects.filter(quiz=quiz).exists():
        raise ValidationError('Special retakes must be granted before result publication.')
    if student.account.college_id != college.id or not _is_enrolled(student, quiz.course_offering):
        raise PermissionDenied
    if not reason.strip():
        raise ValidationError('A reason is required for a special retake.')
    if QuizAttempt.objects.filter(
        quiz=quiz, student=student, state=QuizAttempt.State.IN_PROGRESS
    ).exists():
        raise ValidationError('The student already has an active attempt.')
    if not QuizAttempt.objects.filter(quiz=quiz, student=student).exists():
        raise ValidationError('A retake can be granted only after an attempt.')
    grant = QuizRetakeGrant.objects.using(get_current_database_alias()).create(
        quiz=quiz, student=student, granted_by=faculty, reason=reason.strip(),
    )
    QuizNotification.objects.using(get_current_database_alias()).create(
        college=college, recipient=student, quiz=quiz,
        notification_type=QuizNotification.Type.RETAKE,
        event_key=f'retake:{grant.id}',
        message=f'A special retake was granted for {quiz.title}.',
    )
    return grant


@tenant_atomic
def extend_quiz(quiz_id, faculty, college, new_ends_at, reason, division=None):
    quiz = faculty_quiz(quiz_id, faculty, college, lock=True)
    if quiz.status == Quiz.Status.ARCHIVED:
        raise ValidationError('Archived quizzes cannot be extended.')
    previous_deadline = quiz.ends_at
    if division:
        latest_extension = QuizExtension.objects.using(get_current_database_alias()).filter(
            quiz=quiz,
        ).filter(
            Q(division__isnull=True) | Q(division=division)
        ).order_by('-new_ends_at').first()
        if latest_extension:
            previous_deadline = max(previous_deadline, latest_extension.new_ends_at)
    if not reason.strip() or new_ends_at <= previous_deadline:
        raise ValidationError('Provide a reason and a new closing time later than the current close.')
    if division and (
        division.college_id != college.id
        or division.program_class_id != quiz.course_offering.program_class_id
        or division.academic_year_id != quiz.course_offering.academic_year_id
    ):
        raise PermissionDenied
    extension = QuizExtension.objects.using(get_current_database_alias()).create(
        quiz=quiz, division=division, previous_ends_at=previous_deadline,
        new_ends_at=new_ends_at, reason=reason.strip(), extended_by=faculty,
    )
    if division is None:
        quiz.ends_at = new_ends_at
        quiz.save(update_fields=['ends_at', 'updated_at'])
    active = QuizAttempt.objects.using(get_current_database_alias()).select_for_update().filter(
        quiz=quiz, state=QuizAttempt.State.IN_PROGRESS,
        expires_at__gt=timezone.now(),
    )
    if division:
        active = active.filter(student__division=division)
        enrollments = CourseEnrollment.objects.using(get_current_database_alias()).filter(
            offering=quiz.course_offering, is_active=True,
        )
        profile_ids = enrollments.exclude(
            student_profile__isnull=True
        ).values_list('student_profile_id', flat=True)
        legacy_ids = enrollments.filter(
            student_profile__isnull=True
        ).values_list('student_id', flat=True)
        recipients = StudentProfile.objects.using(get_current_database_alias()).filter(
            division=division, account__college=college,
        ).filter(Q(id__in=profile_ids) | Q(account_id__in=legacy_ids)).distinct()
    else:
        enrollments = CourseEnrollment.objects.using(get_current_database_alias()).filter(
            offering=quiz.course_offering, is_active=True,
        )
        profile_ids = enrollments.exclude(
            student_profile__isnull=True
        ).values_list('student_profile_id', flat=True)
        legacy_ids = enrollments.filter(
            student_profile__isnull=True
        ).values_list('student_id', flat=True)
        recipients = StudentProfile.objects.using(get_current_database_alias()).filter(
            account__college=college,
        ).filter(Q(id__in=profile_ids) | Q(account_id__in=legacy_ids)).distinct()
    for attempt in active:
        attempt.expires_at = min(
            attempt.started_at + timedelta(minutes=quiz.duration_minutes), new_ends_at
        )
        attempt.save(update_fields=['expires_at'])
    for student in recipients:
        QuizNotification.objects.using(get_current_database_alias()).get_or_create(
            recipient=student, quiz=quiz, event_key=f'extension:{extension.id}',
            defaults={
                'college': college,
                'notification_type': QuizNotification.Type.EXTENSION,
                'message': f'The deadline for {quiz.title} was extended.',
            },
        )
    return extension


def notify_new_quiz(quiz):
    enrollments = CourseEnrollment.objects.filter(
        offering=quiz.course_offering, is_active=True,
    )
    student_ids = set(enrollments.exclude(
        student_profile__isnull=True
    ).values_list('student_profile_id', flat=True))
    account_ids = enrollments.filter(
        student_profile__isnull=True
    ).values_list('student_id', flat=True)
    student_ids.update(StudentProfile.objects.filter(
        account_id__in=account_ids
    ).values_list('id', flat=True))
    notifications = [
        QuizNotification(
            college=quiz.college, recipient_id=student_id, quiz=quiz,
            notification_type=QuizNotification.Type.NEW_QUIZ,
            event_key='new_quiz',
            message=f'A new quiz is available: {quiz.title}.',
        )
        for student_id in student_ids
    ]
    QuizNotification.objects.using(get_current_database_alias()).bulk_create(
        notifications, ignore_conflicts=True
    )


def performance_data(quiz):
    attempts = QuizAttempt.objects.filter(
        quiz=quiz, state__in=(QuizAttempt.State.SUBMITTED, QuizAttempt.State.EXPIRED)
    ).select_related('student__account')
    rows = []
    enrollments = CourseEnrollment.objects.filter(
        offering=quiz.course_offering, is_active=True,
    )
    profile_ids = enrollments.exclude(
        student_profile__isnull=True
    ).values_list('student_profile_id', flat=True)
    legacy_ids = enrollments.filter(
        student_profile__isnull=True
    ).values_list('student_id', flat=True)
    students = StudentProfile.objects.filter(
        Q(id__in=profile_ids) | Q(account_id__in=legacy_ids)
    ).distinct().select_related('account')
    for student in students:
        selected = _selected_result_attempt(quiz, student)
        rows.append({
            'student': student,
            'attempts': attempts.filter(student=student).count(),
            'attempt': selected,
            'completed': bool(selected),
        })
    return rows


def question_analysis(quiz):
    grouped = {}
    answers = AttemptAnswer.objects.filter(
        attempt_question__attempt__quiz=quiz,
        attempt_question__attempt__state__in=(
            QuizAttempt.State.SUBMITTED, QuizAttempt.State.EXPIRED,
        ),
    ).select_related('attempt_question__bank_question')
    for answer in answers:
        question = answer.attempt_question
        key = question.bank_question_id
        grouped.setdefault(key, {
            'question': question, 'responses': 0, 'correct': 0,
            'points': 0, 'points_max': 0,
        })
        stats = grouped[key]
        stats['responses'] += 1
        stats['points'] += answer.points_awarded
        stats['points_max'] += question.points
        if answer.is_correct:
            stats['correct'] += 1
    rows = []
    for stats in grouped.values():
        rows.append({
            'question': stats['question'],
            'responses': stats['responses'],
            'correct': stats['correct'],
            'average_points': stats['points'] / stats['responses'],
            'possible_points': stats['points_max'] / stats['responses'],
        })
    return rows


def class_statistics(quiz):
    statistics = {}
    for row in performance_data(quiz):
        profile = row['student']
        division = profile.division.name
        key = (profile.program_class.name, division)
        entry = statistics.setdefault(key, {
            'program_class': key[0], 'division': key[1],
            'students': 0, 'completed': 0, 'attempts': 0,
            'scores': [], 'possible_points': [],
        })
        entry['students'] += 1
        entry['attempts'] += row['attempts']
        if row['attempt']:
            entry['completed'] += 1
            entry['scores'].append(row['attempt'].earned_points)
            entry['possible_points'].append(row['attempt'].possible_points)
    result = []
    for entry in statistics.values():
        result.append({
            'program_class': entry['program_class'],
            'division': entry['division'],
            'students': entry['students'],
            'completed': entry['completed'],
            'attempts': entry['attempts'],
            'average_points': (
                sum(entry['scores'], start=0) / len(entry['scores'])
                if entry['scores'] else 0
            ),
            'average_possible': (
                sum(entry['possible_points'], start=0) / len(entry['possible_points'])
                if entry['possible_points'] else 0
            ),
        })
    return result


def unit_topic_analysis(quiz):
    groups = {}
    answers = AttemptAnswer.objects.filter(
        attempt_question__attempt__quiz=quiz,
        attempt_question__attempt__state__in=(
            QuizAttempt.State.SUBMITTED, QuizAttempt.State.EXPIRED,
        ),
    ).select_related(
        'attempt_question__bank_question__unit',
        'attempt_question__bank_question__topic',
        'attempt_question',
    )
    for answer in answers:
        question = answer.attempt_question.bank_question
        key = (
            question.unit.title if question.unit_id else 'Unassigned unit',
            question.topic.title if question.topic_id else 'Unassigned topic',
        )
        entry = groups.setdefault(key, {
            'unit': key[0], 'topic': key[1],
            'responses': 0, 'correct': 0, 'earned': 0, 'possible': 0,
        })
        entry['responses'] += 1
        entry['earned'] += answer.points_awarded
        entry['possible'] += answer.attempt_question.points
        if answer.is_correct:
            entry['correct'] += 1
    return [
        {
            **entry,
            'average_points': entry['earned'] / entry['responses'],
            'average_possible': entry['possible'] / entry['responses'],
        }
        for entry in groups.values()
    ]
