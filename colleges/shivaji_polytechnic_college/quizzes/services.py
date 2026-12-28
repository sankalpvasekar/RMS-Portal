import io
import random
import uuid
import unicodedata
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.utils import timezone
from config.tenant_context import get_current_database_alias, tenant_atomic

from ..models import (
    CollegeAccount, CourseEnrollment, CourseOffering, FacultyCourseAssignment,
    StudentProfile, StudentTermEnrollment,
)
from .models import (
    AttemptAnswer, AttemptQuestion, QuestionBankQuestion, QuestionVersion,
    QuestionOption, Quiz, QuizAttempt, QuizAuditLog, QuizExtension,
    QuizMonitoringEvent, QuizRetakeGrant, QuizNotification,
    QuizPublicationEvent, QuizQuestion, QuizResult, QuizSection,
)

MANUAL_QUESTION_TYPES = (
    QuestionBankQuestion.Type.SHORT,
    QuestionBankQuestion.Type.DESCRIPTIVE,
)


def _snapshot_question(question):
    image_url = ''
    try:
        if question.image:
            image_url = question.image.url
    except ValueError:
        image_url = ''
    return {
        'bank_question_id': question.id,
        'version': question.version,
        'type': question.question_type,
        'difficulty': question.difficulty,
        'prompt': question.prompt,
        'image_url': image_url,
        'explanation': question.explanation,
        'allow_partial_credit': bool(question.allow_partial_credit),
        'negative_marks': str(question.negative_marks or 0),
        'accepted_answers': list(question.accepted_answers or []),
        'case_sensitive': question.case_sensitive,
        'options': [
            {'id': option.id, 'text': option.text, 'is_correct': option.is_correct}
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
        question.difficulty = form.cleaned_data.get('difficulty') or QuestionBankQuestion.Difficulty.MEDIUM
        question.default_marks = form.cleaned_data.get('default_marks') or Decimal('1')
        question.negative_marks = form.cleaned_data.get('negative_marks') or Decimal('0')
        question.allow_partial_credit = bool(form.cleaned_data.get('allow_partial_credit'))
        question.prompt = form.cleaned_data['prompt']
        if form.cleaned_data.get('image'):
            question.image = form.cleaned_data['image']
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
    if not quiz.pk or not quiz.faculty_owner_id:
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
            pk=quiz.pk, college=college,
        )
        has_attempts = QuizAttempt.objects.using(get_current_database_alias()).filter(quiz_id=quiz.pk).exists()
        if has_attempts and not form.cleaned_data.get('preserve_manual_questions'):
            raise ValidationError('Quiz configuration cannot change after an attempt has started.')
        if has_attempts and instance is not None:
            quiz.default_marks = instance.default_marks
    old_status = instance.status if instance and instance.pk else None
    quiz.save()
    if quiz.pk and form.cleaned_data.get('preserve_manual_questions'):
        active_attempts = QuizAttempt.objects.using(get_current_database_alias()).select_for_update().filter(
            quiz=quiz, state=QuizAttempt.State.IN_PROGRESS,
        )
        for active_att in active_attempts:
            new_exp = min(
                active_att.started_at + timedelta(minutes=quiz.duration_minutes),
                quiz.closing_time_for(active_att.student),
            )
            if new_exp > active_att.expires_at:
                active_att.expires_at = new_exp
                active_att.save(update_fields=['expires_at'])
    if not form.cleaned_data.get('preserve_manual_questions'):
        existing_meta = {
            qq.question_id: (qq.points, qq.uses_default_marks, qq.negative_marks, qq.section)
            for qq in quiz.manual_questions.select_related('section')
        }
        quiz.manual_questions.all().delete()
        if quiz.selection_mode == Quiz.Selection.MANUAL:
            default_pts = quiz.default_marks or Decimal('1')
            for sequence, question in enumerate(form.cleaned_data['manual_questions'], start=1):
                if question.id in existing_meta:
                    pts, uses_def, neg, sec = existing_meta[question.id]
                    if uses_def:
                        pts = default_pts
                else:
                    pts, uses_def, neg, sec = default_pts, True, question.negative_marks or Decimal('0'), None
                QuizQuestion.objects.using(get_current_database_alias()).create(
                    quiz=quiz, question=question, sequence=sequence,
                    points=pts, uses_default_marks=uses_def, negative_marks=neg, section=sec,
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
    qs = query.filter(id=quiz_id, college=college)
    if faculty.role == CollegeAccount.Role.ADMIN:
        quiz = qs.first()
    elif faculty.role == CollegeAccount.Role.HOD:
        quiz = qs.filter(course_offering__department_id=faculty.department_id).first()
    else:
        quiz = qs.filter(
            faculty_owner=faculty,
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
    default_pts = quiz.default_marks or Decimal('1')
    sections = list(quiz.sections.order_by('sequence', 'id'))
    if sections:
        rng = random.Random(seed.hex)
        questions = []
        used_ids = set()
        for sec in sections:
            sec_questions = []
            if sec.selection_mode == Quiz.Selection.MANUAL:
                rows = list(QuizQuestion.objects.filter(
                    quiz=quiz, section=sec,
                    question__college=quiz.college,
                    question__subject_id=quiz.course_offering.subject_id,
                ).select_related('question').prefetch_related('question__options').order_by('sequence'))
                for item in rows:
                    pts = item.points or default_pts
                    neg = item.negative_marks if item.negative_marks else item.question.negative_marks
                    sec_questions.append((item.question, pts, neg, sec.title))
                    used_ids.add(item.question_id)
                if sec.question_count and len(sec_questions) > sec.question_count:
                    sec_questions = rng.sample(sec_questions, sec.question_count)
            else:
                pool = list(_eligible_questions(quiz).exclude(id__in=used_ids))
                count = sec.question_count or len(pool)
                if len(pool) < count:
                    raise ValidationError(f'Section "{sec.title}" has insufficient unique questions.')
                pts = sec.marks_per_question or default_pts
                for q in rng.sample(pool, count):
                    used_ids.add(q.id)
                    sec_questions.append((q, pts, q.negative_marks or Decimal('0'), sec.title))
            if sec.shuffle_questions or quiz.shuffle_questions:
                random.Random(f'{seed.hex}:sec:{sec.id}').shuffle(sec_questions)
            questions.extend(sec_questions)
        # Include any unassigned manual questions as fallback
        extra = list(QuizQuestion.objects.filter(
            quiz=quiz, section__isnull=True,
            question__college=quiz.college,
            question__subject_id=quiz.course_offering.subject_id,
        ).exclude(question_id__in=used_ids).select_related('question').prefetch_related('question__options').order_by('sequence'))
        for item in extra:
            pts = default_pts if item.uses_default_marks else item.points
            neg = item.negative_marks if item.negative_marks else item.question.negative_marks
            questions.append((item.question, pts, neg, 'General'))
        if not questions:
            raise ValidationError('The quiz must contain at least one question.')
        return questions

    if quiz.selection_mode == Quiz.Selection.MANUAL:
        selected = list(QuizQuestion.objects.filter(
            quiz=quiz,
            question__owner=quiz.faculty_owner,
            question__college=quiz.college,
            question__subject_id=quiz.course_offering.subject_id,
        ).select_related('question', 'section').prefetch_related('question__options').order_by('sequence'))
        if not selected:
            raise ValidationError('The quiz has no available manual questions.')
        list(QuestionBankQuestion.objects.select_for_update().filter(
            id__in=[item.question_id for item in selected]
        ).order_by('id'))
        questions = [
            (
                item.question,
                (item.points or default_pts),
                (item.negative_marks if item.negative_marks else item.question.negative_marks),
                (item.section.title if item.section_id else ''),
            )
            for item in selected
        ]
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
                questions.extend((question, default_pts, question.negative_marks or Decimal('0'), '') for question in chosen)
        else:
            pool = list(_eligible_questions(quiz))
            if len(pool) < quiz.random_question_count:
                raise ValidationError('The private question bank has too few questions for this quiz.')
            questions = [
                (question, default_pts, question.negative_marks or Decimal('0'), '')
                for question in rng.sample(pool, quiz.random_question_count)
            ]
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
    for sequence, item_tuple in enumerate(selected, start=1):
        if len(item_tuple) == 4:
            question, points, neg_pts, sec_title = item_tuple
        else:
            question, points = item_tuple
            neg_pts, sec_title = question.negative_marks or Decimal('0'), ''
        snapshot = _snapshot_question(question)
        option_order = list(range(len(snapshot['options'])))
        if quiz.shuffle_options:
            random.Random(f'{seed.hex}:{sequence}:options').shuffle(option_order)
        attempt_question = AttemptQuestion.objects.using(get_current_database_alias()).create(
            attempt=attempt, bank_question=question, sequence=sequence,
            section_title=sec_title, points=points, negative_marks=neg_pts or Decimal('0'),
            question_snapshot=snapshot, option_order=option_order,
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
def save_answer(
    attempt_id, student, question_sequence, answer=None,
    *, is_flagged=None, clear_response=False, now=None,
):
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

    result = target.answer
    if is_flagged is not None and clear_response is False and answer is None:
        result.is_flagged = bool(is_flagged)
        result.save(update_fields=['is_flagged', 'saved_at'])
        return result

    if clear_response:
        result.answer = None
        result.is_correct = False
        result.points_awarded = Decimal('0')
        result.graded_at = None
        if is_flagged is not None:
            result.is_flagged = bool(is_flagged)
        result.save()
        return result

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
        if answer is None:
            answer = []
        if not isinstance(answer, list):
            raise ValidationError('Select zero or more displayed options.')
        try:
            answer = sorted({int(item) for item in answer})
        except (TypeError, ValueError):
            raise ValidationError('Select valid displayed options.')
        if any(index < 0 or index >= options_count for index in answer):
            raise ValidationError('Select valid displayed options.')
        if not answer:
            answer = None
    elif kind in (QuestionBankQuestion.Type.FILL_BLANK, *MANUAL_QUESTION_TYPES):
        if answer is None:
            answer = ''
        if not isinstance(answer, str) or len(answer) > 5000:
            raise ValidationError('Enter an answer of no more than 5000 characters.')
        if not answer.strip():
            answer = None

    result.answer = answer
    if is_flagged is not None:
        result.is_flagged = bool(is_flagged)

    if answer is None:
        result.is_correct = False
        result.points_awarded = Decimal('0')
        result.graded_at = None
    else:
        is_exact = _grade_objective(target, answer)
        result.is_correct = is_exact
        if is_exact is None:
            result.points_awarded = Decimal('0')
            result.graded_at = None
        elif is_exact:
            result.points_awarded = target.points
            result.graded_at = now
        else:
            # Optional partial credit for multiple-correct MCQs
            awarded = None
            if kind == QuestionBankQuestion.Type.MULTIPLE and target.question_snapshot.get('allow_partial_credit'):
                correct_set = {
                    idx for idx, opt in enumerate(target.question_snapshot['options']) if opt['is_correct']
                }
                selected_set = set(answer or [])
                if selected_set and selected_set.issubset(correct_set) and correct_set:
                    awarded = (Decimal(len(selected_set)) / Decimal(len(correct_set))) * target.points
                    awarded = awarded.quantize(Decimal('0.01'))
            if awarded is not None:
                result.points_awarded = awarded
            elif attempt.quiz.negative_marking_enabled and target.negative_marks:
                result.points_awarded = -(target.negative_marks)
            else:
                result.points_awarded = Decimal('0')
            result.graded_at = now
    result.save()
    return result


def _submit_locked(attempt, now, *, expired=False):
    if attempt.state != QuizAttempt.State.IN_PROGRESS:
        return attempt
    questions = list(AttemptQuestion.objects.using(get_current_database_alias()).filter(
        attempt=attempt
    ).select_related('answer'))
    possible = sum((item.points for item in questions), start=Decimal('0'))
    complete = True
    for item in questions:
        if item.question_snapshot['type'] in MANUAL_QUESTION_TYPES:
            if item.answer.answer is None:
                item.answer.points_awarded = Decimal('0')
                item.answer.save(update_fields=['points_awarded'])
            if item.answer.graded_at is None:
                complete = False
        elif item.answer.answer is None:
            item.answer.points_awarded = Decimal('0')
            item.answer.is_correct = False
            item.answer.save(update_fields=['points_awarded', 'is_correct'])
    earned = sum((item.answer.points_awarded for item in questions), start=Decimal('0'))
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
    if answer.attempt_question.question_snapshot['type'] not in MANUAL_QUESTION_TYPES:
        raise ValidationError('Only short or descriptive answers require manual grading.')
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
        item.question_snapshot['type'] not in MANUAL_QUESTION_TYPES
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
    if quiz.score_mode == Quiz.ScoreMode.FIRST:
        first_att = attempts.order_by('attempt_number').first()
        return first_att if first_att and first_att.evaluation_complete else None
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


def parse_ampm_datetime(date_str, hour_str, minute_str, ampm_str, fallback=None):
    """Parse separate date, 12-hour, minute, and AM/PM fields into a timezone-aware datetime."""
    from datetime import datetime
    date_str = (date_str or '').strip()
    if not date_str:
        return fallback
    try:
        d = datetime.strptime(date_str, '%Y-%m-%d').date()
        hour = int(hour_str or 12)
        minute = int(minute_str or 0)
        ampm = (ampm_str or 'AM').strip().upper()
        if hour < 1 or hour > 12:
            hour = 12
        if minute < 0 or minute > 59:
            minute = 0
        hour_24 = (hour % 12) + (12 if ampm == 'PM' else 0)
        naive = datetime(d.year, d.month, d.day, hour_24, minute)
        return timezone.make_aware(naive, timezone.get_current_timezone())
    except (ValueError, TypeError):
        return fallback


def log_quiz_audit(quiz, actor, action, reason='', target_student=None, metadata=None):
    return QuizAuditLog.objects.using(get_current_database_alias()).create(
        quiz=quiz, actor=actor, action=action, reason=reason or '',
        target_student=target_student, metadata=metadata or {},
    )


@tenant_atomic
def apply_default_marks(quiz, new_default_marks):
    quiz.default_marks = new_default_marks
    quiz.save(update_fields=['default_marks', 'updated_at'])
    QuizQuestion.objects.using(get_current_database_alias()).filter(
        quiz=quiz, uses_default_marks=True,
    ).update(points=new_default_marks)


def quiz_enrolled_students(quiz):
    """Return all students enrolled in this quiz's course/semester cohort."""
    offering = quiz.course_offering
    enrollments = CourseEnrollment.objects.filter(offering=offering, is_active=True)
    profile_ids = set(
        enrollments.exclude(student_profile__isnull=True).values_list('student_profile_id', flat=True)
    )
    legacy_account_ids = set(
        enrollments.filter(student_profile__isnull=True).values_list('student_id', flat=True)
    )
    if offering.department_id and offering.semester_id:
        term_qs = StudentTermEnrollment.objects.filter(
            college=quiz.college,
            department_id=offering.department_id,
            semester_id=offering.semester_id,
        )
        if offering.academic_year_id:
            term_qs = term_qs.filter(academic_year_id=offering.academic_year_id)
        profile_ids.update(term_qs.values_list('student_profile_id', flat=True))
        cur_qs = StudentProfile.objects.filter(
            account__college=quiz.college,
            department_id=offering.department_id,
            semester_id=offering.semester_id,
        )
        if offering.academic_year_id:
            cur_qs = cur_qs.filter(academic_year_id=offering.academic_year_id)
        profile_ids.update(cur_qs.values_list('id', flat=True))

    return list(
        StudentProfile.objects.filter(account__college=quiz.college).filter(
            Q(id__in=profile_ids) | Q(account_id__in=legacy_account_ids)
        ).select_related('account', 'division', 'program_class', 'semester').distinct().order_by(
            'account__enrollment_number', 'account__full_name'
        )
    )


def effective_score_summary(quiz, student):
    """Compute final score across completed attempts using quiz.score_mode."""
    attempts = list(QuizAttempt.objects.filter(
        quiz=quiz, student=student,
        state__in=(QuizAttempt.State.SUBMITTED, QuizAttempt.State.EXPIRED),
    ).order_by('attempt_number'))
    if not attempts:
        return None, Decimal('0'), Decimal('0'), False
    evaluated = [a for a in attempts if a.evaluation_complete]
    if not evaluated:
        return attempts[-1], attempts[-1].earned_points, attempts[-1].possible_points, False
    if quiz.score_mode == Quiz.ScoreMode.FIRST:
        chosen = evaluated[0]
        return chosen, chosen.earned_points, chosen.possible_points, True
    if quiz.score_mode == Quiz.ScoreMode.LATEST:
        chosen = evaluated[-1]
        return chosen, chosen.earned_points, chosen.possible_points, True
    if quiz.score_mode == Quiz.ScoreMode.AVERAGE:
        avg_earned = (sum((a.earned_points for a in evaluated), Decimal('0')) / Decimal(len(evaluated))).quantize(Decimal('0.01'))
        avg_possible = (sum((a.possible_points for a in evaluated), Decimal('0')) / Decimal(len(evaluated))).quantize(Decimal('0.01'))
        chosen = max(evaluated, key=lambda a: (a.earned_points, a.attempt_number))
        return chosen, avg_earned, avg_possible, True
    chosen = max(evaluated, key=lambda a: (a.earned_points, a.attempt_number))
    return chosen, chosen.earned_points, chosen.possible_points, True


def quiz_roster_status(quiz, *, division_id=None, search=''):
    """Return attempted vs unattempted student lists and summary metrics for the quiz cohort."""
    students = quiz_enrolled_students(quiz)
    if division_id and str(division_id).isdigit():
        students = [s for s in students if s.division_id == int(division_id)]
    if search:
        needle = search.strip().lower()
        students = [
            s for s in students
            if needle in (s.account.full_name or '').lower()
            or needle in (s.account.enrollment_number or '').lower()
            or needle in (s.account.username or '').lower()
        ]

    all_attempts = list(
        QuizAttempt.objects.filter(quiz=quiz).prefetch_related('questions__answer').order_by('attempt_number')
    )
    attempts_by_student = {}
    for att in all_attempts:
        attempts_by_student.setdefault(att.student_id, []).append(att)

    now = timezone.now()
    attempted_rows = []
    unattempted_rows = []
    counts = {
        'total': len(students),
        'attempted': 0,
        'unattempted': 0,
        'in_progress': 0,
        'submitted': 0,
        'auto_submitted': 0,
        'pending_evaluation': 0,
        'passed': 0,
        'failed': 0,
    }
    scored_percentages = []
    scored_marks = []

    for sp in students:
        stu_attempts = attempts_by_student.get(sp.id, [])
        roll = sp.account.enrollment_number or sp.account.username or sp.account.phone_number or '-'
        div_name = sp.division.name if sp.division_id else '-'
        if not stu_attempts:
            counts['unattempted'] += 1
            unattempted_rows.append({
                'student': sp,
                'roll_number': roll,
                'student_name': sp.account.full_name,
                'division': div_name,
                'phone': sp.account.phone_number or sp.phone or '-',
            })
            continue

        counts['attempted'] += 1
        latest = stu_attempts[-1]
        in_progress = next((a for a in reversed(stu_attempts) if a.state == QuizAttempt.State.IN_PROGRESS), None)
        chosen, earned, possible, eval_complete = effective_score_summary(quiz, sp)
        if in_progress:
            counts['in_progress'] += 1
            active_att = in_progress
            closing = min(active_att.expires_at, quiz.closing_time_for(sp))
            rem_sec = max(0, int((closing - now).total_seconds()))
            status_label = 'In Progress'
        else:
            active_att = chosen or latest
            rem_sec = 0
            if active_att.auto_submitted:
                counts['auto_submitted'] += 1
                status_label = 'Auto Submitted'
            else:
                counts['submitted'] += 1
                status_label = 'Submitted'
            if not eval_complete:
                counts['pending_evaluation'] += 1
                status_label = 'Pending Evaluation'

        aq_list = list(active_att.questions.all())
        answered_cnt = sum(1 for aq in aq_list if hasattr(aq, 'answer') and aq.answer.answer is not None)
        total_q = len(aq_list)
        pct = round(float(earned) * 100.0 / float(possible), 1) if possible and eval_complete else None
        passed = bool(pct is not None and pct >= float(quiz.passing_percentage or 0))
        if eval_complete and not in_progress and possible:
            scored_percentages.append(pct)
            scored_marks.append(float(earned))
            if passed:
                counts['passed'] += 1
            else:
                counts['failed'] += 1

        attempted_rows.append({
            'student': sp,
            'roll_number': roll,
            'student_name': sp.account.full_name,
            'division': div_name,
            'attempt': active_att,
            'attempts_count': len(stu_attempts),
            'answered_count': answered_cnt,
            'total_questions': total_q,
            'remaining_seconds': rem_sec,
            'earned_points': earned if not in_progress else None,
            'possible_points': possible if not in_progress else sum((aq.points for aq in aq_list), Decimal('0')),
            'percentage': pct,
            'passed': passed,
            'eval_complete': eval_complete,
            'status_label': status_label,
        })

    counts['avg_marks'] = round(sum(scored_marks) / len(scored_marks), 2) if scored_marks else 0
    counts['highest_marks'] = round(max(scored_marks), 2) if scored_marks else 0
    counts['lowest_marks'] = round(min(scored_marks), 2) if scored_marks else 0
    counts['avg_percentage'] = round(sum(scored_percentages) / len(scored_percentages), 1) if scored_percentages else 0
    return {
        'attempted_rows': attempted_rows,
        'unattempted_rows': unattempted_rows,
        'counts': counts,
    }


def quiz_review_permissions(quiz, result, latest_attempt, now=None):
    """Strictly determine what score and question review data a student can see right now."""
    now = now or timezone.now()
    vis = quiz.review_visibility
    opts = quiz.effective_review_options()

    if vis == Quiz.Review.HIDDEN:
        return {'show_scores': False, 'can_review': False, 'options': {}}

    if vis == Quiz.Review.SCORE_ONLY:
        return {
            'show_scores': bool(result or (latest_attempt and latest_attempt.state != QuizAttempt.State.IN_PROGRESS)),
            'can_review': False,
            'options': opts,
        }

    if vis == Quiz.Review.IMMEDIATE:
        can_rev = bool(latest_attempt and latest_attempt.state != QuizAttempt.State.IN_PROGRESS)
    elif vis == Quiz.Review.AFTER_CLOSE:
        can_rev = bool(latest_attempt and latest_attempt.state != QuizAttempt.State.IN_PROGRESS and now >= quiz.ends_at)
    elif vis == Quiz.Review.CUSTOM_WINDOW:
        in_win = (not quiz.review_opens_at or now >= quiz.review_opens_at) and (not quiz.review_closes_at or now <= quiz.review_closes_at)
        can_rev = bool(latest_attempt and latest_attempt.state != QuizAttempt.State.IN_PROGRESS and in_win)
    else:  # AFTER_PUBLICATION
        can_rev = bool(result)

    show_scores = bool(result or (can_rev and opts.get('show_marks', True)))
    return {'show_scores': show_scores, 'can_review': can_rev, 'options': opts}


@tenant_atomic
def grant_student_extra_time(attempt_id, faculty, college, extra_minutes, reason):
    if not reason.strip() or extra_minutes <= 0:
        raise ValidationError('Provide positive extra minutes and a valid reason.')
    attempt = QuizAttempt.objects.using(get_current_database_alias()).select_for_update().select_related(
        'quiz', 'student__account'
    ).get(pk=attempt_id)
    quiz = faculty_quiz(attempt.quiz_id, faculty, college, lock=True)
    if attempt.state != QuizAttempt.State.IN_PROGRESS:
        raise ValidationError('Extra time can only be granted to an in-progress attempt.')
    closing = quiz.closing_time_for(attempt.student)
    new_exp = min(attempt.expires_at + timedelta(minutes=extra_minutes), closing)
    attempt.expires_at = new_exp
    attempt.save(update_fields=['expires_at'])
    log_quiz_audit(
        quiz, faculty, 'extra_time', reason=reason.strip(), target_student=attempt.student,
        metadata={'attempt_id': attempt.id, 'extra_minutes': extra_minutes, 'new_expires_at': new_exp.isoformat()},
    )
    return attempt


@tenant_atomic
def reopen_student_attempt(attempt_id, faculty, college, extra_minutes, reason):
    if not reason.strip() or extra_minutes <= 0:
        raise ValidationError('Provide positive minutes and a reason to reopen this attempt.')
    attempt = QuizAttempt.objects.using(get_current_database_alias()).select_for_update().select_related(
        'quiz', 'student'
    ).get(pk=attempt_id)
    quiz = faculty_quiz(attempt.quiz_id, faculty, college, lock=True)
    if QuizResult.objects.filter(quiz=quiz, student=attempt.student).exists():
        raise ValidationError('Published results cannot be reopened.')
    now = timezone.now()
    closing = quiz.closing_time_for(attempt.student)
    if now >= closing:
        raise ValidationError('Extend the quiz closing time before reopening this attempt.')
    attempt.state = QuizAttempt.State.IN_PROGRESS
    attempt.auto_submitted = False
    attempt.submitted_at = None
    attempt.expires_at = min(now + timedelta(minutes=extra_minutes), closing)
    attempt.save(update_fields=['state', 'auto_submitted', 'submitted_at', 'expires_at'])
    log_quiz_audit(
        quiz, faculty, 'reopen_attempt', reason=reason.strip(), target_student=attempt.student,
        metadata={'attempt_id': attempt.id, 'extra_minutes': extra_minutes},
    )
    return attempt


@tenant_atomic
def reset_student_attempt(attempt_id, faculty, college, reason):
    if not reason.strip():
        raise ValidationError('A reason is required to reset an attempt.')
    attempt = QuizAttempt.objects.using(get_current_database_alias()).select_for_update().select_related(
        'quiz', 'student'
    ).get(pk=attempt_id)
    quiz = faculty_quiz(attempt.quiz_id, faculty, college, lock=True)
    if QuizResult.objects.filter(quiz=quiz, student=attempt.student).exists():
        raise ValidationError('Published results cannot be reset.')
    info = {'attempt_id': attempt.id, 'attempt_number': attempt.attempt_number}
    attempt.delete()
    log_quiz_audit(quiz, faculty, 'reset_attempt', reason=reason.strip(), target_student=attempt.student, metadata=info)


QUESTION_IMPORT_ALIASES = {
    'question': 'prompt', 'question_text': 'prompt', 'prompt': 'prompt',
    'option_a': 'opt_a', 'a': 'opt_a', 'option_1': 'opt_a',
    'option_b': 'opt_b', 'b': 'opt_b', 'option_2': 'opt_b',
    'option_c': 'opt_c', 'c': 'opt_c', 'option_3': 'opt_c',
    'option_d': 'opt_d', 'd': 'opt_d', 'option_4': 'opt_d',
    'option_e': 'opt_e', 'e': 'opt_e', 'option_5': 'opt_e',
    'option_f': 'opt_f', 'f': 'opt_f', 'option_6': 'opt_f',
    'correct_option': 'correct', 'correct': 'correct', 'answer': 'correct', 'correct_answer': 'correct',
    'marks': 'marks', 'mark': 'marks', 'points': 'marks',
    'negative_marks': 'negative_marks', 'neg_marks': 'negative_marks',
    'type': 'question_type', 'question_type': 'question_type',
    'difficulty': 'difficulty', 'explanation': 'explanation',
}


def generate_question_template_workbook():
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = 'Quiz Questions'
    ws.append([
        'Question', 'Option A', 'Option B', 'Option C', 'Option D',
        'Correct Option', 'Marks',
    ])
    ws.append([
        'What is the basic unit of CNN?', 'Pooling', 'ReLU', 'Neurons', 'Filters',
        'C', 1,
    ])
    ws.append([
        'What is the primary application of CNN?', 'Text Generation', 'Image Classification',
        'Sorting', 'Searching', 'B', 2,
    ])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def generate_question_error_report(error_rows):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = 'Import Errors'
    ws.append(['Row Number', 'Question', 'Error Reason'])
    for row in error_rows:
        ws.append([row.get('row_number'), row.get('prompt', ''), row.get('error', '')])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _parse_correct_tokens(raw_correct, options):
    tokens = [t.strip() for t in str(raw_correct or '').replace(';', ',').split(',') if t.strip()]
    letter_map = {'A': 1, 'B': 2, 'C': 3, 'D': 4, 'E': 5, 'F': 6}
    indices = []
    for tok in tokens:
        up = tok.upper()
        if up in letter_map:
            idx = letter_map[up]
        elif up.isdigit():
            idx = int(up)
        else:
            # Match by option text if provided
            matched = next((i + 1 for i, txt in enumerate(options) if txt.strip().lower() == tok.lower()), None)
            if matched is None:
                return None
            idx = matched
        if idx < 1 or idx > len(options):
            return None
        if idx not in indices:
            indices.append(idx)
    return sorted(indices) if indices else None


def parse_question_workbook(uploaded_file, faculty, subject, default_marks=Decimal('1'), quiz=None):
    from openpyxl import load_workbook
    from openpyxl.utils.exceptions import InvalidFileException
    from zipfile import BadZipFile

    try:
        wb = load_workbook(uploaded_file, read_only=True, data_only=True)
        ws = wb.active
        raw_header = next(ws.iter_rows(values_only=True))
    except (InvalidFileException, BadZipFile, OSError, StopIteration, KeyError) as exc:
        raise ValidationError('Upload a readable Excel (.xlsx) workbook.') from exc

    header = []
    for val in raw_header:
        key = str(val or '').strip().lower().replace(' ', '_').replace('-', '_')
        header.append(QUESTION_IMPORT_ALIASES.get(key, key))
    indexes = {col: idx for idx, col in enumerate(header) if col}

    if quiz is not None:
        existing_prompts = {
            p.strip().lower()
            for p in quiz.manual_questions.select_related('question').values_list('question__prompt', flat=True)
        }
    else:
        existing_prompts = set()
    seen_prompts = set()
    valid_rows = []
    error_rows = []

    for row_num, values in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        if not any(v is not None and str(v).strip() for v in values):
            continue
        data = {k: (values[idx] if idx < len(values) else None) for k, idx in indexes.items()}
        prompt = str(data.get('prompt') or '').strip()
        if not prompt:
            error_rows.append({'row_number': row_num, 'prompt': '', 'error': 'Question text is required.'})
            continue
        norm_prompt = prompt.lower()
        if norm_prompt in seen_prompts:
            error_rows.append({'row_number': row_num, 'prompt': prompt[:80], 'error': 'Duplicate question in Excel file.'})
            continue
        if norm_prompt in existing_prompts:
            error_rows.append({'row_number': row_num, 'prompt': prompt[:80], 'error': 'Question already exists in Question Bank.'})
            continue

        raw_type = str(data.get('question_type') or 'single').strip().lower()
        type_map = {
            'single': QuestionBankQuestion.Type.SINGLE,
            'mcq': QuestionBankQuestion.Type.SINGLE,
            'multiple': QuestionBankQuestion.Type.MULTIPLE,
            'multi': QuestionBankQuestion.Type.MULTIPLE,
            'true_false': QuestionBankQuestion.Type.TRUE_FALSE,
            'tf': QuestionBankQuestion.Type.TRUE_FALSE,
            'fill_blank': QuestionBankQuestion.Type.FILL_BLANK,
            'fill': QuestionBankQuestion.Type.FILL_BLANK,
            'short': QuestionBankQuestion.Type.SHORT,
            'descriptive': QuestionBankQuestion.Type.DESCRIPTIVE,
        }
        q_type = type_map.get(raw_type, QuestionBankQuestion.Type.SINGLE)

        options = []
        for opt_key in ('opt_a', 'opt_b', 'opt_c', 'opt_d', 'opt_e', 'opt_f'):
            val = str(data.get(opt_key) or '').strip()
            if val:
                options.append(val)
        if q_type == QuestionBankQuestion.Type.TRUE_FALSE and not options:
            options = ['True', 'False']

        raw_correct = data.get('correct')
        correct_indices = []
        accepted_answers = []
        if q_type in (QuestionBankQuestion.Type.SINGLE, QuestionBankQuestion.Type.MULTIPLE, QuestionBankQuestion.Type.TRUE_FALSE):
            if len(options) < 2:
                error_rows.append({'row_number': row_num, 'prompt': prompt[:80], 'error': 'At least two options (A, B) are required.'})
                continue
            parsed_corr = _parse_correct_tokens(raw_correct, options)
            if not parsed_corr:
                error_rows.append({'row_number': row_num, 'prompt': prompt[:80], 'error': f'Invalid Correct Option "{raw_correct}".'})
                continue
            if q_type == QuestionBankQuestion.Type.SINGLE and len(parsed_corr) != 1:
                error_rows.append({'row_number': row_num, 'prompt': prompt[:80], 'error': 'Single MCQ needs exactly one Correct Option (e.g. C).'})
                continue
            correct_indices = parsed_corr
        elif q_type == QuestionBankQuestion.Type.FILL_BLANK:
            ans_str = str(raw_correct or '').strip()
            if not ans_str:
                error_rows.append({'row_number': row_num, 'prompt': prompt[:80], 'error': 'Accepted answer required for Fill in the Blanks.'})
                continue
            accepted_answers = [a.strip() for a in ans_str.split('|') if a.strip()]

        raw_marks = data.get('marks')
        uses_default = (raw_marks is None or str(raw_marks).strip() == '')
        try:
            marks_val = Decimal(str(default_marks)) if uses_default else Decimal(str(raw_marks).strip())
            if marks_val <= 0:
                raise InvalidOperation
        except (InvalidOperation, ValueError):
            error_rows.append({'row_number': row_num, 'prompt': prompt[:80], 'error': f'Invalid Marks "{raw_marks}".'})
            continue

        raw_neg = data.get('negative_marks')
        try:
            neg_val = Decimal(str(raw_neg).strip()) if raw_neg not in (None, '') else Decimal('0')
            if neg_val < 0:
                neg_val = Decimal('0')
        except (InvalidOperation, ValueError):
            neg_val = Decimal('0')

        diff_raw = str(data.get('difficulty') or 'medium').strip().lower()
        diff = diff_raw if diff_raw in ('easy', 'medium', 'hard') else 'medium'

        seen_prompts.add(norm_prompt)
        valid_rows.append({
            'row_number': row_num,
            'prompt': prompt,
            'question_type': q_type,
            'options': options,
            'correct_indices': correct_indices,
            'accepted_answers': accepted_answers,
            'marks': str(marks_val),
            'uses_default_marks': uses_default,
            'negative_marks': str(neg_val),
            'difficulty': diff,
            'explanation': str(data.get('explanation') or '').strip(),
        })
    wb.close()
    return valid_rows, error_rows


@tenant_atomic
def import_questions_from_rows(rows, faculty, college, subject, *, quiz=None, section=None, unit=None):
    created = []
    next_seq = (
        (quiz.manual_questions.order_by('-sequence').values_list('sequence', flat=True).first() or 0) + 1
        if quiz else 1
    )
    for row in rows:
        marks_dec = Decimal(str(row['marks']))
        neg_dec = Decimal(str(row.get('negative_marks') or '0'))
        q = QuestionBankQuestion.objects.using(get_current_database_alias()).create(
            college=college,
            owner=faculty,
            subject=subject,
            unit=unit or (quiz.unit if quiz else None),
            question_type=row['question_type'],
            difficulty=row.get('difficulty') or QuestionBankQuestion.Difficulty.MEDIUM,
            default_marks=marks_dec,
            negative_marks=neg_dec,
            prompt=row['prompt'],
            explanation=row.get('explanation', ''),
            accepted_answers=row.get('accepted_answers', []),
        )
        for seq, text in enumerate(row.get('options', []), start=1):
            QuestionOption.objects.using(get_current_database_alias()).create(
                question=q, text=text, sequence=seq,
                is_correct=seq in row.get('correct_indices', []),
            )
        QuestionVersion.objects.using(get_current_database_alias()).create(
            question=q, version_number=1, snapshot=_snapshot_question(q), changed_by=faculty,
        )
        if quiz:
            QuizQuestion.objects.using(get_current_database_alias()).create(
                quiz=quiz, section=section, question=q,
                points=marks_dec,
                uses_default_marks=bool(row.get('uses_default_marks', True)),
                negative_marks=neg_dec,
                sequence=next_seq,
            )
            next_seq += 1
        created.append(q)
    return created
