import io
from datetime import timedelta
from decimal import Decimal
from django.utils import timezone
from django.db.models import Avg, Count, Q, Sum
from ..models import (
    College, CollegeAccount, CourseOffering, CourseEnrollment, StudentProfile,
    Department, Topic, TopicProgress, Unit, LearningResource, LearningProgress,
    FacultyCourseAssignment, Division, AcademicYear,
)
from ..quizzes.models import Quiz, QuizAttempt, QuizResult, QuizQuestion
from ..assignments.models import Assignment, AssignmentSubmission, AssignmentResult
from ..attendance.models import AttendanceSession, AttendanceRecord, AttendancePolicy
from ..workspace.services import calculate_learning_streak


def get_student_analytics(student_profile):
    """
    Computes overall learning progress, completion percentages, quiz & assignment
    performance trends, and attendance percentage for a student.
    Only published marks are included.
    """
    enrollments = CourseEnrollment.objects.filter(
        student_profile=student_profile, is_active=True, offering__is_active=True
    ).select_related('offering')

    course_analytics = []
    total_topics_all = 0
    completed_topics_all = 0

    for enr in enrollments:
        offering = enr.offering
        total_topics = Topic.objects.filter(unit__offering=offering, is_active=True).count()
        completed_topics = TopicProgress.objects.filter(
            student=student_profile, topic__unit__offering=offering
        ).count()

        completion_pct = round((completed_topics / total_topics * 100), 1) if total_topics > 0 else 0.0
        total_topics_all += total_topics
        completed_topics_all += completed_topics

        # Published Quiz results
        quiz_results = QuizResult.objects.filter(
            student=student_profile, quiz__course_offering=offering
        ).select_related('quiz')
        quiz_pcts = [round(float(qr.earned_points / qr.possible_points * 100), 1) for qr in quiz_results if qr.possible_points > 0]
        avg_quiz_score = round(sum(quiz_pcts) / len(quiz_pcts), 1) if quiz_pcts else None

        # Published Assignment results
        assignment_results = AssignmentResult.objects.filter(
            student=student_profile, assignment__offering=offering
        ).select_related('assignment')
        asg_pcts = [round(float(ar.percentage), 1) for ar in assignment_results if ar.percentage is not None]
        avg_asg_score = round(sum(asg_pcts) / len(asg_pcts), 1) if asg_pcts else None

        # Attendance for this offering
        sessions = AttendanceSession.objects.filter(offering=offering, status='completed')
        records = AttendanceRecord.objects.filter(session__in=sessions, student=student_profile)
        total_present = records.filter(status__in=['present', 'late']).count()
        total_counted = records.exclude(status='excused').count()
        attendance_pct = round((total_present / total_counted * 100), 1) if total_counted > 0 else 100.0

        course_analytics.append({
            'offering': offering,
            'total_topics': total_topics,
            'completed_topics': completed_topics,
            'completion_pct': completion_pct,
            'avg_quiz_score': avg_quiz_score,
            'avg_asg_score': avg_asg_score,
            'attendance_pct': attendance_pct,
        })

    overall_completion_pct = (
        round((completed_topics_all / total_topics_all * 100), 1) if total_topics_all > 0 else 0.0
    )

    # Global attendance
    all_records = AttendanceRecord.objects.filter(
        student=student_profile, session__status='completed'
    )
    pres = all_records.filter(status__in=['present', 'late']).count()
    cnt = all_records.exclude(status='excused').count()
    global_attendance_pct = round((pres / cnt * 100), 1) if cnt > 0 else 100.0

    streak = calculate_learning_streak(student_profile)

    # Published quiz trend
    quiz_trend = []
    for qr in QuizResult.objects.filter(student=student_profile).select_related('quiz').order_by('published_at')[:10]:
        if qr.possible_points > 0:
            quiz_trend.append({
                'label': qr.quiz.title,
                'score': round(float(qr.earned_points / qr.possible_points * 100), 1),
                'date': qr.published_at.strftime('%b %d'),
            })

    # Published assignment trend
    asg_trend = []
    for ar in AssignmentResult.objects.filter(student=student_profile).select_related('assignment', 'publication').order_by('publication__created_at')[:10]:
        pct = round(float(ar.marks / ar.maximum_marks * 100), 1) if ar.maximum_marks > 0 else 0.0
        pub_date = ar.publication.created_at.strftime('%b %d') if ar.publication else ''
        asg_trend.append({
            'label': ar.assignment.title,
            'score': pct,
            'date': pub_date,
        })

    return {
        'student': student_profile,
        'course_analytics': course_analytics,
        'overall_completion_pct': overall_completion_pct,
        'global_attendance_pct': global_attendance_pct,
        'streak': streak,
        'quiz_trend': quiz_trend,
        'asg_trend': asg_trend,
    }


def get_faculty_analytics(faculty_account):
    """
    Computes course engagement, student progress tracking, assessment completion,
    attendance trends, and at-risk student indicators for a faculty member's assigned courses.
    """
    college = faculty_account.college
    offerings = CourseOffering.objects.filter(
        Q(faculty_owner_id=faculty_account.id) |
        Q(faculty_assignments__faculty=faculty_account),
        college=college,
        is_active=True,
    ).distinct()

    courses_data = []
    at_risk_students = []

    for offering in offerings:
        enrollments = CourseEnrollment.objects.filter(
            offering=offering, is_active=True
        ).select_related('student_profile__account')

        enrolled_count = enrollments.count()
        total_topics = Topic.objects.filter(unit__offering=offering, is_active=True).count()

        # Quizzes & Assignments stats
        quizzes = Quiz.objects.filter(course_offering=offering)
        published_quizzes_count = quizzes.filter(status='published').count()
        assignments = Assignment.objects.filter(offering=offering)
        published_asg_count = assignments.filter(status='published').count()

        # Attendance stats
        sessions = AttendanceSession.objects.filter(offering=offering, status='completed')
        total_sessions = sessions.count()

        # At-risk calculation (attendance < 75% or low progress)
        for enr in enrollments:
            student = enr.student_profile
            if not student:
                continue
            records = AttendanceRecord.objects.filter(session__in=sessions, student=student)
            pr = records.filter(status__in=['present', 'late']).count()
            tot = records.exclude(status='excused').count()
            att_pct = round((pr / tot * 100), 1) if tot > 0 else 100.0

            comp_topics = TopicProgress.objects.filter(student=student, topic__unit__offering=offering).count()
            prog_pct = round((comp_topics / total_topics * 100), 1) if total_topics > 0 else 0.0

            if att_pct < 75.0 or (total_topics > 3 and prog_pct < 40.0):
                at_risk_students.append({
                    'student': student,
                    'offering': offering,
                    'attendance_pct': att_pct,
                    'progress_pct': prog_pct,
                    'reason': 'Low Attendance' if att_pct < 75.0 else 'Low Course Progress',
                })

        courses_data.append({
            'offering': offering,
            'enrolled_count': enrolled_count,
            'topics_count': total_topics,
            'quizzes_count': published_quizzes_count,
            'assignments_count': published_asg_count,
            'sessions_count': total_sessions,
        })

    return {
        'faculty': faculty_account,
        'courses_data': courses_data,
        'at_risk_students': at_risk_students[:15],
    }


def get_hod_analytics(hod_account):
    """
    Computes department-wide overview: faculty workload, student performance,
    attendance shortage, and assessment status.
    """
    college = hod_account.college
    department = hod_account.department

    faculty_list = CollegeAccount.objects.filter(
        college=college, department=department, role=CollegeAccount.Role.FACULTY, is_active=True
    )
    students = StudentProfile.objects.filter(department=department, account__is_active=True)

    offerings = CourseOffering.objects.filter(
        college=college, department=department, is_active=True
    )

    # Faculty workload
    faculty_workload = []
    for f in faculty_list:
        assigned = CourseOffering.objects.filter(
            Q(faculty_owner_id=f.id) | Q(faculty_assignments__faculty=f),
            college=college, is_active=True
        ).distinct().count()
        faculty_workload.append({'faculty': f, 'courses_count': assigned})

    # Attendance shortage count (< 75%)
    shortage_count = 0
    sessions = AttendanceSession.objects.filter(offering__in=offerings, status='completed')
    for s in students[:100]:  # bounded for fast dashboard display
        records = AttendanceRecord.objects.filter(session__in=sessions, student=s)
        pr = records.filter(status__in=['present', 'late']).count()
        tot = records.exclude(status='excused').count()
        if tot > 0 and (pr / tot * 100) < 75.0:
            shortage_count += 1

    return {
        'hod': hod_account,
        'department': department,
        'faculty_count': faculty_list.count(),
        'student_count': students.count(),
        'course_count': offerings.count(),
        'faculty_workload': faculty_workload,
        'attendance_shortage_count': shortage_count,
    }


def get_admin_analytics(college):
    """
    Computes college-wide academic overview, department comparisons, course activity,
    student participation, and assessment totals.
    """
    departments = Department.objects.filter(college=college, is_active=True)
    dept_stats = []

    for dept in departments:
        f_count = CollegeAccount.objects.filter(college=college, department=dept, role=CollegeAccount.Role.FACULTY, is_active=True).count()
        s_count = StudentProfile.objects.filter(department=dept, account__is_active=True).count()
        c_count = CourseOffering.objects.filter(college=college, department=dept, is_active=True).count()
        dept_stats.append({
            'department': dept,
            'faculty_count': f_count,
            'student_count': s_count,
            'courses_count': c_count,
        })

    total_quizzes = Quiz.objects.filter(course_offering__college=college).count()
    total_assignments = Assignment.objects.filter(offering__college=college).count()
    total_sessions = AttendanceSession.objects.filter(offering__college=college, status='completed').count()

    return {
        'college': college,
        'departments': dept_stats,
        'total_departments': departments.count(),
        'total_faculty': CollegeAccount.objects.filter(college=college, role=CollegeAccount.Role.FACULTY, is_active=True).count(),
        'total_students': StudentProfile.objects.filter(account__college=college, account__is_active=True).count(),
        'total_courses': CourseOffering.objects.filter(college=college, is_active=True).count(),
        'total_quizzes': total_quizzes,
        'total_assignments': total_assignments,
        'total_attendance_sessions': total_sessions,
    }


def export_analytics_excel(data, role='admin'):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Analytics Report"

    if role == 'admin':
        ws.append(["Department", "Faculty Count", "Student Count", "Course Count"])
        for d in data.get('departments', []):
            ws.append([str(d['department'].name), d['faculty_count'], d['student_count'], d['courses_count']])
    elif role == 'faculty':
        ws.append(["Course Code", "Course Title", "Enrolled Students", "Topics", "Quizzes", "Assignments", "Sessions"])
        for c in data.get('courses_data', []):
            off = c['offering']
            ws.append([str(off.code), str(off.title), c['enrolled_count'], c['topics_count'], c['quizzes_count'], c['assignments_count'], c['sessions_count']])
    elif role == 'student':
        ws.append(["Course", "Total Topics", "Completed Topics", "Progress %", "Attendance %", "Avg Quiz %", "Avg Assignment %"])
        for c in data.get('course_analytics', []):
            off = c['offering']
            ws.append([str(off.title), c['total_topics'], c['completed_topics'], c['completion_pct'], c['attendance_pct'], c['avg_quiz_score'] or "N/A", c['avg_asg_score'] or "N/A"])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()


def export_analytics_pdf(data, role='admin'):
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, 750, f"Rise LMS Academic Analytics ({role.title()})")
    c.setFont("Helvetica", 10)
    c.drawString(50, 735, f"Generated: {timezone.now().strftime('%Y-%m-%d %H:%M:%S')}")

    y = 700
    if role == 'admin':
        c.drawString(50, y, f"Total Departments: {data.get('total_departments', 0)}")
        y -= 20
        c.drawString(50, y, f"Total Faculty: {data.get('total_faculty', 0)}")
        y -= 20
        c.drawString(50, y, f"Total Students: {data.get('total_students', 0)}")
        y -= 20
        c.drawString(50, y, f"Total Courses: {data.get('total_courses', 0)}")
        y -= 30
        c.setFont("Helvetica-Bold", 12)
        c.drawString(50, y, "Department Breakdown:")
        y -= 20
        c.setFont("Helvetica", 10)
        for d in data.get('departments', []):
            c.drawString(60, y, f"{d['department'].name}: {d['student_count']} Students, {d['faculty_count']} Faculty, {d['courses_count']} Courses")
            y -= 18
            if y < 60:
                c.showPage()
                y = 750
    elif role == 'faculty':
        c.drawString(50, y, f"Assigned Courses: {len(data.get('courses_data', []))}")
        y -= 30
        for cd in data.get('courses_data', []):
            c.drawString(50, y, f"{cd['offering'].code} - {cd['offering'].title}: {cd['enrolled_count']} students")
            y -= 18
    elif role == 'student':
        c.drawString(50, y, f"Overall Progress: {data.get('overall_completion_pct', 0)}%")
        y -= 20
        c.drawString(50, y, f"Global Attendance: {data.get('global_attendance_pct', 0)}%")
        y -= 30
        for ca in data.get('course_analytics', []):
            c.drawString(50, y, f"{ca['offering'].title}: {ca['completion_pct']}% Progress, {ca['attendance_pct']}% Attendance")
            y -= 18

    c.save()
    buf.seek(0)
    return buf.getvalue()
