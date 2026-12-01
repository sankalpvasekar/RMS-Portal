import os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.development')
import django
django.setup()

import uuid
from pathlib import Path
from urllib.parse import urlparse
from django.test import TestCase, Client
from django.test.runner import DiscoverRunner
from django.test.utils import setup_test_environment, teardown_test_environment
from django.urls import reverse
from playwright.sync_api import sync_playwright

from colleges.shivaji_polytechnic_college.tests.test_enterprise_completion import EnterpriseCompletionTests


class E2EFixture(EnterpriseCompletionTests):
    def runTest(self):
        pass


def run_e2e_audit():
    setup_test_environment()
    runner = DiscoverRunner(verbosity=0, interactive=False)
    databases = runner.setup_databases()
    fixture = E2EFixture()
    root = Path(__file__).resolve().parent
    output_dir = root / 'verification' / 'screenshots'
    output_dir.mkdir(parents=True, exist_ok=True)

    try:
        fixture._pre_setup()
        fixture.setUp()

        # Seed data for rich visual audit
        from colleges.shivaji_polytechnic_college.workspace.models import StudyGoal, StudentTask, StudentCourseNote
        from colleges.shivaji_polytechnic_college.certificates.models import IssuedCertificate
        from colleges.shivaji_polytechnic_college.notifications.models import UnifiedNotification
        from colleges.shivaji_polytechnic_college.communication.models import Announcement, AcademicQueryThread, AcademicQueryMessage
        from django.utils import timezone

        # Student data
        StudyGoal.objects.create(student=fixture.profile, title='Master Equilibrium Equations', target_date=timezone.localdate())
        StudentTask.objects.create(student=fixture.profile, offering=fixture.offering, title='Submit Lab Report 1', priority=StudentTask.Priority.URGENT)
        StudentCourseNote.objects.create(student=fixture.profile, offering=fixture.offering, title='Moment of Inertia', content='Formulas for standard centroids', is_pinned=True)

        cert = IssuedCertificate.objects.create(
            certificate_number='SPC-CERT-202611-DEMO01',
            verification_code=str(uuid.uuid4()),
            offering=fixture.offering,
            student=fixture.profile,
            final_progress_percent=100.0,
            final_attendance_percent=95.0,
        )

        UnifiedNotification.objects.create(
            college=fixture.college,
            recipient=fixture.student_acc,
            title='Upcoming Assignment Deadline',
            message='Unit 1 assignment closes in 24 hours.',
            category=UnifiedNotification.Category.ASSIGNMENT
        )

        Announcement.objects.create(
            college=fixture.college,
            author=fixture.admin_acc,
            title='College Mid-Term Schedule Published',
            content='Examinations will commence on the 15th of next month.',
            scope=Announcement.Scope.COLLEGE,
            is_pinned=True
        )

        thread = AcademicQueryThread.objects.create(
            offering=fixture.offering,
            student=fixture.profile,
            faculty=fixture.faculty_acc,
            subject='Doubt in Force Vector Equilibrium'
        )
        AcademicQueryMessage.objects.create(thread=thread, sender=fixture.student_acc, body='Sir, does normal force contribute to moment?')
        AcademicQueryMessage.objects.create(thread=thread, sender=fixture.faculty_acc, body='Only if its line of action does not pass through the pivot.', is_faculty_reply=True)

        # Build pages map by logging in as each role and retrieving pages
        pages = {}

        # 1. Public Homepage
        pub_client = Client()
        pages['home-public'] = pub_client.get(reverse('home')).content
        pages['verify-certificate'] = pub_client.get(reverse('college_001:public_verify_certificate', kwargs={'identifier': cert.verification_code})).content

        # 2. Central Super Admin
        from django.contrib.auth.models import User
        super_user = User.objects.create_superuser('superadmin2', 'admin@central.edu', 'Pass123!')
        super_client = Client()
        super_client.force_login(super_user)
        pages['super-admin-dashboard'] = super_client.get(reverse('super_admin_dashboard')).content
        pages['super-admin-provision'] = super_client.get(reverse('super_admin_provision')).content

        # 3. College Admin
        admin_client = Client()
        session = admin_client.session
        session['college_001_account_id'] = fixture.admin_acc.id
        session['college_001_role'] = 'admin'
        session.save()
        pages['admin-dashboard'] = admin_client.get(reverse('college_001:dashboard')).content
        pages['admin-accounts'] = admin_client.get(reverse('college_001:account_management')).content
        pages['admin-academics'] = admin_client.get(reverse('college_001:admin_academics')).content
        pages['admin-settings'] = admin_client.get(reverse('college_001:college_settings')).content
        pages['admin-audit-logs'] = admin_client.get(reverse('college_001:admin_audit_logs')).content
        pages['admin-resource-usage'] = admin_client.get(reverse('college_001:admin_resource_usage')).content
        pages['admin-analytics'] = admin_client.get(reverse('college_001:admin_analytics')).content

        # 4. HOD
        hod_client = Client()
        session = hod_client.session
        session['college_001_account_id'] = fixture.hod_acc.id
        session['college_001_role'] = 'hod'
        session.save()
        pages['hod-dashboard'] = hod_client.get(reverse('college_001:dashboard')).content
        pages['hod-academics'] = hod_client.get(reverse('college_001:hod_academics')).content
        pages['hod-analytics'] = hod_client.get(reverse('college_001:hod_analytics')).content

        # 5. Faculty
        fac_client = Client()
        session = fac_client.session
        session['college_001_account_id'] = fixture.faculty_acc.id
        session['college_001_role'] = 'faculty'
        session.save()
        pages['faculty-dashboard'] = fac_client.get(reverse('college_001:dashboard')).content
        pages['faculty-courses'] = fac_client.get(reverse('college_001:faculty_courses')).content
        pages['faculty-quizzes'] = fac_client.get(reverse('college_001:faculty_quizzes')).content
        pages['faculty-analytics'] = fac_client.get(reverse('college_001:faculty_analytics')).content
        pages['faculty-queries'] = fac_client.get(reverse('college_001:academic_queries')).content

        # 6. Student
        stu_client = Client()
        session = stu_client.session
        session['college_001_account_id'] = fixture.student_acc.id
        session['college_001_role'] = 'student'
        session.save()
        pages['student-dashboard'] = stu_client.get(reverse('college_001:dashboard')).content
        pages['student-workspace'] = stu_client.get(reverse('college_001:student_workspace')).content
        pages['student-planner'] = stu_client.get(reverse('college_001:study_planner')).content
        pages['student-tasks'] = stu_client.get(reverse('college_001:student_tasks')).content
        pages['student-notes'] = stu_client.get(reverse('college_001:student_notes')).content
        pages['student-calendar'] = stu_client.get(reverse('college_001:student_calendar')).content
        pages['student-analytics'] = stu_client.get(reverse('college_001:student_analytics')).content
        pages['student-certificates'] = stu_client.get(reverse('college_001:student_certificates')).content
        pages['student-notifications'] = stu_client.get(reverse('college_001:notification_center')).content
        pages['student-announcements'] = stu_client.get(reverse('college_001:announcements')).content

        print(f"Captured {len(pages)} distinct pages across all 5 roles.")

        # Real Playwright Browser Rendering & Screenshot Execution
        static_dir = root / 'colleges' / 'shivaji_polytechnic_college' / 'static' / 'college_001'
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page()
            js_errors = []
            page.on('pageerror', lambda err: js_errors.append(str(err)))

            def route_request(route):
                req_path = urlparse(route.request.url).path
                if req_path.startswith('/static/shivaji_polytechnic_college/'):
                    rel_path = req_path[len('/static/shivaji_polytechnic_college/'):]
                    target_file = (static_dir / rel_path).resolve()
                    if target_file.is_file():
                        mime = 'text/css' if target_file.suffix == '.css' else (
                            'text/javascript' if target_file.suffix == '.js' else 'application/octet-stream'
                        )
                        route.fulfill(status=200, content_type=mime, body=target_file.read_bytes())
                        return
                key = req_path.strip('/')
                if key in pages:
                    route.fulfill(status=200, content_type='text/html', body=pages[key])
                else:
                    route.fulfill(status=404, body='Not found')

            page.route('**/*', route_request)

            audit_log = []
            for label, width, height in [('desktop', 1440, 900), ('mobile', 390, 844)]:
                page.set_viewport_size({'width': width, 'height': height})
                for name in pages:
                    page.goto(f'http://lms.local/{name}', wait_until='load')
                    overflow = page.evaluate('document.documentElement.scrollWidth > window.innerWidth')
                    screenshot_file = output_dir / f"{name}-{label}.png"
                    page.screenshot(path=str(screenshot_file), full_page=True)
                    audit_log.append({
                        'page': name,
                        'viewport': label,
                        'overflow': overflow,
                        'screenshot': str(screenshot_file)
                    })
                    print(f"[{label.upper()}] {name}: overflow={overflow}, saved screenshot.")

            assert not js_errors, f"JavaScript errors encountered: {js_errors}"
            browser.close()

        print(f"SUCCESS: Real browser end-to-end audit passed across all {len(pages)} pages on Desktop and Mobile.")
        return audit_log

    finally:
        fixture._post_teardown()
        runner.teardown_databases(databases)
        teardown_test_environment()


if __name__ == '__main__':
    run_e2e_audit()
