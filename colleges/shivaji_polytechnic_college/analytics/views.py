from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from ..models import CollegeAccount, StudentProfile
from ..permissions import COLLEGE_SESSION_KEY, role_required, college_login_required
from .services import (
    get_student_analytics, get_faculty_analytics, get_hod_analytics,
    get_admin_analytics, export_analytics_excel, export_analytics_pdf
)


@role_required(CollegeAccount.Role.STUDENT)
def student_analytics_view(request):
    account_id = request.session.get(COLLEGE_SESSION_KEY)
    account = get_object_or_404(CollegeAccount, id=account_id, is_active=True)
    student = get_object_or_404(StudentProfile, account=account)
    data = get_student_analytics(student)

    if request.GET.get('export') == 'xlsx':
        content = export_analytics_excel(data, role='student')
        response = HttpResponse(content, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = 'attachment; filename="student_analytics.xlsx"'
        return response
    elif request.GET.get('export') == 'pdf':
        content = export_analytics_pdf(data, role='student')
        response = HttpResponse(content, content_type='application/pdf')
        response['Content-Disposition'] = 'attachment; filename="student_analytics.pdf"'
        return response

    return render(request, 'shivaji_polytechnic_college/analytics/student.html', {'analytics': data, 'student': student})


@role_required(CollegeAccount.Role.FACULTY)
def faculty_analytics_view(request):
    account_id = request.session.get(COLLEGE_SESSION_KEY)
    faculty = get_object_or_404(CollegeAccount, id=account_id, is_active=True)
    data = get_faculty_analytics(faculty)

    if request.GET.get('export') == 'xlsx':
        content = export_analytics_excel(data, role='faculty')
        response = HttpResponse(content, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = 'attachment; filename="faculty_analytics.xlsx"'
        return response
    elif request.GET.get('export') == 'pdf':
        content = export_analytics_pdf(data, role='faculty')
        response = HttpResponse(content, content_type='application/pdf')
        response['Content-Disposition'] = 'attachment; filename="faculty_analytics.pdf"'
        return response

    return render(request, 'shivaji_polytechnic_college/analytics/faculty.html', {'analytics': data, 'faculty': faculty})


@role_required(CollegeAccount.Role.HOD)
def hod_analytics_view(request):
    account_id = request.session.get(COLLEGE_SESSION_KEY)
    hod = get_object_or_404(CollegeAccount, id=account_id, is_active=True)
    data = get_hod_analytics(hod)
    return render(request, 'shivaji_polytechnic_college/analytics/hod.html', {'analytics': data, 'hod': hod})


@role_required(CollegeAccount.Role.ADMIN)
def admin_analytics_view(request):
    account_id = request.session.get(COLLEGE_SESSION_KEY)
    admin = get_object_or_404(CollegeAccount, id=account_id, is_active=True)
    data = get_admin_analytics(admin.college)

    if request.GET.get('export') == 'xlsx':
        content = export_analytics_excel(data, role='admin')
        response = HttpResponse(content, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = 'attachment; filename="college_analytics.xlsx"'
        return response
    elif request.GET.get('export') == 'pdf':
        content = export_analytics_pdf(data, role='admin')
        response = HttpResponse(content, content_type='application/pdf')
        response['Content-Disposition'] = 'attachment; filename="college_analytics.pdf"'
        return response

    return render(request, 'shivaji_polytechnic_college/analytics/admin.html', {'analytics': data, 'admin': admin})
