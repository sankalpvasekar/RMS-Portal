from django.db.models import Q
from django.utils import timezone
from ..models import CollegeAccount, CourseOffering, CourseEnrollment, StudentProfile
from ..notifications.services import send_notification
from .models import Announcement, AnnouncementReadReceipt, AcademicQueryThread, AcademicQueryMessage


def get_visible_announcements(account):
    """Returns announcements visible to the given account strictly within permissions."""
    college = account.college
    now = timezone.now()
    base_qs = Announcement.objects.filter(college=college).filter(
        Q(scheduled_at__isnull=True) | Q(scheduled_at__lte=now)
    )

    if account.role == CollegeAccount.Role.ADMIN:
        return base_qs

    if account.role == CollegeAccount.Role.HOD:
        return base_qs.filter(
            Q(scope=Announcement.Scope.COLLEGE) |
            Q(scope=Announcement.Scope.DEPARTMENT, department=account.department)
        )

    if account.role == CollegeAccount.Role.FACULTY:
        taught_offerings = CourseOffering.objects.filter(
            Q(faculty_owner_id=account.id) | Q(faculty_assignments__faculty=account),
            college=college, is_active=True
        )
        return base_qs.filter(
            Q(scope=Announcement.Scope.COLLEGE) |
            Q(scope=Announcement.Scope.DEPARTMENT, department=account.department) |
            Q(scope=Announcement.Scope.COURSE, offering__in=taught_offerings)
        )

    if account.role == CollegeAccount.Role.STUDENT:
        student_profile = getattr(account, 'student_profile', None)
        if not student_profile:
            return base_qs.filter(scope=Announcement.Scope.COLLEGE)
        enrolled_offerings = CourseOffering.objects.filter(
            courseenrollment__student_profile=student_profile,
            courseenrollment__is_active=True,
            is_active=True,
        )
        return base_qs.filter(
            Q(scope=Announcement.Scope.COLLEGE) |
            Q(scope=Announcement.Scope.DEPARTMENT, department=student_profile.department) |
            Q(scope=Announcement.Scope.COURSE, offering__in=enrolled_offerings)
        )

    return base_qs.none()


def create_announcement(author, title, content, scope, department=None, offering=None, is_pinned=False):
    announcement = Announcement.objects.create(
        college=author.college,
        author=author,
        title=title,
        content=content,
        scope=scope,
        department=department,
        offering=offering,
        is_pinned=is_pinned,
    )
    return announcement


def create_academic_query(student, offering, faculty, subject, initial_message, topic=None):
    thread = AcademicQueryThread.objects.create(
        offering=offering,
        student=student,
        faculty=faculty,
        subject=subject,
        topic=topic,
    )
    AcademicQueryMessage.objects.create(
        thread=thread,
        sender=student.account,
        body=initial_message,
        is_faculty_reply=False,
    )
    # Notify faculty
    send_notification(
        college=faculty.college,
        recipient=faculty,
        category='course',
        title=f"Academic Query from {student.account.full_name}",
        message=f"Course: {offering.title} - {subject}",
        link_url='/shivaji-polytechnic-college/communication/queries/',
    )
    return thread


def reply_to_academic_query(thread, sender, body):
    is_faculty = (sender.role == CollegeAccount.Role.FACULTY or sender.id == thread.faculty.id)
    msg = AcademicQueryMessage.objects.create(
        thread=thread,
        sender=sender,
        body=body,
        is_faculty_reply=is_faculty,
    )
    thread.updated_at = timezone.now()
    thread.save(update_fields=['updated_at'])

    # Notify recipient
    recipient = thread.student.account if is_faculty else thread.faculty
    send_notification(
        college=sender.college,
        recipient=recipient,
        category='course',
        title=f"New reply on academic query: {thread.subject}",
        message=body[:100],
        link_url=f"/shivaji-polytechnic-college/communication/queries/{thread.pk}/",
    )
    return msg
