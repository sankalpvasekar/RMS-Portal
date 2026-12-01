from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from config.tenant_context import get_current_college_id
from ..forms.resource import LearningResourceForm
from ..models import (College, CourseEnrollment, LearningProgress, LearningResource,
                      LearningBookmark, LearningNote)
from ..permissions import college_login_required, role_required
from ..models import CollegeAccount, StudentProfile
from ..models import FacultyCourseAssignment


def college_context():
    return get_object_or_404(College, college_id=get_current_college_id(), is_active=True)


@role_required(CollegeAccount.Role.FACULTY)
def faculty_resource_list(request):
    college = college_context()
    resources = LearningResource.objects.filter(
        college=college,
    ).filter(
        Q(faculty_owner_id=request.college_account.id)
        | Q(offering__faculty_assignments__faculty=request.college_account)
    ).select_related('offering', 'unit', 'topic').order_by('-updated_at')
    return render(request, 'shivaji_polytechnic_college/faculty/resources.html', {'resources': resources})


@role_required(CollegeAccount.Role.FACULTY)
def faculty_resource_create(request):
    college = college_context()
    form = LearningResourceForm(request.POST or None)
    assigned = FacultyCourseAssignment.objects.filter(
        faculty=request.college_account, offering__college=college
    ).values_list('offering_id', flat=True)
    form.fields['offering'].queryset = form.fields['offering'].queryset.filter(
        Q(faculty_owner_id=request.college_account.id) | Q(id__in=assigned),
        college=college,
    )
    form.fields['unit'].queryset = form.fields['unit'].queryset.filter(
        Q(offering__faculty_owner_id=request.college_account.id)
        | Q(offering__faculty_assignments__faculty=request.college_account),
        offering__college=college,
    )
    form.fields['topic'].queryset = form.fields['topic'].queryset.filter(
        Q(unit__offering__faculty_owner_id=request.college_account.id)
        | Q(unit__offering__faculty_assignments__faculty=request.college_account),
        unit__offering__college=college,
    )
    if request.method == 'POST':
        if form.is_valid():
            resource = form.save(commit=False)
            offering = resource.offering
            account_id = request.college_account.id
            if offering.college_id != college.id:
                raise PermissionDenied
            if not (offering.faculty_owner_id == account_id or FacultyCourseAssignment.objects.filter(
                offering=offering, faculty=request.college_account
            ).exists()):
                raise PermissionDenied
            if resource.unit.offering_id != offering.id or resource.topic.unit_id != resource.unit.id:
                raise PermissionDenied
            resource.college = college
            resource.faculty_owner_id = account_id
            resource.save()
            return redirect('college_001:faculty_resources')
    return render(request, 'shivaji_polytechnic_college/faculty/resource_form.html', {'form': form})


@role_required(CollegeAccount.Role.STUDENT)
def student_resources(request, topic_id):
    college = college_context()
    profile = get_object_or_404(
        StudentProfile, account_id=request.session['college_001_account_id'],
        account__college=college,
    )
    resources = LearningResource.objects.filter(
        college=college,
        topic_id=topic_id,
        status__in=(LearningResource.Status.PUBLISHED, LearningResource.Status.SCHEDULED),
    ).select_related('offering')
    visible = []
    for resource in resources:
        if (resource.is_available() and resource.offering.is_available()
                and resource.unit.is_active and resource.topic.is_active
                and CourseEnrollment.objects.filter(
            offering=resource.offering, is_active=True,
        ).filter(
            Q(student_profile=profile)
            | Q(student_profile__isnull=True, student_id=profile.account_id)
        ).exists()):
            visible.append(resource)
    return render(request, 'shivaji_polytechnic_college/student/resources.html', {'resources': visible})


@role_required(CollegeAccount.Role.STUDENT)
def learning_viewer(request, resource_id):
    college = college_context()
    profile = get_object_or_404(
        StudentProfile, account_id=request.session['college_001_account_id'],
        account__college=college,
    )
    resource = get_object_or_404(
        LearningResource, id=resource_id, college=college,
        status__in=(LearningResource.Status.PUBLISHED, LearningResource.Status.SCHEDULED),
    )
    if not resource.is_available():
        raise PermissionDenied
    if (not resource.offering.is_available()
            or not resource.unit.is_active or not resource.topic.is_active):
        raise PermissionDenied
    if not CourseEnrollment.objects.filter(
        offering=resource.offering, is_active=True,
    ).filter(
        Q(student_profile=profile)
        | Q(student_profile__isnull=True, student_id=profile.account_id)
    ).exists():
        raise PermissionDenied
    progress, _ = LearningProgress.objects.get_or_create(
        resource=resource, student_id=profile.account_id
    )
    if progress.opened_at is None:
        progress.opened_at = timezone.now()
        progress.save(update_fields=['opened_at'])
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'bookmark':
            LearningBookmark.objects.get_or_create(
                resource=resource, student_id=profile.account_id
            )
        elif action == 'note':
            LearningNote.objects.update_or_create(
                resource=resource, student_id=profile.account_id,
                defaults={'note': request.POST.get('note', '')},
            )
        elif action == 'complete':
            progress.completed = True
            progress.completed_at = timezone.now()
            progress.save(update_fields=['completed', 'completed_at'])
    note = LearningNote.objects.filter(resource=resource, student_id=profile.account_id).first()
    return render(request, 'shivaji_polytechnic_college/student/viewer.html', {
        'resource': resource,
        'progress': progress,
        'note': note,
    })
