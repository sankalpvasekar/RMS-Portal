import csv
import io
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse, JsonResponse
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..models import (
    CollegeAccount, CourseEnrollment, CourseOffering, FacultyCourseAssignment,
    StudentProfile, Subject, Unit,
)
from ..permissions import role_required
from .forms import (
    ExtensionForm, ManualGradeForm, QuestionBankForm, QuizForm,
    RetakeGrantForm,
)
from .models import (
    AttemptAnswer, QuestionBankQuestion, QuestionOption, QuestionVersion,
    Quiz, QuizAttempt, QuizAuditLog, QuizExtension, QuizPublicationEvent,
    QuizRetakeGrant, QuizNotification, QuizQuestion, QuizResult, QuizSection,
)
from .services import (
    MANUAL_QUESTION_TYPES, _snapshot_question, apply_default_marks,
    class_statistics, extend_quiz, faculty_quiz, generate_question_error_report,
    generate_question_template_workbook, grant_retake, grant_student_extra_time,
    import_questions_from_rows, log_quiz_audit, notify_new_quiz, parse_ampm_datetime,
    parse_question_workbook, performance_data, publish_results,
    question_analysis, quiz_review_permissions, quiz_roster_status,
    record_tab_switch, reopen_student_attempt, reset_student_attempt,
    save_answer, save_bank_question, save_quiz_form, start_attempt,
    student_quiz, submit_attempt, unit_topic_analysis,
)


def _faculty_courses(faculty, college):
    assigned = FacultyCourseAssignment.objects.filter(
        faculty=faculty, offering__college=college,
    ).values_list('offering_id', flat=True)
    return CourseOffering.objects.filter(
        college=college, is_active=True,
    ).filter(Q(faculty_owner_id=faculty.id) | Q(id__in=assigned)).distinct()


def _student_profile(request):
    return get_object_or_404(
        StudentProfile.objects.select_related('account', 'division'),
        account=request.college_account, account__college=request.college,
    )


@role_required(CollegeAccount.Role.FACULTY, CollegeAccount.Role.HOD, CollegeAccount.Role.ADMIN)
def faculty_quizzes(request):
    account = request.college_account
    if account.role == CollegeAccount.Role.ADMIN:
        qs = Quiz.objects.filter(college=request.college)
    elif account.role == CollegeAccount.Role.HOD:
        qs = Quiz.objects.filter(college=request.college, course_offering__department_id=account.department_id)
    else:
        qs = Quiz.objects.filter(
            college=request.college, faculty_owner=account,
            course_offering__in=_faculty_courses(account, request.college),
        )
    all_quizzes = list(qs.select_related(
        'course_offering', 'course_offering__subject', 'course_offering__semester', 'unit'
    ).order_by('-updated_at'))

    tab = request.GET.get('tab', 'all')
    metrics = {
        'total': len(all_quizzes),
        'draft': 0,
        'upcoming': 0,
        'active': 0,
        'completed': 0,
        'attempts': 0,
        'avg_score': 0,
    }
    filtered = []
    pct_values = []
    for q in all_quizzes:
        st = q.lifecycle_status
        if st in metrics:
            metrics[st] += 1
        q.attempt_count = q.attempts.count()
        metrics['attempts'] += q.attempt_count
        q.question_count = (
            q.random_question_count if q.selection_mode == Quiz.Selection.RANDOM
            else q.manual_questions.count()
        )
        completed_atts = list(q.attempts.filter(
            state__in=(QuizAttempt.State.SUBMITTED, QuizAttempt.State.EXPIRED),
            possible_points__gt=0,
        ))
        for att in completed_atts:
            pct_values.append(float(att.earned_points) * 100.0 / float(att.possible_points))
        if tab == 'all' or tab == st:
            filtered.append(q)

    metrics['avg_score'] = round(sum(pct_values) / len(pct_values), 1) if pct_values else 0
    return render(request, 'shivaji_polytechnic_college/quizzes/faculty_list.html', {
        'college': request.college, 'account': account,
        'role': account.role, 'quizzes': filtered,
        'all_quizzes': all_quizzes, 'metrics': metrics, 'active_tab': tab,
    })


@role_required(CollegeAccount.Role.FACULTY, CollegeAccount.Role.HOD, CollegeAccount.Role.ADMIN)
def quiz_manage(request, quiz_id=None):
    quiz = faculty_quiz(
        quiz_id, request.college_account, request.college
    ) if quiz_id else None
    if request.method == 'POST' and request.POST.get('action') == 'archive':
        quiz.status = Quiz.Status.ARCHIVED
        quiz.save(update_fields=['status', 'updated_at'])
        messages.success(request, 'Quiz archived.')
        return redirect('college_001:faculty_quizzes')
    if request.method == 'POST' and request.POST.get('action') == 'publish_quiz' and quiz:
        errors = []
        if quiz.selection_mode == Quiz.Selection.MANUAL and not quiz.manual_questions.exists():
            errors.append('Add at least one question before publishing.')
        if quiz.selection_mode == Quiz.Selection.RANDOM and not quiz.random_question_count and not quiz.sections.exists():
            errors.append('Configure random question count or sections before publishing.')
        if quiz.ends_at <= quiz.starts_at:
            errors.append('Closing time must be after opening time.')
        if errors:
            for err in errors:
                messages.error(request, err)
        else:
            quiz.status = Quiz.Status.PUBLISHED
            quiz.save(update_fields=['status', 'updated_at'])
            notify_new_quiz(quiz)
            messages.success(request, f'Quiz "{quiz.title}" saved and started! It is now visible to students.')
        if request.POST.get('from_questions') == '1':
            return redirect('college_001:quiz_questions_manage', quiz_id=quiz.id)
        return redirect('college_001:quiz_manage', quiz_id=quiz.id)
    has_attempts = bool(quiz and QuizAttempt.objects.filter(quiz=quiz).exists())
    post_data = request.POST.copy() if request.method == 'POST' else None
    if post_data is not None and post_data.get('action') == 'save_quiz':
        post_data['shuffle_options'] = ''
        if has_attempts and quiz:
            post_data['default_marks'] = str(quiz.default_marks)
        open_dt = parse_ampm_datetime(
            post_data.get('open_date'), post_data.get('open_hour'),
            post_data.get('open_minute'), post_data.get('open_ampm'),
        )
        if open_dt:
            post_data['starts_at'] = timezone.localtime(open_dt).strftime('%Y-%m-%dT%H:%M')
        close_dt = parse_ampm_datetime(
            post_data.get('close_date'), post_data.get('close_hour'),
            post_data.get('close_minute'), post_data.get('close_ampm'),
        )
        if close_dt:
            post_data['ends_at'] = timezone.localtime(close_dt).strftime('%Y-%m-%dT%H:%M')

    form = QuizForm(
        post_data, instance=quiz, faculty=request.college_account,
        college=request.college,
    )
    if request.method == 'POST' and request.POST.get('action') == 'save_quiz':
        if form.is_valid():
            old_default = quiz.default_marks if quiz else None
            saved = save_quiz_form(
                form, request.college_account, request.college, instance=quiz
            )
            review_keys = (
                'show_summary', 'show_marks', 'show_percentage', 'show_question_marks',
                'show_student_answer', 'show_correct_status', 'show_correct_answer',
                'show_explanation', 'show_feedback',
            )
            if any(f'rev_{k}' in request.POST or 'review_options_submitted' in request.POST for k in review_keys):
                saved.review_options = {k: (f'rev_{k}' in request.POST) for k in review_keys}
                saved.save(update_fields=['review_options'])
            if not has_attempts and old_default is not None and saved.default_marks != old_default:
                apply_default_marks(saved, saved.default_marks)
            messages.success(request, 'Quiz settings saved.')
            if request.POST.get('next_step') == 'questions':
                return redirect('college_001:quiz_questions_manage', quiz_id=saved.id)
            return redirect('college_001:quiz_manage', quiz_id=saved.id)
        else:
            for field_name, errs in form.errors.items():
                messages.error(request, f'{field_name}: {" ".join(errs)}')
    review_opts = quiz.effective_review_options() if quiz else Quiz().effective_review_options()
    now_local = timezone.localtime(timezone.now())
    s_loc = timezone.localtime(quiz.starts_at) if quiz else now_local
    e_loc = timezone.localtime(quiz.ends_at) if quiz else (now_local + timezone.timedelta(days=7))
    return render(request, 'shivaji_polytechnic_college/quizzes/quiz_form.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'form': form, 'quiz': quiz,
        'has_attempts': has_attempts,
        'review_opts': review_opts,
        'open_parts': {
            'date': s_loc.strftime('%Y-%m-%d'),
            'hour': s_loc.strftime('%I').lstrip('0') or '12',
            'minute': s_loc.strftime('%M'),
            'ampm': s_loc.strftime('%p'),
        },
        'close_parts': {
            'date': e_loc.strftime('%Y-%m-%d'),
            'hour': e_loc.strftime('%I').lstrip('0') or '12',
            'minute': e_loc.strftime('%M'),
            'ampm': e_loc.strftime('%p'),
        },
    })


@role_required(CollegeAccount.Role.FACULTY, CollegeAccount.Role.HOD, CollegeAccount.Role.ADMIN)
def download_question_import_template(request):
    content = generate_question_template_workbook()
    resp = HttpResponse(
        content,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    resp['Content-Disposition'] = 'attachment; filename="quiz_question_import_format.xlsx"'
    return resp


@role_required(CollegeAccount.Role.FACULTY, CollegeAccount.Role.HOD, CollegeAccount.Role.ADMIN)
def quiz_questions_manage(request, quiz_id):
    quiz = faculty_quiz(quiz_id, request.college_account, request.college)
    has_attempts = QuizAttempt.objects.filter(quiz=quiz).exists()
    sections = list(quiz.sections.order_by('sequence', 'id'))
    if not sections and not has_attempts:
        default_sec = QuizSection.objects.create(
            quiz=quiz, title='Section A', sequence=1,
            marks_per_question=quiz.default_marks,
        )
        sections = [default_sec]
        QuizQuestion.objects.filter(quiz=quiz, section__isnull=True).update(section=default_sec)

    def _sync_auto_publish(target_quiz):
        has_q = target_quiz.manual_questions.exists()
        if has_q and target_quiz.status != Quiz.Status.PUBLISHED:
            target_quiz.status = Quiz.Status.PUBLISHED
            target_quiz.save(update_fields=['status', 'updated_at'])
            notify_new_quiz(target_quiz)
        elif not has_q and target_quiz.status == Quiz.Status.PUBLISHED:
            target_quiz.status = Quiz.Status.DRAFT
            target_quiz.save(update_fields=['status', 'updated_at'])

    import_preview = None
    import_errors = []
    if request.method == 'POST' and not has_attempts:
        action = request.POST.get('action')
        if action == 'update_default_marks':
            try:
                new_def = Decimal(str(request.POST.get('default_marks', '1')).strip())
                if new_def <= 0:
                    raise InvalidOperation
                apply_default_marks(quiz, new_def)
                messages.success(request, f'Default marks updated to {new_def} for all default questions.')
            except (InvalidOperation, ValueError):
                messages.error(request, 'Enter a valid positive number for default marks.')
            return redirect('college_001:quiz_questions_manage', quiz_id=quiz.id)

        elif action == 'add_section':
            sec_title = request.POST.get('title', '').strip()
            if sec_title:
                seq = (quiz.sections.order_by('-sequence').values_list('sequence', flat=True).first() or 0) + 1
                try:
                    sec_marks = Decimal(str(request.POST.get('marks_per_question') or quiz.default_marks))
                except (InvalidOperation, ValueError):
                    sec_marks = quiz.default_marks
                QuizSection.objects.create(
                    quiz=quiz, title=sec_title,
                    description=request.POST.get('description', '').strip(),
                    instructions=request.POST.get('instructions', '').strip(),
                    sequence=seq,
                    selection_mode=request.POST.get('selection_mode') or Quiz.Selection.MANUAL,
                    question_count=int(request.POST.get('question_count') or 0),
                    marks_per_question=sec_marks,
                    shuffle_questions=('shuffle_questions' in request.POST),
                )
                messages.success(request, f'Section "{sec_title}" added.')
            return redirect('college_001:quiz_questions_manage', quiz_id=quiz.id)

        elif action == 'delete_section':
            sec_id = request.POST.get('section_id')
            QuizQuestion.objects.filter(quiz=quiz, section_id=sec_id).update(section=None)
            QuizSection.objects.filter(quiz=quiz, id=sec_id).delete()
            messages.success(request, 'Section deleted.')
            return redirect('college_001:quiz_questions_manage', quiz_id=quiz.id)

        elif action == 'add_single_question':
            prompt = request.POST.get('prompt', '').strip()
            q_type = request.POST.get('question_type') or QuestionBankQuestion.Type.SINGLE
            sec_id = request.POST.get('section_id')
            sec = QuizSection.objects.filter(quiz=quiz, id=sec_id).first() if sec_id else (sections[0] if sections else None)
            raw_marks = request.POST.get('marks', '').strip()
            uses_def = (raw_marks == '')
            try:
                marks_val = quiz.default_marks if uses_def else Decimal(raw_marks)
                if marks_val <= 0:
                    raise InvalidOperation
                uses_def = uses_def or (marks_val == quiz.default_marks)
            except (InvalidOperation, ValueError):
                marks_val = quiz.default_marks
                uses_def = True
            try:
                neg_val = Decimal(str(request.POST.get('negative_marks') or '0').strip())
            except (InvalidOperation, ValueError):
                neg_val = Decimal('0')

            options_list = [o.strip() for o in request.POST.getlist('option_text') if o.strip()]
            if q_type == QuestionBankQuestion.Type.TRUE_FALSE and not options_list:
                options_list = ['True', 'False']
            corr_raw = request.POST.getlist('correct_option')
            corr_indices = sorted({int(x) for x in corr_raw if str(x).isdigit()})
            if 'question_type' not in request.POST and len(corr_indices) > 1:
                q_type = QuestionBankQuestion.Type.MULTIPLE
            accepted_list = [a.strip() for a in request.POST.get('accepted_answers', '').splitlines() if a.strip()]

            err = None
            if not prompt:
                err = 'Question text is required.'
            elif q_type in (QuestionBankQuestion.Type.SINGLE, QuestionBankQuestion.Type.MULTIPLE, QuestionBankQuestion.Type.TRUE_FALSE):
                if len(options_list) < 2:
                    err = 'Provide at least two options.'
                elif not corr_indices:
                    err = 'Select the correct option.'
                elif q_type == QuestionBankQuestion.Type.SINGLE and len(corr_indices) != 1:
                    err = 'Single-correct MCQ requires exactly one correct option.'
            elif q_type == QuestionBankQuestion.Type.FILL_BLANK and not accepted_list:
                err = 'Enter at least one accepted answer.'

            if err:
                messages.error(request, err)
            else:
                q_obj = QuestionBankQuestion.objects.create(
                    college=request.college,
                    owner=request.college_account,
                    subject=quiz.course_offering.subject,
                    unit=quiz.unit,
                    question_type=q_type,
                    difficulty=request.POST.get('difficulty') or QuestionBankQuestion.Difficulty.MEDIUM,
                    default_marks=marks_val,
                    negative_marks=neg_val,
                    allow_partial_credit=('allow_partial_credit' in request.POST),
                    prompt=prompt,
                    image=request.FILES.get('question_image'),
                    explanation=request.POST.get('explanation', '').strip(),
                    accepted_answers=accepted_list,
                )
                for idx, txt in enumerate(options_list, start=1):
                    QuestionOption.objects.create(
                        question=q_obj, text=txt, sequence=idx,
                        is_correct=(idx in corr_indices),
                    )
                QuestionVersion.objects.create(
                    question=q_obj, version_number=1,
                    snapshot=_snapshot_question(q_obj), changed_by=request.college_account,
                )
                next_seq = (quiz.manual_questions.order_by('-sequence').values_list('sequence', flat=True).first() or 0) + 1
                QuizQuestion.objects.create(
                    quiz=quiz, section=sec, question=q_obj,
                    points=marks_val, uses_default_marks=uses_def,
                    negative_marks=neg_val, sequence=next_seq,
                )
                _sync_auto_publish(quiz)
                messages.success(request, 'MCQ question added. Quiz will start automatically at its scheduled time.')
            return redirect('college_001:quiz_questions_manage', quiz_id=quiz.id)

        elif action in ('preview_excel_questions', 'import_excel_questions'):
            upload = request.FILES.get('question_file')
            sec_id = request.POST.get('section_id')
            sec = QuizSection.objects.filter(quiz=quiz, id=sec_id).first() if sec_id else (sections[0] if sections else None)
            if upload:
                try:
                    valid_rows, import_errors = parse_question_workbook(
                        upload, request.college_account, quiz.course_offering.subject,
                        default_marks=quiz.default_marks, quiz=quiz,
                    )
                    if action == 'import_excel_questions':
                        if valid_rows:
                            created = import_questions_from_rows(
                                valid_rows, request.college_account, request.college,
                                quiz.course_offering.subject, quiz=quiz, section=sec, unit=quiz.unit,
                            )
                            _sync_auto_publish(quiz)
                            messages.success(request, f'Imported {len(created)} questions into "{quiz.title}". Quiz will start automatically at its scheduled time.')
                        if import_errors:
                            request.session[f'quiz_import_errors_{quiz.id}'] = import_errors
                            messages.warning(request, f'{len(import_errors)} row(s) skipped due to errors. Download the Error Report for details.')
                        else:
                            request.session.pop(f'quiz_import_errors_{quiz.id}', None)
                        return redirect('college_001:quiz_questions_manage', quiz_id=quiz.id)
                    import_preview = valid_rows
                    if import_errors:
                        request.session[f'quiz_import_errors_{quiz.id}'] = import_errors
                except ValidationError as exc:
                    messages.error(request, '; '.join(exc.messages))
            else:
                messages.error(request, 'Please select an Excel (.xlsx) file to upload.')

        elif action == 'add_from_bank':
            q_ids = request.POST.getlist('bank_question_ids')
            sec_id = request.POST.get('section_id')
            sec = QuizSection.objects.filter(quiz=quiz, id=sec_id).first() if sec_id else (sections[0] if sections else None)
            next_seq = (quiz.manual_questions.order_by('-sequence').values_list('sequence', flat=True).first() or 0) + 1
            added = 0
            for qid in q_ids:
                bank_q = QuestionBankQuestion.objects.filter(
                    id=qid, college=request.college, owner=request.college_account,
                    subject=quiz.course_offering.subject, is_archived=False,
                ).first()
                if bank_q and not QuizQuestion.objects.filter(quiz=quiz, question=bank_q).exists():
                    QuizQuestion.objects.create(
                        quiz=quiz, section=sec, question=bank_q,
                        points=quiz.default_marks, uses_default_marks=True,
                        negative_marks=bank_q.negative_marks or Decimal('0'),
                        sequence=next_seq,
                    )
                    next_seq += 1
                    added += 1
            _sync_auto_publish(quiz)
            messages.success(request, f'Added {added} question(s).')
            return redirect('college_001:quiz_questions_manage', quiz_id=quiz.id)

        elif action == 'update_question_marks':
            qq = get_object_or_404(QuizQuestion, id=request.POST.get('quiz_question_id'), quiz=quiz)
            mode = request.POST.get('marks_mode', 'custom')
            if mode == 'default':
                qq.points = quiz.default_marks
                qq.uses_default_marks = True
            else:
                try:
                    pts = Decimal(str(request.POST.get('points', '1')).strip())
                    if pts <= 0:
                        raise InvalidOperation
                    qq.points = pts
                    qq.uses_default_marks = (pts == quiz.default_marks)
                except (InvalidOperation, ValueError):
                    messages.error(request, 'Enter a valid positive mark value.')
                    return redirect('college_001:quiz_questions_manage', quiz_id=quiz.id)
            sec_id = request.POST.get('section_id')
            if sec_id and str(sec_id).isdigit():
                qq.section = QuizSection.objects.filter(quiz=quiz, id=int(sec_id)).first()
            qq.save()
            messages.success(request, 'Question marks updated.')
            return redirect('college_001:quiz_questions_manage', quiz_id=quiz.id)

        elif action == 'edit_question':
            qq = get_object_or_404(QuizQuestion.objects.select_related('question'), id=request.POST.get('quiz_question_id'), quiz=quiz)
            prompt = request.POST.get('prompt', '').strip()
            raw_opts = request.POST.getlist('option_text')
            raw_corr = {int(x) for x in request.POST.getlist('correct_option') if str(x).isdigit()}
            options_list = []
            corr_indices = []
            for orig_idx, txt in enumerate(raw_opts, start=1):
                cleaned = txt.strip()
                if cleaned:
                    options_list.append(cleaned)
                    if orig_idx in raw_corr:
                        corr_indices.append(len(options_list))
            raw_marks = request.POST.get('marks', '').strip()
            try:
                pts = quiz.default_marks if raw_marks == '' else Decimal(raw_marks)
                if pts <= 0:
                    raise InvalidOperation
            except (InvalidOperation, ValueError):
                messages.error(request, 'Enter a valid positive mark value.')
                return redirect('college_001:quiz_questions_manage', quiz_id=quiz.id)

            if not prompt:
                messages.error(request, 'Question text is required.')
            elif len(options_list) < 2:
                messages.error(request, 'Provide at least two options.')
            elif not corr_indices:
                messages.error(request, 'Select the correct option.')
            else:
                q_obj = qq.question
                q_obj.prompt = prompt
                q_obj.question_type = (
                    QuestionBankQuestion.Type.MULTIPLE if len(corr_indices) > 1
                    else QuestionBankQuestion.Type.SINGLE
                )
                q_obj.default_marks = pts
                q_obj.version = (q_obj.version or 1) + 1
                if request.FILES.get('question_image'):
                    q_obj.image = request.FILES['question_image']
                elif request.POST.get('remove_image') == '1':
                    q_obj.image = None
                q_obj.save()
                QuestionOption.objects.filter(question=q_obj).delete()
                for idx, txt in enumerate(options_list, start=1):
                    QuestionOption.objects.create(
                        question=q_obj, text=txt, sequence=idx,
                        is_correct=(idx in corr_indices),
                    )
                QuestionVersion.objects.create(
                    question=q_obj, version_number=q_obj.version,
                    snapshot=_snapshot_question(q_obj), changed_by=request.college_account,
                )
                qq.points = pts
                qq.uses_default_marks = (pts == quiz.default_marks)
                qq.save(update_fields=['points', 'uses_default_marks'])
                messages.success(request, 'Question updated.')
            return redirect('college_001:quiz_questions_manage', quiz_id=quiz.id)

        elif action == 'remove_question':
            QuizQuestion.objects.filter(id=request.POST.get('quiz_question_id'), quiz=quiz).delete()
            _sync_auto_publish(quiz)
            messages.success(request, 'Question removed from quiz.')
            return redirect('college_001:quiz_questions_manage', quiz_id=quiz.id)

        elif action == 'move_question':
            qq = get_object_or_404(QuizQuestion, id=request.POST.get('quiz_question_id'), quiz=quiz)
            direction = request.POST.get('direction')
            items = list(quiz.manual_questions.order_by('sequence'))
            idx = next((i for i, x in enumerate(items) if x.id == qq.id), None)
            if idx is not None:
                swap = idx - 1 if direction == 'up' and idx > 0 else (idx + 1 if direction == 'down' and idx < len(items) - 1 else None)
                if swap is not None:
                    other = items[swap]
                    temp = qq.sequence
                    qq.sequence = 99999
                    qq.save(update_fields=['sequence'])
                    other.sequence, qq.sequence = temp, other.sequence
                    other.save(update_fields=['sequence'])
                    qq.save(update_fields=['sequence'])
            return redirect('college_001:quiz_questions_manage', quiz_id=quiz.id)

    if request.GET.get('download_errors') == '1':
        errs = request.session.get(f'quiz_import_errors_{quiz.id}', [])
        content = generate_question_error_report(errs)
        resp = HttpResponse(
            content,
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        resp['Content-Disposition'] = f'attachment; filename="quiz-{quiz.id}-import-errors.xlsx"'
        return resp

    quiz_questions = list(
        quiz.manual_questions.select_related('question', 'section').prefetch_related('question__options').order_by('sequence')
    )
    for qq in quiz_questions:
        opts = list(qq.question.options.order_by('sequence'))
        for idx, o in enumerate(opts):
            o.letter = chr(97 + idx)
        qq.ordered_options = opts
        qq.correct_texts = [o.text for o in opts if o.is_correct]
        qq.script_id = f'q-edit-data-{qq.id}'
        qq.edit_payload = {
            'id': qq.id,
            'prompt': qq.question.prompt,
            'marks': str(qq.points),
            'has_image': bool(qq.question.image),
            'options': [{'text': o.text, 'is_correct': o.is_correct} for o in opts],
        }
    attached_ids = {qq.question_id for qq in quiz_questions}
    bank_questions = list(
        QuestionBankQuestion.objects.filter(
            college=request.college, owner=quiz.faculty_owner,
            subject=quiz.course_offering.subject, is_archived=False,
        ).exclude(id__in=attached_ids).select_related('unit', 'topic').order_by('-id')
    )
    total_marks = sum((qq.points for qq in quiz_questions), Decimal('0'))
    passing_marks = (total_marks * (quiz.passing_percentage or Decimal('0')) / Decimal('100')).quantize(Decimal('0.01'))
    stored_errors = request.session.get(f'quiz_import_errors_{quiz.id}', [])
    return render(request, 'shivaji_polytechnic_college/quizzes/quiz_questions.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'quiz': quiz,
        'sections': sections, 'quiz_questions': quiz_questions,
        'bank_questions': bank_questions, 'total_marks': total_marks,
        'passing_marks': passing_marks,
        'has_attempts': has_attempts,
        'now': timezone.now(),
        'import_preview': import_preview, 'import_errors': import_errors,
        'has_error_report': bool(stored_errors),
    })


@role_required(CollegeAccount.Role.FACULTY)
def question_bank(request, question_id=None):
    question = None
    if question_id:
        question = get_object_or_404(
            QuestionBankQuestion, id=question_id, owner=request.college_account,
            college=request.college, is_archived=False,
        )
    form = QuestionBankForm(
        request.POST or None, instance=question, faculty=request.college_account,
        college=request.college,
    )
    if request.method == 'POST' and form.is_valid():
        save_bank_question(form, request.college_account, request.college)
        messages.success(request, 'Private question saved with version history.')
        return redirect('college_001:question_bank')
    questions = QuestionBankQuestion.objects.filter(
        owner=request.college_account, college=request.college, is_archived=False,
    ).select_related('subject', 'unit', 'topic').order_by('subject__code', 'unit__sequence', 'id')
    versions = (
        question.versions.order_by('-version_number')
        if question else []
    )
    return render(request, 'shivaji_polytechnic_college/quizzes/question_bank.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'form': form,
        'questions': questions, 'editing_question': question,
        'versions': versions,
    })


@require_POST
@role_required(CollegeAccount.Role.FACULTY)
def question_archive(request, question_id):
    question = get_object_or_404(
        QuestionBankQuestion, id=question_id, owner=request.college_account,
        college=request.college,
    )
    question.is_archived = True
    question.save(update_fields=['is_archived', 'updated_at'])
    messages.success(request, 'Question archived; historical attempt snapshots are preserved.')
    return redirect('college_001:question_bank')


@role_required(CollegeAccount.Role.FACULTY, CollegeAccount.Role.HOD, CollegeAccount.Role.ADMIN)
def quiz_grading(request, quiz_id):
    quiz = faculty_quiz(quiz_id, request.college_account, request.college)
    pending = AttemptAnswer.objects.filter(
        attempt_question__attempt__quiz=quiz,
        attempt_question__question_snapshot__type__in=MANUAL_QUESTION_TYPES,
        attempt_question__attempt__state__in=(
            QuizAttempt.State.SUBMITTED, QuizAttempt.State.EXPIRED,
        ),
        graded_at__isnull=True,
    ).select_related(
        'attempt_question__attempt__student__account', 'attempt_question__attempt',
    ).order_by('attempt_question__attempt__submitted_at')
    errors = {}
    if request.method == 'POST':
        answer = get_object_or_404(
            pending, id=request.POST.get('answer_id')
        )
        form = ManualGradeForm(request.POST)
        if form.is_valid() and form.cleaned_data['points_awarded'] <= answer.attempt_question.points:
            from .services import grade_short_answer
            grade_short_answer(
                answer.id, request.college_account, request.college,
                form.cleaned_data['points_awarded'], form.cleaned_data['feedback'],
            )
            messages.success(request, 'Short answer graded.')
            return redirect('college_001:quiz_grading', quiz_id=quiz.id)
        errors[answer.id] = form
    for answer in pending:
        answer.grade_form = errors.get(answer.id) or ManualGradeForm(
            initial={'points_awarded': 0}
        )
    return render(request, 'shivaji_polytechnic_college/quizzes/grading.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'quiz': quiz, 'answers': pending,
    })


@role_required(CollegeAccount.Role.FACULTY)
def quiz_publish(request, quiz_id):
    quiz = faculty_quiz(quiz_id, request.college_account, request.college)
    rows = performance_data(quiz)
    eligible = [row for row in rows if row['attempt'] and not QuizResult.objects.filter(
        quiz=quiz, student=row['student']
    ).exists()]
    if request.method == 'POST':
        student_ids = request.POST.getlist('student_ids')
        selected = student_ids if request.POST.get('scope') == 'individual' else None
        try:
            results = publish_results(
                quiz.id, request.college_account, request.college,
                student_ids=selected, confirmation=request.POST.get('confirmation', ''),
            )
            messages.success(request, f'Published {len(results)} result(s). Marks are locked.')
            return redirect('college_001:quiz_publish', quiz_id=quiz.id)
        except ValidationError as error:
            messages.error(request, '; '.join(error.messages))
    for row in eligible:
        row.result = row['attempt']
    return render(request, 'shivaji_polytechnic_college/quizzes/publish.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'quiz': quiz,
        'eligible': eligible, 'results': QuizResult.objects.filter(quiz=quiz),
        'events': QuizPublicationEvent.objects.filter(quiz=quiz).select_related(
            'published_by'
        ).order_by('-created_at'),
    })


@role_required(CollegeAccount.Role.FACULTY)
def quiz_retake(request, quiz_id):
    quiz = faculty_quiz(quiz_id, request.college_account, request.college)
    form = RetakeGrantForm(request.POST or None, quiz=quiz)
    if request.method == 'POST' and form.is_valid():
        try:
            grant_retake(
                quiz.id, request.college_account, request.college,
                form.cleaned_data['student'], form.cleaned_data['reason'],
            )
            messages.success(request, 'Special retake granted and student notified.')
            return redirect('college_001:quiz_retake', quiz_id=quiz.id)
        except ValidationError as error:
            form.add_error(None, '; '.join(error.messages))
    return render(request, 'shivaji_polytechnic_college/quizzes/retake.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'quiz': quiz, 'form': form,
        'grants': QuizRetakeGrant.objects.filter(quiz=quiz).select_related(
            'student__account', 'granted_by'
        ).order_by('-created_at'),
    })


@role_required(CollegeAccount.Role.FACULTY)
def quiz_extension(request, quiz_id):
    quiz = faculty_quiz(quiz_id, request.college_account, request.college)
    form = ExtensionForm(request.POST or None, quiz=quiz)
    if request.method == 'POST' and form.is_valid():
        try:
            extend_quiz(
                quiz.id, request.college_account, request.college,
                form.cleaned_data['new_ends_at'], form.cleaned_data['reason'],
                form.cleaned_data['division'],
            )
            messages.success(request, 'Quiz deadline extended and affected students notified.')
            return redirect('college_001:quiz_extension', quiz_id=quiz.id)
        except ValidationError as error:
            form.add_error(None, '; '.join(error.messages))
    return render(request, 'shivaji_polytechnic_college/quizzes/extension.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'quiz': quiz, 'form': form,
        'extensions': QuizExtension.objects.filter(quiz=quiz).select_related(
            'division', 'extended_by'
        ).order_by('-created_at'),
    })


@role_required(CollegeAccount.Role.FACULTY, CollegeAccount.Role.HOD, CollegeAccount.Role.ADMIN)
def quiz_analytics(request, quiz_id):
    quiz = faculty_quiz(quiz_id, request.college_account, request.college)
    if request.method == 'POST':
        action = request.POST.get('action')
        try:
            if action == 'extra_time':
                grant_student_extra_time(
                    int(request.POST.get('attempt_id')), request.college_account, request.college,
                    int(request.POST.get('extra_minutes', '10')), request.POST.get('reason', ''),
                )
                messages.success(request, 'Extra time granted and logged.')
            elif action == 'reopen_attempt':
                reopen_student_attempt(
                    int(request.POST.get('attempt_id')), request.college_account, request.college,
                    int(request.POST.get('extra_minutes', '15')), request.POST.get('reason', ''),
                )
                messages.success(request, 'Attempt reopened and logged.')
            elif action == 'reset_attempt':
                reset_student_attempt(
                    int(request.POST.get('attempt_id')), request.college_account, request.college,
                    request.POST.get('reason', ''),
                )
                messages.success(request, 'Attempt reset and audit logged.')
        except (ValidationError, ValueError) as exc:
            msg = '; '.join(exc.messages) if isinstance(exc, ValidationError) else 'Invalid request.'
            messages.error(request, msg)
        return redirect('college_001:quiz_analytics', quiz_id=quiz.id)

    div_filter = request.GET.get('division_id', '')
    search_q = request.GET.get('q', '').strip()
    tab_view = request.GET.get('roster_tab', 'attempted')
    roster = quiz_roster_status(quiz, division_id=div_filter, search=search_q)
    rows = performance_data(quiz)
    questions = question_analysis(quiz)
    classes = class_statistics(quiz)
    units_topics = unit_topic_analysis(quiz)
    format_name = request.GET.get('format')

    if format_name in ('attempted_xlsx', 'unattempted_xlsx'):
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        if format_name == 'attempted_xlsx':
            ws.title = 'Attempted Students'
            ws.append(['Roll Number', 'Student Name', 'Division', 'Marks Obtained', 'Maximum Marks', 'Percentage', 'Result', 'Status'])
            for r in roster['attempted_rows']:
                res_lbl = ('Pass' if r['passed'] else 'Fail') if r['percentage'] is not None else 'In Progress'
                ws.append([
                    r['roll_number'], r['student_name'], r['division'],
                    float(r['earned_points']) if r['earned_points'] is not None else '',
                    float(r['possible_points']) if r['possible_points'] is not None else '',
                    r['percentage'] if r['percentage'] is not None else '',
                    res_lbl,
                    r['status_label'],
                ])
            fname = f'quiz-{quiz.id}-attempted-students.xlsx'
        else:
            ws.title = 'Unattempted Students'
            ws.append(['Roll Number', 'Student Name', 'Division', 'Phone Number'])
            for r in roster['unattempted_rows']:
                ws.append([r['roll_number'], r['student_name'], r['division'], r['phone']])
            fname = f'quiz-{quiz.id}-unattempted-students.xlsx'
        buf = io.BytesIO()
        wb.save(buf)
        resp = HttpResponse(
            buf.getvalue(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        resp['Content-Disposition'] = f'attachment; filename="{fname}"'
        return resp

    if format_name == 'attempted_csv':
        resp = HttpResponse(content_type='text/csv')
        resp['Content-Disposition'] = f'attachment; filename="quiz-{quiz.id}-attempted-students.csv"'
        writer = csv.writer(resp)
        writer.writerow(['Roll Number', 'Student Name', 'Division', 'Marks Obtained', 'Maximum Marks', 'Percentage', 'Result', 'Status'])
        for r in roster['attempted_rows']:
            res_lbl = ('Pass' if r['passed'] else 'Fail') if r['percentage'] is not None else 'In Progress'
            writer.writerow([
                r['roll_number'], r['student_name'], r['division'],
                r['earned_points'] if r['earned_points'] is not None else '',
                r['possible_points'] if r['possible_points'] is not None else '',
                r['percentage'] if r['percentage'] is not None else '',
                res_lbl,
                r['status_label'],
            ])
        return resp

    if format_name == 'xlsx':
        from openpyxl import Workbook
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = 'Student Performance'
        sheet.append(['Student', 'Enrollment number', 'Attempts', 'Selected score', 'Possible', 'Evaluated'])
        for row in rows:
            attempt = row['attempt']
            sheet.append([
                row['student'].account.full_name,
                row['student'].account.enrollment_number,
                row['attempts'],
                float(attempt.earned_points) if attempt else '',
                float(attempt.possible_points) if attempt else '',
                bool(attempt and attempt.evaluation_complete),
            ])
        class_sheet = workbook.create_sheet('Class Statistics')
        class_sheet.append([
            'Class', 'Division', 'Students', 'Completed', 'Attempts',
            'Average earned points', 'Average possible points',
        ])
        for row in classes:
            class_sheet.append([
                row['program_class'], row['division'], row['students'],
                row['completed'], row['attempts'], float(row['average_points']),
                float(row['average_possible']),
            ])
        question_sheet = workbook.create_sheet('Question Analysis')
        question_sheet.append(['Question', 'Responses', 'Correct', 'Average points', 'Possible points'])
        for row in questions:
            question_sheet.append([
                row['question'].question_snapshot['prompt'],
                row['responses'], row['correct'], float(row['average_points']),
                float(row['possible_points']),
            ])
        unit_sheet = workbook.create_sheet('Unit Topic Analysis')
        unit_sheet.append(['Unit', 'Topic', 'Responses', 'Correct', 'Average points', 'Possible points'])
        for row in units_topics:
            unit_sheet.append([
                row['unit'], row['topic'], row['responses'], row['correct'],
                float(row['average_points']), float(row['average_possible']),
            ])
        output = io.BytesIO()
        workbook.save(output)
        response = HttpResponse(
            output.getvalue(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        response['Content-Disposition'] = f'attachment; filename="quiz-{quiz.id}-analytics.xlsx"'
        return response
    if format_name == 'pdf':
        from reportlab.lib.pagesizes import letter
        from reportlab.pdfgen import canvas
        output = io.BytesIO()
        pdf = canvas.Canvas(output, pagesize=letter)
        pdf.setTitle(f'Quiz analytics: {quiz.title}')
        pdf.drawString(40, 750, f'Quiz analytics: {quiz.title}')
        y = 720
        for row in rows:
            attempt = row['attempt']
            score = (
                f'{attempt.earned_points}/{attempt.possible_points}' if attempt else 'Not completed'
            )
            pdf.drawString(40, y, f"{row['student'].account.full_name}: {score} ({row['attempts']} attempts)")
            y -= 18
            if y < 50:
                pdf.showPage()
                y = 750
        pdf.showPage()
        pdf.drawString(40, 750, 'Question and unit/topic analysis')
        y = 720
        for row in questions:
            text = row['question'].question_snapshot['prompt'].replace('\n', ' ')[:100]
            pdf.drawString(40, y, f"{text} | {row['correct']}/{row['responses']} correct")
            y -= 18
            if y < 50:
                pdf.showPage()
                y = 750
        pdf.showPage()
        pdf.drawString(40, 750, 'Unit/topic and class statistics')
        y = 720
        for row in units_topics:
            pdf.drawString(
                40, y,
                f"{row['unit']} / {row['topic']}: {row['responses']} responses, "
                f"{row['average_points']:.2f}/{row['average_possible']:.2f} average",
            )
            y -= 18
            if y < 80:
                pdf.showPage()
                y = 750
        for row in classes:
            pdf.drawString(
                40, y,
                f"{row['program_class']} {row['division']}: "
                f"{row['completed']}/{row['students']} completed, {row['attempts']} attempts",
            )
            y -= 18
            if y < 50:
                pdf.showPage()
                y = 750
        pdf.save()
        response = HttpResponse(output.getvalue(), content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="quiz-{quiz.id}-analytics.pdf"'
        return response

    from ..models import Division
    divisions = list(Division.objects.filter(
        college=request.college,
        program_class=quiz.course_offering.program_class,
        academic_year=quiz.course_offering.academic_year,
    ).order_by('name'))
    return render(request, 'shivaji_polytechnic_college/quizzes/analytics.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'quiz': quiz,
        'rows': rows, 'questions': questions,
        'classes': classes, 'units_topics': units_topics,
        'roster': roster, 'divisions': divisions,
        'selected_division': div_filter, 'search_q': search_q,
        'roster_tab': tab_view,
        'audit_logs': QuizAuditLog.objects.filter(quiz=quiz).select_related('actor', 'target_student__account')[:25],
    })


@role_required(CollegeAccount.Role.FACULTY, CollegeAccount.Role.HOD, CollegeAccount.Role.ADMIN)
def faculty_attempt_review(request, quiz_id, attempt_id):
    quiz = faculty_quiz(quiz_id, request.college_account, request.college)
    attempt = get_object_or_404(
        QuizAttempt.objects.select_related('student__account'),
        id=attempt_id, quiz=quiz,
    )
    if request.method == 'POST' and request.POST.get('action') == 'adjust_mark':
        ans = get_object_or_404(AttemptAnswer, id=request.POST.get('answer_id'), attempt_question__attempt=attempt)
        reason = request.POST.get('reason', '').strip()
        try:
            new_pts = Decimal(str(request.POST.get('points_awarded', '0')).strip())
            if new_pts < 0 or new_pts > ans.attempt_question.points:
                raise ValidationError('Marks must be between 0 and question max marks.')
            if QuizResult.objects.filter(quiz=quiz, student=attempt.student).exists():
                raise ValidationError('Published results are locked and cannot be edited.')
            old_pts = ans.points_awarded
            ans.points_awarded = new_pts
            ans.feedback = request.POST.get('feedback', '').strip()
            ans.graded_by = request.college_account
            ans.graded_at = timezone.now()
            ans.is_correct = (new_pts == ans.attempt_question.points)
            ans.save()
            items = list(attempt.questions.select_related('answer'))
            attempt.earned_points = sum((it.answer.points_awarded for it in items), Decimal('0'))
            attempt.evaluation_complete = all(
                it.question_snapshot['type'] not in MANUAL_QUESTION_TYPES or it.answer.graded_at is not None
                for it in items
            )
            attempt.save(update_fields=['earned_points', 'evaluation_complete'])
            log_quiz_audit(
                quiz, request.college_account, 'adjust_marks',
                reason=reason or 'Teacher mark adjustment',
                target_student=attempt.student,
                metadata={'attempt_id': attempt.id, 'old_points': str(old_pts), 'new_points': str(new_pts)},
            )
            messages.success(request, 'Marks and feedback updated.')
        except (ValidationError, InvalidOperation, ValueError) as exc:
            msg = '; '.join(exc.messages) if isinstance(exc, ValidationError) else 'Invalid marks.'
            messages.error(request, msg)
        return redirect('college_001:faculty_attempt_review', quiz_id=quiz.id, attempt_id=attempt.id)

    items = list(attempt.questions.select_related('answer').order_by('sequence'))
    return render(request, 'shivaji_polytechnic_college/quizzes/faculty_attempt_review.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'quiz': quiz,
        'attempt': attempt, 'items': items,
        'monitoring_events': attempt.monitoring_events.order_by('-created_at'),
    })


@role_required(CollegeAccount.Role.STUDENT)
def student_quiz_list(request, offering_id):
    student = _student_profile(request)
    enrolled = CourseEnrollment.objects.filter(
        offering_id=offering_id, offering__college=request.college,
        is_active=True,
    ).filter(
        Q(student_profile=student)
        | Q(
            student_profile__isnull=True, student_id=student.account_id,
        )
    ).exists()
    if not enrolled:
        raise PermissionDenied
    offering = get_object_or_404(
        CourseOffering, id=offering_id, college=request.college,
        is_active=True,
    )
    quizzes = Quiz.objects.filter(
        college=request.college, course_offering=offering,
    ).filter(
        Q(status__in=(Quiz.Status.PUBLISHED, Quiz.Status.SCHEDULED))
        | Q(status=Quiz.Status.ARCHIVED, attempts__student=student)
    ).distinct().order_by('starts_at')
    return render(request, 'shivaji_polytechnic_college/quizzes/student_list.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'offering': offering,
        'quizzes': quizzes,
    })


@role_required(CollegeAccount.Role.STUDENT)
def student_all_quizzes(request):
    from ..services.academic import sync_semester_offerings_and_enrollments
    student = _student_profile(request)
    if student.department and student.semester:
        sync_semester_offerings_and_enrollments(
            request.college, student.department, student.semester, student.academic_year,
            student_profile=student,
        )
    enrollments = CourseEnrollment.objects.filter(
        offering__college=request.college, offering__is_active=True, is_active=True,
    ).filter(
        Q(student_profile=student) | Q(student_profile__isnull=True, student_id=student.account_id)
    ).values_list('offering_id', flat=True)
    quizzes = list(Quiz.objects.filter(
        college=request.college, course_offering_id__in=enrollments,
    ).filter(
        Q(status__in=(Quiz.Status.PUBLISHED, Quiz.Status.SCHEDULED))
        | Q(status=Quiz.Status.ARCHIVED, attempts__student=student)
    ).select_related('course_offering', 'course_offering__subject', 'faculty_owner').distinct().order_by('starts_at'))

    now = timezone.now()
    groups = {'in_progress': [], 'available': [], 'upcoming': [], 'completed': [], 'missed': [], 'published': []}
    for q in quizzes:
        closing = q.closing_time_for(student)
        atts = list(QuizAttempt.objects.filter(quiz=q, student=student).order_by('-attempt_number'))
        res = QuizResult.objects.filter(quiz=q, student=student).first()
        active_att = next((a for a in atts if a.state == QuizAttempt.State.IN_PROGRESS), None)
        q.latest_attempt = atts[0] if atts else None
        q.published_result = res
        q.closing_at = closing
        if active_att:
            groups['in_progress'].append(q)
        elif res:
            groups['published'].append(q)
        elif atts:
            groups['completed'].append(q)
        elif now < q.starts_at:
            groups['upcoming'].append(q)
        elif now <= closing:
            groups['available'].append(q)
        else:
            groups['missed'].append(q)

    return render(request, 'shivaji_polytechnic_college/quizzes/student_hub.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'groups': groups, 'quizzes': quizzes,
    })


def _format_duration(seconds):
    seconds = max(0, int(seconds))
    mins, secs = divmod(seconds, 60)
    hrs, mins = divmod(mins, 60)
    parts = []
    if hrs:
        parts.append(f'{hrs} hr{"s" if hrs != 1 else ""}')
    if mins:
        parts.append(f'{mins} min{"s" if mins != 1 else ""}')
    if secs or not parts:
        parts.append(f'{secs} sec{"s" if secs != 1 else ""}')
    return ' '.join(parts)


@role_required(CollegeAccount.Role.STUDENT)
def student_quiz_detail(request, quiz_id):
    student = _student_profile(request)
    quiz = student_quiz(quiz_id, student, request.college)
    attempts = list(QuizAttempt.objects.filter(quiz=quiz, student=student).order_by('attempt_number'))
    for att in attempts:
        if att.submitted_at and att.started_at:
            att.duration_display = _format_duration((att.submitted_at - att.started_at).total_seconds())
        else:
            att.duration_display = 'In progress'
    attempt = attempts[-1] if attempts else None
    result = QuizResult.objects.filter(quiz=quiz, student=student).first()
    closing_at = quiz.closing_time_for(student)
    if request.method == 'POST':
        try:
            attempt = start_attempt(
                quiz.id, student, request.college,
                password=request.POST.get('password', ''),
            )
            return redirect('college_001:quiz_attempt', attempt_id=attempt.id)
        except ValidationError as error:
            messages.error(request, '; '.join(error.messages))

    total_q = (
        quiz.random_question_count if quiz.selection_mode == Quiz.Selection.RANDOM
        else quiz.manual_questions.count()
    )
    max_marks = (
        sum((qq.points for qq in quiz.manual_questions.all()), Decimal('0'))
        if quiz.selection_mode == Quiz.Selection.MANUAL
        else Decimal(total_q) * (quiz.default_marks or Decimal('1'))
    )
    passing_marks = (max_marks * (quiz.passing_percentage or Decimal('0')) / Decimal('100')).quantize(Decimal('0.01'))
    attempts_used = len(attempts)
    attempts_remaining = max(0, quiz.attempt_limit - attempts_used) if quiz.attempt_limit else None
    perm = quiz_review_permissions(quiz, result, attempt)
    return render(request, 'shivaji_polytechnic_college/quizzes/student_detail.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'quiz': quiz,
        'attempt': attempt, 'attempts': attempts,
        'attempts_used': attempts_used, 'attempts_remaining': attempts_remaining,
        'total_questions': total_q, 'max_marks': max_marks, 'passing_marks': passing_marks,
        'result': result if perm['show_scores'] else None,
        'has_published_result': bool(result),
        'perm': perm, 'closing_at': closing_at,
        'now': timezone.now(),
    })


@role_required(CollegeAccount.Role.STUDENT)
def student_quiz_attempt(request, attempt_id):
    student = _student_profile(request)
    attempt = get_object_or_404(
        QuizAttempt.objects.select_related('quiz', 'student__account'),
        id=attempt_id, student=student,
    )
    quiz = student_quiz(attempt.quiz_id, student, request.college)
    if attempt.state != QuizAttempt.State.IN_PROGRESS:
        return redirect('college_001:student_quiz_detail', quiz_id=quiz.id)
    now = timezone.now()
    closing = min(attempt.expires_at, quiz.closing_time_for(student))
    if now >= closing:
        submit_attempt(attempt.id, student)
        messages.info(request, 'Your attempt was automatically submitted when its time expired.')
        return redirect('college_001:student_quiz_detail', quiz_id=quiz.id)
    questions = []
    answered_count = 0
    flagged_count = 0
    for item in attempt.questions.select_related('answer').order_by('sequence'):
        snapshot = item.question_snapshot
        display_options = [
            {
                'index': option_index,
                'letter': chr(97 + pos),
                'text': snapshot['options'][option_index]['text'],
            }
            for pos, option_index in enumerate(item.option_order)
        ]
        is_answered = item.answer.answer is not None
        is_flagged = bool(item.answer.is_flagged)
        if is_answered:
            answered_count += 1
        if is_flagged:
            flagged_count += 1
        questions.append({
            'item': item, 'prompt': snapshot['prompt'],
            'kind': snapshot['type'], 'options': display_options,
            'image_url': snapshot.get('image_url', ''),
            'section_title': item.section_title,
            'is_answered': is_answered, 'is_flagged': is_flagged,
        })
    return render(request, 'shivaji_polytechnic_college/quizzes/attempt.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'attempt': attempt,
        'student': student, 'quiz': quiz, 'questions': questions,
        'answered_count': answered_count,
        'unanswered_count': len(questions) - answered_count,
        'flagged_count': flagged_count,
        'deadline_ms': int(closing.timestamp() * 1000),
        'server_now_ms': int(now.timestamp() * 1000),
        'remaining_seconds': max(0, int((closing - now).total_seconds())),
    })


@require_POST
@role_required(CollegeAccount.Role.STUDENT)
def student_save_answer(request, attempt_id):
    student = _student_profile(request)
    clear_flag = request.POST.get('clear_response') == '1'
    flag_raw = request.POST.get('is_flagged')
    is_flagged = None if flag_raw is None else (flag_raw in ('1', 'true', 'True'))
    answer_value = None if (is_flagged is not None and 'answer' not in request.POST and not clear_flag) else request.POST.getlist('answer')
    try:
        answer = save_answer(
            attempt_id, student, int(request.POST.get('sequence', '0')),
            answer_value, is_flagged=is_flagged, clear_response=clear_flag,
        )
    except (ValidationError, ValueError) as error:
        message = '; '.join(error.messages) if isinstance(error, ValidationError) else 'Invalid question.'
        return JsonResponse({'ok': False, 'error': message}, status=400)
    if answer is None:
        return JsonResponse({'ok': False, 'expired': True}, status=409)
    return JsonResponse({
        'ok': True,
        'saved_at': answer.saved_at.isoformat(),
        'is_answered': answer.answer is not None,
        'is_flagged': answer.is_flagged,
    })


@role_required(CollegeAccount.Role.STUDENT)
def student_attempt_summary(request, attempt_id):
    student = _student_profile(request)
    attempt = get_object_or_404(
        QuizAttempt.objects.select_related('quiz', 'student__account'),
        id=attempt_id, student=student,
    )
    quiz = student_quiz(attempt.quiz_id, student, request.college)
    if attempt.state != QuizAttempt.State.IN_PROGRESS:
        return redirect('college_001:student_quiz_results', quiz_id=quiz.id)
    now = timezone.now()
    closing = min(attempt.expires_at, quiz.closing_time_for(student))
    if now >= closing:
        submit_attempt(attempt.id, student)
        messages.info(request, 'Your attempt was automatically submitted when its time expired.')
        return redirect('college_001:student_quiz_results', quiz_id=quiz.id)
    items = list(attempt.questions.select_related('answer').order_by('sequence'))
    answered_count = sum(1 for it in items if it.answer.answer is not None)
    flagged_count = sum(1 for it in items if it.answer.is_flagged)
    return render(request, 'shivaji_polytechnic_college/quizzes/attempt_summary.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'quiz': quiz,
        'attempt': attempt, 'items': items,
        'answered_count': answered_count,
        'unanswered_count': len(items) - answered_count,
        'flagged_count': flagged_count,
        'deadline_ms': int(closing.timestamp() * 1000),
        'server_now_ms': int(now.timestamp() * 1000),
        'remaining_seconds': max(0, int((closing - now).total_seconds())),
    })


@require_POST
@role_required(CollegeAccount.Role.STUDENT)
def student_submit_attempt(request, attempt_id):
    student = _student_profile(request)
    attempt = submit_attempt(
        attempt_id, student, submission_key=request.POST.get('submission_key')
    )
    messages.success(request, 'Your quiz attempt has been submitted.')
    return redirect('college_001:student_quiz_results', quiz_id=attempt.quiz_id)


@require_POST
@role_required(CollegeAccount.Role.STUDENT)
def student_monitoring_event(request, attempt_id):
    student = _student_profile(request)
    attempt = get_object_or_404(QuizAttempt, id=attempt_id, student=student)
    record_tab_switch(attempt, student)
    return JsonResponse({'ok': True})


@role_required(CollegeAccount.Role.STUDENT)
def student_quiz_results(request, quiz_id):
    student = _student_profile(request)
    quiz = student_quiz(quiz_id, student, request.college)
    result = QuizResult.objects.filter(quiz=quiz, student=student).select_related('attempt').first()
    attempt_history = list(QuizAttempt.objects.filter(
        quiz=quiz, student=student,
        state__in=(QuizAttempt.State.SUBMITTED, QuizAttempt.State.EXPIRED),
    ).order_by('attempt_number'))
    for att in attempt_history:
        att.duration_display = (
            _format_duration((att.submitted_at - att.started_at).total_seconds())
            if att.submitted_at and att.started_at else '-'
        )
        att.percentage = (
            round(float(att.earned_points) * 100.0 / float(att.possible_points), 1)
            if att.possible_points else 0
        )

    latest_attempt = attempt_history[-1] if attempt_history else None
    target_attempt = result.attempt if result else latest_attempt
    perm = quiz_review_permissions(quiz, result, latest_attempt)
    show_scores = perm['show_scores']
    can_review = perm['can_review']
    opts = perm['options']

    review_questions = []
    if can_review and target_attempt:
        for item in target_attempt.questions.select_related('answer').order_by('sequence'):
            snapshot = item.question_snapshot
            raw_ans = item.answer.answer
            display_ans = raw_ans
            if snapshot['type'] in (
                QuestionBankQuestion.Type.SINGLE,
                QuestionBankQuestion.Type.TRUE_FALSE,
            ) and isinstance(raw_ans, int):
                display_ans = snapshot['options'][raw_ans]['text']
            elif snapshot['type'] == QuestionBankQuestion.Type.MULTIPLE and isinstance(raw_ans, list):
                display_ans = ', '.join(
                    snapshot['options'][index]['text'] for index in raw_ans
                )

            if raw_ans is None:
                q_status = 'unanswered'
            elif snapshot['type'] in MANUAL_QUESTION_TYPES and item.answer.graded_at is None:
                q_status = 'pending'
            elif item.answer.is_correct:
                q_status = 'correct'
            elif item.answer.points_awarded and item.answer.points_awarded > 0:
                q_status = 'partial'
            else:
                q_status = 'incorrect'

            display_options = [
                {
                    'index': opt_idx,
                    'letter': chr(97 + pos),
                    'text': snapshot['options'][opt_idx]['text'],
                    'selected': (opt_idx == raw_ans) if isinstance(raw_ans, int) else (opt_idx in raw_ans if isinstance(raw_ans, list) else False),
                    'is_correct': snapshot['options'][opt_idx]['is_correct'] if opts.get('show_correct_answer') else False,
                }
                for pos, opt_idx in enumerate(item.option_order)
            ]
            review_questions.append({
                'sequence': item.sequence,
                'section_title': item.section_title,
                'prompt': snapshot['prompt'],
                'image_url': snapshot.get('image_url', ''),
                'kind': snapshot['type'],
                'options': display_options,
                'explanation': snapshot.get('explanation', '') if opts.get('show_explanation') else '',
                'answer': display_ans if opts.get('show_student_answer') else None,
                'is_flagged': item.answer.is_flagged,
                'q_status': q_status if opts.get('show_correct_status') else 'neutral',
                'points_awarded': item.answer.points_awarded if opts.get('show_question_marks') else None,
                'points': item.points,
                'feedback': item.answer.feedback if opts.get('show_feedback') else '',
                'correct_options': [
                    option['text'] for option in snapshot['options'] if option['is_correct']
                ] if opts.get('show_correct_answer') else [],
                'accepted_answers': snapshot.get('accepted_answers', []) if opts.get('show_correct_answer') else [],
            })

    summary_attempt = target_attempt if show_scores else None
    summary_pct = (
        round(float(summary_attempt.earned_points) * 100.0 / float(summary_attempt.possible_points), 1)
        if summary_attempt and summary_attempt.possible_points else 0
    )
    summary_passed = bool(summary_attempt and summary_pct >= float(quiz.passing_percentage or 0))
    if not show_scores:
        result = None
    return render(request, 'shivaji_polytechnic_college/quizzes/results.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'quiz': quiz,
        'result': result, 'summary_attempt': summary_attempt,
        'summary_pct': summary_pct, 'summary_passed': summary_passed,
        'attempt_history': attempt_history if quiz.show_attempt_history else [],
        'can_review': can_review, 'show_scores': show_scores, 'opts': opts,
        'review_questions': review_questions,
    })


@role_required(CollegeAccount.Role.STUDENT)
def student_notifications(request):
    student = _student_profile(request)
    notifications = QuizNotification.objects.filter(
        recipient=student, college=request.college,
    ).select_related('quiz')
    return render(request, 'shivaji_polytechnic_college/quizzes/notifications.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'notifications': notifications,
    })


@require_POST
@role_required(CollegeAccount.Role.STUDENT)
def student_mark_notification_read(request, notification_id):
    student = _student_profile(request)
    notification = get_object_or_404(
        QuizNotification, id=notification_id, recipient=student,
        college=request.college,
    )
    notification.read_at = timezone.now()
    notification.save(update_fields=['read_at'])
    return redirect('college_001:quiz_notifications')
