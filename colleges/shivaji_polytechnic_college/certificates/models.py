import uuid
from django.db import models
from django.utils import timezone
from ..models import College, CollegeAccount, CourseOffering, StudentProfile


class CertificateTemplate(models.Model):
    college = models.ForeignKey(College, on_delete=models.CASCADE, related_name='certificate_templates')
    title = models.CharField(max_length=200, default="Standard Certificate of Completion")
    signatory_title = models.CharField(max_length=100, default="Principal / Academic Director")
    signatory_name = models.CharField(max_length=150, default="Shivaji Polytechnic College")
    header_text = models.CharField(max_length=255, default="Certificate of Completion")
    body_text_template = models.TextField(
        default="This is to certify that {student_name} (Enrollment: {enrollment_number}) has successfully fulfilled all academic requirements and completed the course {course_title}."
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.title} ({self.college.name})"


class CourseCertificateRule(models.Model):
    offering = models.OneToOneField(CourseOffering, on_delete=models.CASCADE, related_name='certificate_rule')
    template = models.ForeignKey(CertificateTemplate, null=True, blank=True, on_delete=models.SET_NULL)
    min_progress_percent = models.DecimalField(max_digits=5, decimal_places=2, default=100.0)
    min_quiz_score_percent = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    min_assignment_score_percent = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    min_attendance_percent = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    requires_approval = models.BooleanField(default=False)
    is_enabled = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class IssuedCertificate(models.Model):
    class ApprovalStatus(models.TextChoices):
        APPROVED = 'approved', 'Approved'
        PENDING = 'pending', 'Pending Approval'
        REJECTED = 'rejected', 'Rejected'

    certificate_number = models.CharField(max_length=64, unique=True, db_index=True)
    verification_code = models.CharField(max_length=64, unique=True, db_index=True, default=uuid.uuid4)
    offering = models.ForeignKey(CourseOffering, on_delete=models.CASCADE, related_name='certificates_issued')
    student = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='certificates')
    template = models.ForeignKey(CertificateTemplate, null=True, on_delete=models.SET_NULL)
    issued_at = models.DateTimeField(auto_now_add=True)
    is_revoked = models.BooleanField(default=False)
    revocation_reason = models.TextField(blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    final_progress_percent = models.DecimalField(max_digits=5, decimal_places=2)
    final_grade_percent = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    final_attendance_percent = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)

    approval_status = models.CharField(max_length=15, choices=ApprovalStatus.choices, default=ApprovalStatus.APPROVED)
    approved_by = models.ForeignKey(CollegeAccount, null=True, blank=True, on_delete=models.SET_NULL, related_name='certificates_approved')

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=('offering', 'student'),
                condition=models.Q(is_revoked=False),
                name='unique_active_certificate_per_student_offering',
            )
        ]
        ordering = ('-issued_at',)


class CertificateAudit(models.Model):
    class Action(models.TextChoices):
        ISSUED = 'issued', 'Issued'
        APPROVED = 'approved', 'Approved'
        REVOKED = 'revoked', 'Revoked'
        REINSTATED = 'reinstated', 'Reinstated'

    certificate = models.ForeignKey(IssuedCertificate, on_delete=models.CASCADE, related_name='audits')
    action = models.CharField(max_length=20, choices=Action.choices)
    performed_by = models.ForeignKey(CollegeAccount, null=True, blank=True, on_delete=models.SET_NULL)
    reason = models.TextField(blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-timestamp',)


class AchievementBadge(models.Model):
    college = models.ForeignKey(College, on_delete=models.CASCADE, related_name='badges')
    code = models.CharField(max_length=50)
    title = models.CharField(max_length=100)
    description = models.TextField()
    icon = models.CharField(max_length=50, default='award')

    class Meta:
        unique_together = ('college', 'code')

    def __str__(self):
        return self.title


class StudentBadge(models.Model):
    student = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='badges')
    badge = models.ForeignKey(AchievementBadge, on_delete=models.CASCADE)
    awarded_at = models.DateTimeField(auto_now_add=True)
    reason = models.CharField(max_length=255)

    class Meta:
        unique_together = ('student', 'badge')
        ordering = ('-awarded_at',)
