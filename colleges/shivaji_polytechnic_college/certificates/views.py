from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import HttpResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from ..models import CollegeAccount, CourseOffering, StudentProfile
from ..permissions import COLLEGE_SESSION_KEY, role_required, college_login_required
from .models import IssuedCertificate, StudentBadge, CourseCertificateRule
from .services import (
    evaluate_certificate_eligibility, issue_certificate, generate_certificate_pdf,
    verify_certificate
)


@role_required(CollegeAccount.Role.STUDENT)
def student_certificates_gallery(request):
    account_id = request.session.get(COLLEGE_SESSION_KEY)
    account = get_object_or_404(CollegeAccount, id=account_id, is_active=True)
    student = get_object_or_404(StudentProfile, account=account)

    certificates = IssuedCertificate.objects.filter(
        student=student, is_revoked=False
    ).select_related('offering', 'template')

    badges = StudentBadge.objects.filter(student=student).select_related('badge')

    # Enrolled courses for claiming
    enrolled_offerings = CourseOffering.objects.filter(
        courseenrollment__student_profile=student,
        courseenrollment__is_active=True,
        is_active=True,
    )
    eligible_courses = []
    for off in enrolled_offerings:
        if not certificates.filter(offering=off).exists():
            elig = evaluate_certificate_eligibility(off, student)
            if elig['is_eligible']:
                eligible_courses.append(off)

    return render(request, 'shivaji_polytechnic_college/certificates/gallery.html', {
        'student': student,
        'certificates': certificates,
        'badges': badges,
        'eligible_courses': eligible_courses,
    })


@role_required(CollegeAccount.Role.STUDENT)
def download_certificate_pdf(request, certificate_id):
    account_id = request.session.get(COLLEGE_SESSION_KEY)
    account = get_object_or_404(CollegeAccount, id=account_id, is_active=True)
    student = get_object_or_404(StudentProfile, account=account)
    cert = get_object_or_404(
        IssuedCertificate, id=certificate_id, student=student, is_revoked=False,
        approval_status=IssuedCertificate.ApprovalStatus.APPROVED
    )

    base_url = request.build_absolute_uri('/')[:-1]
    pdf_bytes = generate_certificate_pdf(cert, base_url=base_url)
    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    filename = f"certificate_{cert.certificate_number}.pdf"
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


@role_required(CollegeAccount.Role.STUDENT)
@require_POST
def claim_certificate(request, offering_id):
    account_id = request.session.get(COLLEGE_SESSION_KEY)
    account = get_object_or_404(CollegeAccount, id=account_id, is_active=True)
    student = get_object_or_404(StudentProfile, account=account)
    offering = get_object_or_404(CourseOffering, id=offering_id, is_active=True)

    try:
        cert = issue_certificate(offering, student)
        if cert.approval_status == IssuedCertificate.ApprovalStatus.PENDING:
            messages.info(request, "Certificate claim submitted for faculty approval.")
        else:
            messages.success(request, f"Congratulations! Certificate {cert.certificate_number} issued successfully.")
    except ValidationError as e:
        messages.error(request, str(e))

    return redirect('college_001:student_certificates')


def public_verify_certificate(request, identifier):
    """Public verification page open to all users without authentication."""
    result = verify_certificate(identifier)
    return render(request, 'shivaji_polytechnic_college/certificates/verify.html', {'result': result, 'identifier': identifier})
