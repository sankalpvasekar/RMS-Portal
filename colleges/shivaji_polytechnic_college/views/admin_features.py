from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from ..models import (
    College, CollegeAccount, Department, CourseOffering, StudentProfile,
    LearningResource,
)
from ..permissions import COLLEGE_SESSION_KEY, role_required
from ..gradebook.models import GradePolicyAudit
from ..attendance.models import AttendancePolicyAudit
from ..certificates.models import CertificateAudit


@role_required(CollegeAccount.Role.ADMIN)
def college_profile_settings(request):
    account_id = request.session.get(COLLEGE_SESSION_KEY)
    admin = get_object_or_404(CollegeAccount, id=account_id, is_active=True)
    college = admin.college

    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        if name:
            college.name = name
            college.save(update_fields=['name'])
            messages.success(request, "College profile and branding updated successfully.")
            return redirect('college_001:college_settings')

    return render(request, 'shivaji_polytechnic_college/admin/settings.html', {
        'college': college,
        'admin': admin,
    })


@role_required(CollegeAccount.Role.ADMIN)
@require_POST
def admin_reset_password(request, account_id):
    account_id_session = request.session.get(COLLEGE_SESSION_KEY)
    admin = get_object_or_404(CollegeAccount, id=account_id_session, is_active=True)
    target = get_object_or_404(CollegeAccount, id=account_id, college=admin.college)

    new_password = request.POST.get('new_password', '').strip()
    if len(new_password) < 6:
        messages.error(request, "Password must be at least 6 characters long.")
    else:
        target.set_password(new_password)
        target.must_change_password = True
        target.save(update_fields=['password', 'must_change_password', 'updated_at'])
        messages.success(request, f"Password reset for {target.full_name}. Temporary password set, user must change on next login.")

    return redirect('college_001:account_management')


@role_required(CollegeAccount.Role.ADMIN)
def admin_audit_logs(request):
    account_id = request.session.get(COLLEGE_SESSION_KEY)
    admin = get_object_or_404(CollegeAccount, id=account_id, is_active=True)
    college = admin.college

    # Unified audit logs
    grade_audits = GradePolicyAudit.objects.filter(offering__college=college).select_related('offering', 'actor')[:25]
    att_audits = AttendancePolicyAudit.objects.filter(offering__college=college).select_related('offering', 'actor')[:25]
    cert_audits = CertificateAudit.objects.filter(certificate__offering__college=college).select_related('certificate', 'performed_by')[:25]

    return render(request, 'shivaji_polytechnic_college/admin/audit_logs.html', {
        'college': college,
        'grade_audits': grade_audits,
        'att_audits': att_audits,
        'cert_audits': cert_audits,
    })


@role_required(CollegeAccount.Role.ADMIN)
def admin_resource_usage(request):
    account_id = request.session.get(COLLEGE_SESSION_KEY)
    admin = get_object_or_404(CollegeAccount, id=account_id, is_active=True)
    college = admin.college

    total_resources = LearningResource.objects.filter(college=college).count()
    active_courses = CourseOffering.objects.filter(college=college, is_active=True).count()
    total_students = StudentProfile.objects.filter(account__college=college).count()
    total_faculty = CollegeAccount.objects.filter(college=college, role=CollegeAccount.Role.FACULTY).count()

    return render(request, 'shivaji_polytechnic_college/admin/resource_usage.html', {
        'college': college,
        'total_resources': total_resources,
        'active_courses': active_courses,
        'total_students': total_students,
        'total_faculty': total_faculty,
    })
