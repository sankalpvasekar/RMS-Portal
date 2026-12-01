import io
import uuid
import qrcode
from decimal import Decimal
from django.utils import timezone
from django.core.exceptions import ValidationError
from django.db.models import Q
from reportlab.lib.pagesizes import letter, landscape
from reportlab.lib import colors
from reportlab.pdfgen import canvas
from reportlab.lib.units import inch
from ..models import Topic, TopicProgress, CourseOffering, StudentProfile
from ..quizzes.models import QuizResult
from ..assignments.models import AssignmentResult
from ..attendance.models import AttendanceSession, AttendanceRecord
from ..workspace.services import calculate_learning_streak
from .models import (
    CourseCertificateRule, IssuedCertificate, CertificateAudit,
    AchievementBadge, StudentBadge, CertificateTemplate
)


def evaluate_certificate_eligibility(offering, student_profile):
    """
    Checks if student satisfies all criteria specified in CourseCertificateRule:
    - Min Course Progress %
    - Min Quiz Score % (optional)
    - Min Assignment Score % (optional)
    - Min Attendance % (optional)
    """
    try:
        rule = offering.certificate_rule
    except CourseCertificateRule.DoesNotExist:
        # Default rule: 100% progress required
        rule = None

    total_topics = Topic.objects.filter(unit__offering=offering, is_active=True).count()
    completed_topics = TopicProgress.objects.filter(student=student_profile, topic__unit__offering=offering).count()
    progress_pct = round((completed_topics / total_topics * 100), 2) if total_topics > 0 else 0.0

    min_prog = float(rule.min_progress_percent) if rule else 100.0
    is_eligible = (progress_pct >= min_prog)
    reasons = []

    if progress_pct < min_prog:
        reasons.append(f"Course progress {progress_pct}% is below required {min_prog}%.")

    # Quiz check
    quiz_results = QuizResult.objects.filter(student=student_profile, quiz__course_offering=offering)
    quiz_pcts = [float(qr.earned_points / qr.possible_points * 100) for qr in quiz_results if qr.possible_points > 0]
    avg_quiz = round(sum(quiz_pcts) / len(quiz_pcts), 2) if quiz_pcts else None
    if rule and rule.min_quiz_score_percent is not None:
        min_q = float(rule.min_quiz_score_percent)
        if avg_quiz is None or avg_quiz < min_q:
            is_eligible = False
            reasons.append(f"Average quiz score ({avg_quiz or 0}%) is below required {min_q}%.")

    # Assignment check
    asg_results = AssignmentResult.objects.filter(student=student_profile, assignment__offering=offering)
    asg_pcts = [float(ar.percentage) for ar in asg_results if ar.percentage is not None]
    avg_asg = round(sum(asg_pcts) / len(asg_pcts), 2) if asg_pcts else None
    if rule and rule.min_assignment_score_percent is not None:
        min_a = float(rule.min_assignment_score_percent)
        if avg_asg is None or avg_asg < min_a:
            is_eligible = False
            reasons.append(f"Average assignment score ({avg_asg or 0}%) is below required {min_a}%.")

    # Attendance check
    sessions = AttendanceSession.objects.filter(offering=offering, status='completed')
    records = AttendanceRecord.objects.filter(session__in=sessions, student=student_profile)
    pres = records.filter(status__in=['present', 'late']).count()
    tot = records.exclude(status='excused').count()
    att_pct = round((pres / tot * 100), 2) if tot > 0 else 100.0
    if rule and rule.min_attendance_percent is not None:
        min_att = float(rule.min_attendance_percent)
        if att_pct < min_att:
            is_eligible = False
            reasons.append(f"Attendance ({att_pct}%) is below required {min_att}%.")

    return {
        'is_eligible': is_eligible,
        'reasons': reasons,
        'progress_pct': progress_pct,
        'avg_quiz': avg_quiz,
        'avg_asg': avg_asg,
        'attendance_pct': att_pct,
        'requires_approval': rule.requires_approval if rule else False,
    }


def issue_certificate(offering, student_profile, actor=None):
    """Issues certificate if eligible and not already actively issued."""
    existing = IssuedCertificate.objects.filter(offering=offering, student=student_profile, is_revoked=False).first()
    if existing:
        return existing

    eval_res = evaluate_certificate_eligibility(offering, student_profile)
    if not eval_res['is_eligible']:
        raise ValidationError("; ".join(eval_res['reasons']))

    template = getattr(getattr(offering, 'certificate_rule', None), 'template', None)
    if not template:
        template = CertificateTemplate.objects.filter(college=offering.college, is_active=True).first()
        if not template:
            template = CertificateTemplate.objects.create(
                college=offering.college,
                title="Default Certificate Template",
            )

    year_str = timezone.now().strftime('%Y%m')
    cert_no = f"SPC-CERT-{year_str}-{uuid.uuid4().hex[:6].upper()}"
    status = (
        IssuedCertificate.ApprovalStatus.PENDING
        if eval_res['requires_approval']
        else IssuedCertificate.ApprovalStatus.APPROVED
    )

    cert = IssuedCertificate.objects.create(
        certificate_number=cert_no,
        verification_code=str(uuid.uuid4()),
        offering=offering,
        student=student_profile,
        template=template,
        final_progress_percent=Decimal(str(eval_res['progress_pct'])),
        final_grade_percent=Decimal(str(eval_res['avg_quiz'])) if eval_res['avg_quiz'] is not None else None,
        final_attendance_percent=Decimal(str(eval_res['attendance_pct'])),
        approval_status=status,
        approved_by=actor if status == IssuedCertificate.ApprovalStatus.APPROVED else None,
    )

    CertificateAudit.objects.create(
        certificate=cert,
        action=CertificateAudit.Action.ISSUED,
        performed_by=actor,
        reason="Automated completion verification" if not actor else f"Issued by {actor.full_name}",
    )

    # Award completion badge
    check_and_award_badges(student_profile)
    return cert


def generate_certificate_pdf(cert, base_url="http://127.0.0.1:8000"):
    """Generates official landscape PDF certificate with verification QR code."""
    buf = io.BytesIO()
    # Landscape Letter: 11 x 8.5 inches (792 x 612 pt)
    p = canvas.Canvas(buf, pagesize=landscape(letter))
    width, height = landscape(letter)

    # Outer and inner border
    p.setStrokeColor(colors.HexColor('#102A43'))
    p.setLineWidth(5)
    p.rect(20, 20, width - 40, height - 40)
    p.setStrokeColor(colors.HexColor('#2563EB'))
    p.setLineWidth(1.5)
    p.rect(26, 26, width - 52, height - 52)

    # Institution Name
    p.setFont("Helvetica-Bold", 24)
    p.setFillColor(colors.HexColor('#102A43'))
    college_name = cert.offering.college.name.upper()
    p.drawCentredString(width / 2.0, height - 80, college_name)

    # Header / Title
    p.setFont("Helvetica", 14)
    p.setFillColor(colors.HexColor('#64748B'))
    header = cert.template.header_text if cert.template else "CERTIFICATE OF COMPLETION"
    p.drawCentredString(width / 2.0, height - 110, header.upper())

    # Presented to text
    p.setFont("Helvetica", 12)
    p.setFillColor(colors.HexColor('#334155'))
    p.drawCentredString(width / 2.0, height - 160, "This is proudly presented to")

    # Student Name
    p.setFont("Helvetica-Bold", 28)
    p.setFillColor(colors.HexColor('#102A43'))
    student_name = cert.student.account.full_name
    p.drawCentredString(width / 2.0, height - 205, student_name)

    # Underline
    p.setStrokeColor(colors.HexColor('#CBD5E1'))
    p.setLineWidth(1)
    p.line(width / 2.0 - 180, height - 215, width / 2.0 + 180, height - 215)

    # Details paragraph
    p.setFont("Helvetica", 13)
    p.setFillColor(colors.HexColor('#475569'))
    enr = cert.student.account.enrollment_number or "N/A"
    course_name = cert.offering.title
    body = f"for successfully fulfilling all academic requirements for the course"
    p.drawCentredString(width / 2.0, height - 250, body)

    p.setFont("Helvetica-Bold", 18)
    p.setFillColor(colors.HexColor('#2563EB'))
    p.drawCentredString(width / 2.0, height - 280, f'"{course_name}"')

    p.setFont("Helvetica", 11)
    p.setFillColor(colors.HexColor('#64748B'))
    metrics_str = f"Course Progress: {cert.final_progress_percent}%  |  Attendance: {cert.final_attendance_percent}%"
    p.drawCentredString(width / 2.0, height - 310, metrics_str)

    # Signatures
    p.setFont("Helvetica-Bold", 12)
    p.setFillColor(colors.HexColor('#102A43'))
    signatory = cert.template.signatory_name if cert.template else "Principal"
    sig_title = cert.template.signatory_title if cert.template else "Authorized Signatory"

    p.drawString(80, 110, signatory)
    p.setFont("Helvetica", 10)
    p.setFillColor(colors.HexColor('#64748B'))
    p.drawString(80, 95, sig_title)
    p.drawString(80, 80, f"Issued Date: {cert.issued_at.strftime('%B %d, %Y')}")

    # Generate QR Code
    verify_url = f"{base_url}/shivaji-polytechnic-college/verify-certificate/{cert.verification_code}/"
    qr = qrcode.QRCode(box_size=3, border=1)
    qr.add_data(verify_url)
    qr.make(fit=True)
    qr_img = qr.make_image(fill_color="black", back_color="white")

    qr_bytes = io.BytesIO()
    qr_img.save(qr_bytes, format='PNG')
    qr_bytes.seek(0)

    from reportlab.lib.utils import ImageReader
    img_reader = ImageReader(qr_bytes)
    p.drawImage(img_reader, width - 180, 60, width=95, height=95)

    p.setFont("Helvetica", 8)
    p.setFillColor(colors.HexColor('#94A3B8'))
    p.drawString(width - 195, 50, f"Cert: {cert.certificate_number}")
    p.drawString(width - 195, 40, "Scan QR to verify authenticity")

    p.showPage()
    p.save()
    buf.seek(0)
    return buf.getvalue()


def verify_certificate(identifier):
    """Public verification lookup: strictly returns non-sensitive audit metadata."""
    cert = IssuedCertificate.objects.filter(
        Q(verification_code=identifier) | Q(certificate_number=identifier)
    ).select_related('offering__college', 'student__account').first()

    if not cert:
        return {'found': False}

    full_name = cert.student.account.full_name
    initials = full_name[0] + "***" + (full_name[-1] if len(full_name) > 1 else "")

    return {
        'found': True,
        'is_valid': not cert.is_revoked and cert.approval_status == IssuedCertificate.ApprovalStatus.APPROVED,
        'certificate_number': cert.certificate_number,
        'student_masked_name': initials,
        'course_title': cert.offering.title,
        'college_name': cert.offering.college.name,
        'issued_date': cert.issued_at.strftime('%B %d, %Y'),
        'is_revoked': cert.is_revoked,
        'revocation_reason': cert.revocation_reason if cert.is_revoked else None,
    }


def check_and_award_badges(student_profile):
    """Evaluates and awards achievement badges based on real student accomplishments."""
    college = student_profile.account.college

    # 1. First course completion
    cert_count = IssuedCertificate.objects.filter(
        student=student_profile, approval_status=IssuedCertificate.ApprovalStatus.APPROVED, is_revoked=False
    ).count()

    if cert_count >= 1:
        b, _ = AchievementBadge.objects.get_or_create(
            college=college, code='course_master',
            defaults={'title': 'Course Achiever', 'description': 'Completed an accredited course curriculum.', 'icon': 'graduation-cap'}
        )
        StudentBadge.objects.get_or_create(student=student_profile, badge=b, defaults={'reason': 'Completed course certification'})

    # 2. Streak badges
    streak = calculate_learning_streak(student_profile)
    if streak['max_streak'] >= 7:
        b, _ = AchievementBadge.objects.get_or_create(
            college=college, code='streak_7',
            defaults={'title': '7-Day Scholar Streak', 'description': 'Maintained daily learning consistency for 7 days.', 'icon': 'flame'}
        )
        StudentBadge.objects.get_or_create(student=student_profile, badge=b, defaults={'reason': '7-day learning streak achieved'})
