from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from ..models import CollegeAccount, CourseOffering, CourseEnrollment, StudentProfile
from ..permissions import COLLEGE_SESSION_KEY, college_login_required, role_required
from .models import Announcement, AnnouncementReadReceipt, AcademicQueryThread, AcademicQueryMessage
from .services import (
    get_visible_announcements, create_announcement, create_academic_query, reply_to_academic_query
)


@college_login_required
def announcements_list(request):
    account_id = request.session.get(COLLEGE_SESSION_KEY)
    account = get_object_or_404(CollegeAccount, id=account_id, is_active=True)
    scope = request.GET.get('scope')
    q = request.GET.get('q', '').strip()

    announcements = get_visible_announcements(account)
    if scope:
        announcements = announcements.filter(scope=scope)
    if q:
        announcements = announcements.filter(title__icontains=q)

    # Mark read receipts
    for ann in announcements[:15]:
        AnnouncementReadReceipt.objects.get_or_create(announcement=ann, account=account)

    can_post = account.role in [CollegeAccount.Role.ADMIN, CollegeAccount.Role.HOD, CollegeAccount.Role.FACULTY]

    return render(request, 'shivaji_polytechnic_college/communication/announcements.html', {
        'account': account,
        'announcements': announcements[:30],
        'can_post': can_post,
        'selected_scope': scope,
        'search_query': q,
    })


@college_login_required
def create_announcement_view(request):
    account_id = request.session.get(COLLEGE_SESSION_KEY)
    account = get_object_or_404(CollegeAccount, id=account_id, is_active=True)
    if account.role not in [CollegeAccount.Role.ADMIN, CollegeAccount.Role.HOD, CollegeAccount.Role.FACULTY]:
        raise PermissionDenied

    if request.method == 'POST':
        title = request.POST.get('title', '').strip()
        content = request.POST.get('content', '').strip()
        scope = request.POST.get('scope', Announcement.Scope.COLLEGE)
        is_pinned = 'is_pinned' in request.POST

        dept = account.department if scope == Announcement.Scope.DEPARTMENT else None
        offering = None
        if scope == Announcement.Scope.COURSE:
            offering_id = request.POST.get('offering')
            if offering_id:
                offering = CourseOffering.objects.filter(id=offering_id, college=account.college).first()

        if title and content:
            create_announcement(
                author=account,
                title=title,
                content=content,
                scope=scope,
                department=dept,
                offering=offering,
                is_pinned=is_pinned,
            )
            messages.success(request, "Announcement published.")
            return redirect('college_001:announcements')
        else:
            messages.error(request, "Please enter both a title and message content.")

    offerings = CourseOffering.objects.filter(
        college=account.college, is_active=True
    )
    if account.role == CollegeAccount.Role.FACULTY:
        offerings = offerings.filter(faculty_owner_id=account.id)

    return render(request, 'shivaji_polytechnic_college/communication/create_announcement.html', {
        'account': account,
        'offerings': offerings,
        'scopes': Announcement.Scope.choices,
    })


@college_login_required
def academic_queries_list(request):
    account_id = request.session.get(COLLEGE_SESSION_KEY)
    account = get_object_or_404(CollegeAccount, id=account_id, is_active=True)

    if account.role == CollegeAccount.Role.STUDENT:
        student = get_object_or_404(StudentProfile, account=account)
        threads = AcademicQueryThread.objects.filter(student=student).select_related('offering', 'faculty')
        is_student = True
    else:
        threads = AcademicQueryThread.objects.filter(faculty=account).select_related('offering', 'student__account')
        is_student = False

    return render(request, 'shivaji_polytechnic_college/communication/queries_list.html', {
        'account': account,
        'threads': threads,
        'is_student': is_student,
    })


@role_required(CollegeAccount.Role.STUDENT)
def create_academic_query_view(request):
    account_id = request.session.get(COLLEGE_SESSION_KEY)
    account = get_object_or_404(CollegeAccount, id=account_id, is_active=True)
    student = get_object_or_404(StudentProfile, account=account)

    enrolled_offerings = CourseOffering.objects.filter(
        courseenrollment__student_profile=student,
        courseenrollment__is_active=True,
        is_active=True,
    )

    if request.method == 'POST':
        offering_id = request.POST.get('offering')
        subject = request.POST.get('subject', '').strip()
        body = request.POST.get('message', '').strip()

        offering = get_object_or_404(CourseOffering, id=offering_id, is_active=True)
        faculty = CollegeAccount.objects.filter(id=offering.faculty_owner_id).first()
        if not faculty:
            messages.error(request, "This course has no assigned faculty owner.")
            return redirect('college_001:academic_queries')

        if subject and body:
            thread = create_academic_query(student, offering, faculty, subject, body)
            messages.success(request, "Academic query submitted to faculty.")
            return redirect('college_001:academic_query_detail', pk=thread.pk)
        else:
            messages.error(request, "Please enter subject and message.")

    return render(request, 'shivaji_polytechnic_college/communication/create_query.html', {
        'offerings': enrolled_offerings,
    })


@college_login_required
def academic_query_detail(request, pk):
    account_id = request.session.get(COLLEGE_SESSION_KEY)
    account = get_object_or_404(CollegeAccount, id=account_id, is_active=True)
    thread = get_object_or_404(AcademicQueryThread, pk=pk)

    # Permission check: must be student owner or faculty recipient or admin
    is_owner = (thread.student.account_id == account.id)
    is_faculty = (thread.faculty_id == account.id)
    is_admin = (account.role == CollegeAccount.Role.ADMIN)

    if not (is_owner or is_faculty or is_admin):
        raise PermissionDenied

    if request.method == 'POST':
        if 'reply' in request.POST:
            body = request.POST.get('body', '').strip()
            if body:
                reply_to_academic_query(thread, account, body)
                messages.success(request, "Reply sent.")
                return redirect('college_001:academic_query_detail', pk=thread.pk)
        elif 'toggle_status' in request.POST:
            thread.status = (
                AcademicQueryThread.Status.RESOLVED
                if thread.status == AcademicQueryThread.Status.OPEN
                else AcademicQueryThread.Status.OPEN
            )
            thread.save(update_fields=['status'])
            messages.success(request, f"Thread status updated to {thread.status}.")
            return redirect('college_001:academic_query_detail', pk=thread.pk)

    messages_list = thread.messages.select_related('sender').all()
    return render(request, 'shivaji_polytechnic_college/communication/query_detail.html', {
        'account': account,
        'thread': thread,
        'messages_list': messages_list,
        'can_reply': (thread.status != AcademicQueryThread.Status.CLOSED),
    })
