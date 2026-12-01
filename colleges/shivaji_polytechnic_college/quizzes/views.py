import io

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse, JsonResponse
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..models import (
    CollegeAccount, CourseEnrollment, CourseOffering, FacultyCourseAssignment,
    StudentProfile,
)
from ..permissions import role_required
from .forms import (
    ExtensionForm, ManualGradeForm, QuestionBankForm, QuizForm,
    RetakeGrantForm,
)
from .models import (
    AttemptAnswer, QuestionBankQuestion, Quiz, QuizAttempt,
    QuizExtension, QuizPublicationEvent, QuizRetakeGrant,
    QuizNotification, QuizResult,
)
from .services import (
    class_statistics, extend_quiz, faculty_quiz, grant_retake,
    performance_data, publish_results, question_analysis, record_tab_switch,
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


@role_required(CollegeAccount.Role.FACULTY)
def faculty_quizzes(request):
    quizzes = Quiz.objects.filter(
        college=request.college, faculty_owner=request.college_account,
        course_offering__in=_faculty_courses(request.college_account, request.college),
    ).select_related('course_offering').order_by('-updated_at')
    return render(request, 'shivaji_polytechnic_college/quizzes/faculty_list.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'quizzes': quizzes,
    })


@role_required(CollegeAccount.Role.FACULTY)
def quiz_manage(request, quiz_id=None):
    quiz = faculty_quiz(
        quiz_id, request.college_account, request.college
    ) if quiz_id else None
    if request.method == 'POST' and request.POST.get('action') == 'archive':
        quiz.status = Quiz.Status.ARCHIVED
        quiz.save(update_fields=['status', 'updated_at'])
        messages.success(request, 'Quiz archived.')
        return redirect('college_001:faculty_quizzes')
    if quiz and QuizAttempt.objects.filter(quiz=quiz).exists():
        return render(request, 'shivaji_polytechnic_college/quizzes/quiz_locked.html', {
            'college': request.college, 'account': request.college_account,
            'role': request.college_account.role, 'quiz': quiz,
        })
    form = QuizForm(
        request.POST or None, instance=quiz, faculty=request.college_account,
        college=request.college,
    )
    if request.method == 'POST' and request.POST.get('action') == 'save_quiz':
        if form.is_valid():
            saved = save_quiz_form(
                form, request.college_account, request.college, instance=quiz
            )
            messages.success(request, 'Quiz configuration saved.')
            return redirect('college_001:quiz_manage', quiz_id=saved.id)
    return render(request, 'shivaji_polytechnic_college/quizzes/quiz_form.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'form': form, 'quiz': quiz,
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


@role_required(CollegeAccount.Role.FACULTY)
def quiz_grading(request, quiz_id):
    quiz = faculty_quiz(quiz_id, request.college_account, request.college)
    pending = AttemptAnswer.objects.filter(
        attempt_question__attempt__quiz=quiz,
        attempt_question__question_snapshot__type=QuestionBankQuestion.Type.SHORT,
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


@role_required(CollegeAccount.Role.FACULTY)
def quiz_analytics(request, quiz_id):
    quiz = faculty_quiz(quiz_id, request.college_account, request.college)
    rows = performance_data(quiz)
    questions = question_analysis(quiz)
    classes = class_statistics(quiz)
    units_topics = unit_topic_analysis(quiz)
    format_name = request.GET.get('format')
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
    return render(request, 'shivaji_polytechnic_college/quizzes/analytics.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'quiz': quiz,
        'rows': rows, 'questions': questions,
        'classes': classes, 'units_topics': units_topics,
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
def student_quiz_detail(request, quiz_id):
    student = _student_profile(request)
    quiz = student_quiz(quiz_id, student, request.college)
    attempt = QuizAttempt.objects.filter(quiz=quiz, student=student).order_by('-attempt_number').first()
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
    return render(request, 'shivaji_polytechnic_college/quizzes/student_detail.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'quiz': quiz,
        'attempt': attempt,
        'result': result if quiz.review_visibility != Quiz.Review.HIDDEN else None,
        'has_published_result': bool(result),
        'closing_at': closing_at,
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
    closing = min(attempt.expires_at, quiz.closing_time_for(student))
    if timezone.now() >= closing:
        submit_attempt(attempt.id, student)
        messages.info(request, 'Your attempt was automatically submitted when its time expired.')
        return redirect('college_001:student_quiz_detail', quiz_id=quiz.id)
    questions = []
    for item in attempt.questions.select_related('answer').order_by('sequence'):
        snapshot = item.question_snapshot
        display_options = [
            {'index': option_index, 'text': snapshot['options'][option_index]['text']}
            for option_index in item.option_order
        ]
        questions.append({
            'item': item, 'prompt': snapshot['prompt'],
            'kind': snapshot['type'], 'options': display_options,
        })
    return render(request, 'shivaji_polytechnic_college/quizzes/attempt.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'attempt': attempt,
        'quiz': quiz, 'questions': questions,
        'deadline_ms': int(closing.timestamp() * 1000),
        'remaining_seconds': max(0, int((closing - timezone.now()).total_seconds())),
    })


@require_POST
@role_required(CollegeAccount.Role.STUDENT)
def student_save_answer(request, attempt_id):
    student = _student_profile(request)
    answer_value = request.POST.getlist('answer')
    try:
        answer = save_answer(
            attempt_id, student, int(request.POST.get('sequence', '0')),
            answer_value,
        )
    except (ValidationError, ValueError) as error:
        message = '; '.join(error.messages) if isinstance(error, ValidationError) else 'Invalid question.'
        return JsonResponse({'ok': False, 'error': message}, status=400)
    if answer is None:
        return JsonResponse({'ok': False, 'expired': True}, status=409)
    return JsonResponse({'ok': True, 'saved_at': answer.saved_at.isoformat()})


@require_POST
@role_required(CollegeAccount.Role.STUDENT)
def student_submit_attempt(request, attempt_id):
    student = _student_profile(request)
    attempt = submit_attempt(
        attempt_id, student, submission_key=request.POST.get('submission_key')
    )
    messages.success(request, 'Your quiz attempt has been submitted.')
    return redirect('college_001:student_quiz_detail', quiz_id=attempt.quiz_id)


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
    attempt_history = []
    if quiz.show_attempt_history:
        attempt_history = QuizAttempt.objects.filter(
            quiz=quiz, student=student,
            state__in=(QuizAttempt.State.SUBMITTED, QuizAttempt.State.EXPIRED),
        ).order_by('attempt_number')
    show_scores = quiz.review_visibility != Quiz.Review.HIDDEN
    can_review = quiz.review_visibility == Quiz.Review.AFTER_PUBLICATION and bool(result)
    review_questions = []
    if can_review:
        for item in result.attempt.questions.select_related('answer').order_by('sequence'):
            snapshot = item.question_snapshot
            answer_value = item.answer.answer
            if snapshot['type'] in (
                QuestionBankQuestion.Type.SINGLE,
                QuestionBankQuestion.Type.TRUE_FALSE,
            ) and isinstance(answer_value, int):
                answer_value = snapshot['options'][answer_value]['text']
            elif snapshot['type'] == QuestionBankQuestion.Type.MULTIPLE and isinstance(answer_value, list):
                answer_value = ', '.join(
                    snapshot['options'][index]['text'] for index in answer_value
                )
            review_questions.append({
                'prompt': snapshot['prompt'],
                'explanation': snapshot.get('explanation', ''),
                'answer': answer_value,
                'points_awarded': item.answer.points_awarded,
                'points': item.points,
                'correct_options': [
                    option['text'] for option in snapshot['options'] if option['is_correct']
                ],
                'accepted_answers': snapshot.get('accepted_answers', []),
            })
    if not show_scores:
        result = None
    return render(request, 'shivaji_polytechnic_college/quizzes/results.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'quiz': quiz,
        'result': result, 'attempt_history': attempt_history,
        'can_review': can_review, 'show_scores': show_scores,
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
