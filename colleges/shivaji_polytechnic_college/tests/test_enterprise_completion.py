import io
from datetime import timedelta, date
from decimal import Decimal
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone
from django.contrib.auth.models import User
from home.models import PlatformAnnouncement, SupportTicket
from ..models import (
    College, CollegeAccount, Department, CourseOffering, CourseEnrollment,
    StudentProfile, Division, ProgramClass, AcademicYear, Unit, Topic,
    TopicProgress, LearningResource,
)
from ..quizzes.models import Quiz, QuizAttempt, QuizResult
from ..assignments.models import Assignment, AssignmentSubmission, AssignmentResult
from ..attendance.models import AttendanceSession, AttendanceRecord
from ..workspace.models import StudyGoal, StudentTask, StudentCourseNote, StudentActivityLog
from ..workspace.services import (
    calculate_learning_streak, log_student_activity, get_student_upcoming_deadlines
)
from ..certificates.models import (
    CertificateTemplate, CourseCertificateRule, IssuedCertificate,
    CertificateAudit, AchievementBadge, StudentBadge
)
from ..certificates.services import (
    evaluate_certificate_eligibility, issue_certificate, generate_certificate_pdf,
    verify_certificate, check_and_award_badges
)
from ..notifications.models import UnifiedNotification, NotificationPreference
from ..notifications.services import (
    send_notification, mark_notification_read, mark_all_notifications_read,
    get_unread_notifications_count
)
from ..communication.models import (
    Announcement, AnnouncementReadReceipt, AcademicQueryThread, AcademicQueryMessage
)
from ..communication.services import (
    get_visible_announcements, create_announcement, create_academic_query,
    reply_to_academic_query
)
from ..analytics.services import (
    get_student_analytics, get_faculty_analytics, get_hod_analytics,
    get_admin_analytics, export_analytics_excel, export_analytics_pdf
)


class EnterpriseCompletionTests(TestCase):
    databases = {'default', 'college_001'}

    def setUp(self):
        self.client = Client()
        self.college, _ = College.objects.get_or_create(
            college_id='001', defaults={'name': 'Shivaji Polytechnic College'}
        )
        self.year = AcademicYear.objects.create(
            college=self.college, name='2026-27', starts_on=date(2026, 6, 1),
            ends_on=date(2027, 5, 31), is_current=True
        )
        self.department = Department.objects.create(college=self.college, code='MECH', name='Mechanical Engineering')
        self.pclass = ProgramClass.objects.create(
            college=self.college,
            program=self.college.program_set.create(department=self.department, code='DME', name='Diploma Mechanical'),
            name='First Year', sequence=1
        )
        self.division = Division.objects.create(
            college=self.college, program_class=self.pclass, academic_year=self.year, name='A'
        )

        # Accounts
        self.admin_acc = CollegeAccount.objects.create(
            college=self.college, role=CollegeAccount.Role.ADMIN, full_name='College Admin',
            username='admin001', email='admin@spc.edu'
        )
        self.admin_acc.set_password('AdminPass123!')
        self.admin_acc.save()

        self.hod_acc = CollegeAccount.objects.create(
            college=self.college, department=self.department, role=CollegeAccount.Role.HOD,
            full_name='Prof. HOD', username='hod001', email='hod@spc.edu'
        )
        self.hod_acc.set_password('HodPass123!')
        self.hod_acc.save()
        self.department.hod = self.hod_acc
        self.department.save()

        self.faculty_acc = CollegeAccount.objects.create(
            college=self.college, department=self.department, role=CollegeAccount.Role.FACULTY,
            full_name='Prof. Faculty', username='faculty001', email='faculty@spc.edu'
        )
        self.faculty_acc.set_password('FacultyPass123!')
        self.faculty_acc.save()

        self.student_acc = CollegeAccount.objects.create(
            college=self.college, department=self.department, role=CollegeAccount.Role.STUDENT,
            full_name='Student User', username='student001', email='student@spc.edu',
            enrollment_number='ENR1001'
        )
        self.student_acc.set_password('StudentPass123!')
        self.student_acc.save()

        self.profile = StudentProfile.objects.create(
            account=self.student_acc, department=self.department, program_class=self.pclass,
            academic_year=self.year, division=self.division
        )

        # Course Offering
        self.offering = CourseOffering.objects.create(
            college=self.college, department=self.department, academic_year=self.year,
            code='ME101', title='Engineering Mechanics', faculty_owner_id=self.faculty_acc.id,
            status=CourseOffering.Status.PUBLISHED, is_active=True
        )
        self.enrollment = CourseEnrollment.objects.create(
            offering=self.offering, student_id=self.student_acc.id, student_profile=self.profile
        )

        # Units & Topics
        self.unit = Unit.objects.create(offering=self.offering, title='Unit 1', sequence=1, status='published')
        self.topic1 = Topic.objects.create(unit=self.unit, title='Force Systems', sequence=1, status='published')
        self.topic2 = Topic.objects.create(unit=self.unit, title='Equilibrium', sequence=2, status='published')

    def login_as(self, account):
        session = self.client.session
        session['college_001_account_id'] = account.id
        session['college_001_role'] = account.role
        session.save()

    # --- MILESTONE 1: ANALYTICS ---
    def test_student_analytics_calculation_and_export(self):
        TopicProgress.objects.create(topic=self.topic1, student=self.profile)
        analytics = get_student_analytics(self.profile)
        self.assertEqual(analytics['overall_completion_pct'], 50.0)
        self.assertEqual(analytics['global_attendance_pct'], 100.0)

        # Test Exports
        xlsx_bytes = export_analytics_excel(analytics, role='student')
        self.assertGreater(len(xlsx_bytes), 100)
        pdf_bytes = export_analytics_pdf(analytics, role='student')
        self.assertGreater(len(pdf_bytes), 100)

    def test_faculty_hod_and_admin_analytics(self):
        f_analytics = get_faculty_analytics(self.faculty_acc)
        self.assertEqual(len(f_analytics['courses_data']), 1)

        h_analytics = get_hod_analytics(self.hod_acc)
        self.assertEqual(h_analytics['course_count'], 1)

        a_analytics = get_admin_analytics(self.college)
        self.assertEqual(a_analytics['total_courses'], 1)
        self.assertGreaterEqual(a_analytics['total_departments'], 1)

    # --- MILESTONE 2: STUDENT WORKSPACE ---
    def test_student_workspace_goals_tasks_and_streaks(self):
        # Goals
        goal = StudyGoal.objects.create(
            student=self.profile, title='Complete Unit 1', target_date=timezone.localdate()
        )
        self.assertFalse(goal.is_completed)
        goal.mark_complete()
        self.assertTrue(goal.is_completed)

        # Tasks
        task = StudentTask.objects.create(
            student=self.profile, title='Read Chapter 1', priority=StudentTask.Priority.HIGH
        )
        task.toggle()
        self.assertTrue(task.is_completed)

        # Notes
        note = StudentCourseNote.objects.create(
            student=self.profile, offering=self.offering, title='Statics Summary',
            content='Equilibrium equations: Sigma F = 0'
        )
        self.assertEqual(note.student, self.profile)

        # Activity log & streak
        TopicProgress.objects.create(topic=self.topic1, student=self.profile)
        streak = calculate_learning_streak(self.profile)
        self.assertGreaterEqual(streak['current_streak'], 1)
        self.assertTrue(streak['active_today'])

    # --- MILESTONE 3: CERTIFICATES & BADGES ---
    def test_certificate_eligibility_issuance_and_verification(self):
        # Initially not eligible (0 topics completed, required 100%)
        elig = evaluate_certificate_eligibility(self.offering, self.profile)
        self.assertFalse(elig['is_eligible'])

        # Complete all topics
        TopicProgress.objects.create(topic=self.topic1, student=self.profile)
        TopicProgress.objects.create(topic=self.topic2, student=self.profile)

        elig_after = evaluate_certificate_eligibility(self.offering, self.profile)
        self.assertTrue(elig_after['is_eligible'])

        # Issue certificate
        cert = issue_certificate(self.offering, self.profile, actor=self.faculty_acc)
        self.assertIsNotNone(cert.certificate_number)
        self.assertTrue(cert.certificate_number.startswith("SPC-CERT-"))

        # Generate PDF with QR Code
        pdf_bytes = generate_certificate_pdf(cert)
        self.assertGreater(len(pdf_bytes), 500)

        # Public verification
        ver = verify_certificate(cert.verification_code)
        self.assertTrue(ver['found'])
        self.assertTrue(ver['is_valid'])
        self.assertEqual(ver['course_title'], 'Engineering Mechanics')
        self.assertTrue(ver['student_masked_name'].startswith('S***'))

        # Duplicate issuance prevention
        cert2 = issue_certificate(self.offering, self.profile)
        self.assertEqual(cert.id, cert2.id)

    # --- MILESTONE 4: UNIFIED NOTIFICATIONS ---
    def test_unified_notification_system(self):
        pref = NotificationPreference.objects.create(account=self.student_acc)
        notif = send_notification(
            college=self.college,
            recipient=self.student_acc,
            category=UnifiedNotification.Category.COURSE,
            title="Assignment Uploaded",
            message="Check Unit 1 assignment",
        )
        self.assertIsNotNone(notif)
        self.assertEqual(get_unread_notifications_count(self.student_acc), 1)

        # Deduplication within 1 hour
        dup = send_notification(
            college=self.college,
            recipient=self.student_acc,
            category=UnifiedNotification.Category.COURSE,
            title="Assignment Uploaded",
            message="Check Unit 1 assignment",
        )
        self.assertEqual(notif.id, dup.id)

        # Mark read
        mark_notification_read(notif.id, self.student_acc)
        self.assertEqual(get_unread_notifications_count(self.student_acc), 0)

    # --- MILESTONE 5: ADVANCED COMMUNICATION ---
    def test_communication_announcements_and_queries(self):
        # Announcement
        ann = create_announcement(
            author=self.admin_acc,
            title="College Annual Sports",
            content="Starts next Monday.",
            scope=Announcement.Scope.COLLEGE,
        )
        student_announcements = get_visible_announcements(self.student_acc)
        self.assertIn(ann, student_announcements)

        # Academic Query
        thread = create_academic_query(
            student=self.profile,
            offering=self.offering,
            faculty=self.faculty_acc,
            subject="Question on Equilibrium",
            initial_message="How to calculate moment about origin?",
        )
        self.assertEqual(thread.status, AcademicQueryThread.Status.OPEN)

        # Faculty reply
        reply = reply_to_academic_query(thread, self.faculty_acc, "Use M = r x F vector cross product.")
        self.assertTrue(reply.is_faculty_reply)
        self.assertEqual(thread.messages.count(), 2)

    # --- MILESTONE 6: ENTERPRISE COLLEGE ADMIN ---
    def test_college_admin_settings_and_password_reset(self):
        self.login_as(self.admin_acc)
        # Update settings
        resp = self.client.post(reverse('college_001:college_settings'), {'name': 'Shivaji Institute of Tech'})
        self.assertEqual(resp.status_code, 302)
        self.college.refresh_from_db()
        self.assertEqual(self.college.name, 'Shivaji Institute of Tech')

        # Reset password
        resp2 = self.client.post(
            reverse('college_001:admin_reset_password', kwargs={'account_id': self.student_acc.id}),
            {'new_password': 'TempNewPassword123'}
        )
        self.assertEqual(resp2.status_code, 302)
        self.student_acc.refresh_from_db()
        self.assertTrue(self.student_acc.check_password('TempNewPassword123'))
        self.assertTrue(self.student_acc.must_change_password)

    # --- MILESTONE 7: CENTRAL SUPER ADMIN ---
    def test_central_super_admin_features(self):
        superuser = User.objects.create_superuser('superadmin', 'admin@rise.edu', 'SuperPass123!')
        self.client.force_login(superuser)

        # Public homepage
        res = self.client.get(reverse('home'))
        self.assertEqual(res.status_code, 302)  # superuser redirects to super_admin_dashboard

        res_dash = self.client.get(reverse('super_admin_dashboard'))
        self.assertEqual(res_dash.status_code, 200)

    # --- MILESTONE 10 & 11: PWA & SECURITY ---
    def test_pwa_offline_shell_and_security_headers(self):
        # Offline shell
        res = self.client.get(reverse('college_001:offline'))
        self.assertEqual(res.status_code, 200)

        # Security headers
        self.assertEqual(res.headers.get('X-Frame-Options'), 'DENY')
        self.assertEqual(res.headers.get('X-Content-Type-Options'), 'nosniff')
