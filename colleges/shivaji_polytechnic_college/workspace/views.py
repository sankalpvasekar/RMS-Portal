from datetime import date, timedelta
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..models import CollegeAccount, CourseEnrollment, CourseOffering, StudentProfile
from ..permissions import COLLEGE_SESSION_KEY, role_required
from .forms import StudentCourseNoteForm, StudentTaskForm, StudyGoalForm
from .models import StudentActivityLog, StudentCourseNote, StudentTask, StudyGoal
from .services import (
    calculate_learning_streak,
    get_student_upcoming_deadlines,
    get_student_upcoming_live_classes,
    log_student_activity,
)


def _get_student(request):
    account_id = request.session.get(COLLEGE_SESSION_KEY)
    account = get_object_or_404(CollegeAccount, id=account_id, is_active=True)
    return get_object_or_404(StudentProfile, account=account)


@role_required(CollegeAccount.Role.STUDENT)
def student_workspace_dashboard(request):
    student = _get_student(request)
    streak_data = calculate_learning_streak(student)

    # Goals
    today = timezone.localdate()
    today_goals = StudyGoal.objects.filter(student=student, target_date=today)
    active_goals_count = today_goals.count()
    completed_goals_count = today_goals.filter(is_completed=True).count()

    # Tasks
    all_pending_tasks = StudentTask.objects.filter(student=student, is_completed=False)
    urgent_tasks_count = all_pending_tasks.filter(priority=StudentTask.Priority.URGENT).count()
    tasks = all_pending_tasks[:10]

    # Enrolled courses & progress
    enrollments = CourseEnrollment.objects.filter(
        student_profile=student, is_active=True, offering__is_active=True
    ).select_related('offering')

    # Upcoming deadlines & live classes
    deadlines = get_student_upcoming_deadlines(student)
    live_classes = get_student_upcoming_live_classes(student)

    # Recent notes
    recent_notes = StudentCourseNote.objects.filter(student=student)[:5]

    # Activity history
    recent_activity = StudentActivityLog.objects.filter(student=student)[:8]

    context = {
        'student': student,
        'streak_data': streak_data,
        'today_goals': today_goals,
        'active_goals_count': active_goals_count,
        'completed_goals_count': completed_goals_count,
        'tasks': tasks,
        'urgent_tasks_count': urgent_tasks_count,
        'enrollments': enrollments,
        'deadlines': deadlines[:6],
        'live_classes': live_classes,
        'recent_notes': recent_notes,
        'recent_activity': recent_activity,
    }
    return render(request, 'shivaji_polytechnic_college/workspace/dashboard.html', context)


@role_required(CollegeAccount.Role.STUDENT)
def study_planner(request):
    student = _get_student(request)
    today = timezone.localdate()

    if request.method == 'POST':
        form = StudyGoalForm(request.POST)
        if form.is_valid():
            goal = form.save(commit=False)
            goal.student = student
            goal.save()
            log_student_activity(student, 'note_save', f'Created study goal: {goal.title}', goal.pk)
            messages.success(request, 'Study goal saved successfully.')
            return redirect('college_001:study_planner')
    else:
        form = StudyGoalForm(initial={'target_date': today})

    daily_goals = StudyGoal.objects.filter(student=student, period=StudyGoal.Period.DAILY).order_by('-target_date')[:15]
    weekly_goals = StudyGoal.objects.filter(student=student, period=StudyGoal.Period.WEEKLY).order_by('-target_date')[:10]

    return render(request, 'shivaji_polytechnic_college/workspace/study_planner.html', {
        'student': student,
        'form': form,
        'daily_goals': daily_goals,
        'weekly_goals': weekly_goals,
    })


@role_required(CollegeAccount.Role.STUDENT)
@require_POST
def toggle_goal_complete(request, pk):
    student = _get_student(request)
    goal = get_object_or_404(StudyGoal, pk=pk, student=student)
    goal.mark_complete() if not goal.is_completed else None
    if not goal.is_completed:
        goal.is_completed = True
        goal.completed_at = timezone.now()
        goal.save(update_fields=['is_completed', 'completed_at'])
    messages.success(request, f'Goal marked completed: {goal.title}')
    return redirect('college_001:study_planner')


@role_required(CollegeAccount.Role.STUDENT)
def student_tasks_view(request):
    student = _get_student(request)
    if request.method == 'POST':
        form = StudentTaskForm(request.POST, student_profile=student)
        if form.is_valid():
            task = form.save(commit=False)
            task.student = student
            task.save()
            messages.success(request, 'Task added.')
            return redirect('college_001:student_tasks')
    else:
        form = StudentTaskForm(student_profile=student)

    pending_tasks = StudentTask.objects.filter(student=student, is_completed=False)
    completed_tasks = StudentTask.objects.filter(student=student, is_completed=True)[:15]

    return render(request, 'shivaji_polytechnic_college/workspace/tasks.html', {
        'student': student,
        'form': form,
        'pending_tasks': pending_tasks,
        'completed_tasks': completed_tasks,
    })


@role_required(CollegeAccount.Role.STUDENT)
@require_POST
def toggle_task_complete(request, pk):
    student = _get_student(request)
    task = get_object_or_404(StudentTask, pk=pk, student=student)
    task.toggle()
    return redirect('college_001:student_tasks')


@role_required(CollegeAccount.Role.STUDENT)
def student_notes_view(request):
    student = _get_student(request)
    if request.method == 'POST':
        form = StudentCourseNoteForm(request.POST, student_profile=student)
        if form.is_valid():
            note = form.save(commit=False)
            note.student = student
            note.save()
            log_student_activity(student, 'note_save', f'Saved study note for {note.offering.title}', note.pk)
            messages.success(request, 'Personal note saved.')
            return redirect('college_001:student_notes')
    else:
        form = StudentCourseNoteForm(student_profile=student)

    notes = StudentCourseNote.objects.filter(student=student).select_related('offering')
    return render(request, 'shivaji_polytechnic_college/workspace/notes.html', {
        'student': student,
        'form': form,
        'notes': notes,
    })


@role_required(CollegeAccount.Role.STUDENT)
def student_calendar_view(request):
    student = _get_student(request)
    deadlines = get_student_upcoming_deadlines(student)
    live_classes = get_student_upcoming_live_classes(student)
    tasks = StudentTask.objects.filter(
        student=student, is_completed=False, due_date__isnull=False
    ).order_by('due_date')

    calendar_items = []
    for d in deadlines:
        calendar_items.append({
            'date': timezone.localtime(d['deadline']).date(),
            'title': f"[{d['type'].upper()}] {d['title']} ({d['course']})",
            'type': d['type'],
        })
    for lc in live_classes:
        calendar_items.append({
            'date': timezone.localtime(lc.starts_at).date(),
            'title': f"[LIVE] {lc.title} ({lc.offering.title})",
            'type': 'live_class',
        })
    for t in tasks:
        calendar_items.append({
            'date': t.due_date,
            'title': f"[TASK] {t.title}",
            'type': 'task',
        })

    calendar_items.sort(key=lambda x: x['date'])

    return render(request, 'shivaji_polytechnic_college/workspace/calendar.html', {
        'student': student,
        'calendar_items': calendar_items,
    })
