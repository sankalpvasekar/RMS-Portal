import os
import re
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.text import get_valid_filename
from django.views.decorators.http import require_POST

from config.tenant_context import tenant_atomic
from ..forms.academic import CourseDetailsForm, ResourceForm, TopicForm, UnitForm
from ..models import (
    CollegeAccount, CourseEnrollment, CourseOffering, Division, FacultyCourseAssignment,
    LearningBookmark, LearningNote, LearningProgress, LearningResource,
    Semester, StudentProfile, Topic, TopicProgress, Unit,
)
from ..permissions import COLLEGE_SESSION_KEY, college_login_required, role_required
from ..services.academic import (
    create_students, parse_student_workbook, sync_semester_offerings_and_enrollments,
)


def _faculty_offering(request, offering_id):
    offering = get_object_or_404(
        CourseOffering.objects.select_related('college', 'department', 'subject', 'academic_year'),
        id=offering_id, college=request.college, is_active=True,
    )
    if request.college_account.role == CollegeAccount.Role.ADMIN:
        return offering
    if request.college_account.role == CollegeAccount.Role.HOD and offering.department_id == request.college_account.department_id:
        return offering
    assigned = FacultyCourseAssignment.objects.filter(
        offering=offering, faculty=request.college_account
    ).exists() or offering.faculty_owner_id == request.college_account.id
    if not assigned:
        raise PermissionDenied
    return offering


@role_required(CollegeAccount.Role.FACULTY)
def faculty_courses(request):
    from ..quizzes.models import Quiz
    faculty = request.college_account
    assignments = FacultyCourseAssignment.objects.filter(
        faculty=faculty, offering__college=request.college, offering__is_active=True
    ).values_list('offering_id', flat=True)
    all_courses = CourseOffering.objects.filter(
        Q(id__in=assignments) | Q(faculty_owner_id=faculty.id),
        college=request.college, is_active=True,
    ).distinct().select_related('department', 'academic_year', 'semester', 'subject').order_by('-academic_year__starts_on', 'semester__number', 'code')

    active_courses = []
    archived_courses = []
    for c in all_courses:
        c.units_count = Unit.objects.filter(offering=c, is_active=True).count()
        c.resources_count = LearningResource.objects.filter(offering=c).count()
        c.quizzes_count = Quiz.objects.filter(course_offering=c).count()
        c.students_count = CourseEnrollment.objects.filter(offering=c, is_active=True).count()
        c.is_sem_closed = bool(c.semester and not c.semester.is_open)
        if (c.academic_year and not c.academic_year.is_active) or c.is_sem_closed:
            archived_courses.append(c)
        else:
            active_courses.append(c)

    return render(request, 'shivaji_polytechnic_college/faculty/courses.html', {
        'college': request.college, 'account': faculty, 'role': faculty.role,
        'active_courses': active_courses,
        'archived_courses': archived_courses,
        'all_courses': all_courses,
    })


@role_required(CollegeAccount.Role.FACULTY, CollegeAccount.Role.ADMIN, CollegeAccount.Role.HOD)
def course_builder(request, offering_id):
    offering = _faculty_offering(request, offering_id)
    is_closed_year = bool(offering.academic_year and not offering.academic_year.is_active)
    is_closed_sem = bool(offering.semester and not offering.semester.is_open)
    if request.method == 'POST' and (is_closed_year or is_closed_sem):
        reason = (
            f'Academic Year "{offering.academic_year.name}"' if is_closed_year
            else f'Semester "{offering.semester.name}"'
        )
        messages.error(
            request,
            f'{reason} is closed. This course is archived in read-only mode and cannot be modified.'
        )
        return redirect('college_001:course_builder', offering_id=offering.id)
    action = request.POST.get('action') if request.method == 'POST' else None
    edit_resource = None
    if action == 'edit_resource':
        edit_resource = get_object_or_404(
            LearningResource, id=request.POST.get('resource_id'), offering=offering,
            college=request.college,
        )
    course_form = CourseDetailsForm(
        request.POST if action == 'update_course' else None,
        instance=offering, college=request.college,
    )
    unit_form = UnitForm(request.POST if request.method == 'POST' and request.POST.get('action') == 'add_unit' else None,
                         college=request.college)
    topic_form = TopicForm(request.POST if request.method == 'POST' and request.POST.get('action') == 'add_topic' else None,
                           college=request.college)
    resource_form = ResourceForm(
        request.POST if action == 'add_resource' else None,
        college=request.college, offering=offering,
    )
    unit_edit_forms = {}
    topic_edit_forms = {}
    if request.method == 'POST':
        if action == 'update_course' and course_form.is_valid():
            course_form.save()
            messages.success(request, 'Course overview saved.')
            return redirect('college_001:course_builder', offering_id=offering.id)
        if action == 'add_unit':
            title = request.POST.get('title', '').strip()
            if not title and unit_form.is_valid():
                title = unit_form.cleaned_data.get('title', '').strip()
            if not title:
                messages.error(request, 'Please provide a section title.')
            else:
                seq = (Unit.objects.filter(offering=offering).order_by('-sequence')
                       .values_list('sequence', flat=True).first() or 0) + 1
                unit = Unit.objects.create(
                    offering=offering,
                    title=title,
                    section_type=request.POST.get('section_type', 'custom'),
                    sequence=seq,
                    status=Unit.Status.PUBLISHED,
                    is_active=True,
                )
                Topic.objects.get_or_create(
                    unit=unit,
                    defaults={'title': title, 'sequence': 1, 'status': Topic.Status.PUBLISHED, 'is_active': True}
                )
                messages.success(request, f'Course section "{title}" added.')
            return redirect('college_001:course_builder', offering_id=offering.id)
        if action == 'add_topic' and topic_form.is_valid():
            unit = get_object_or_404(
                Unit, id=request.POST.get('unit_id'), offering=offering, is_active=True
            )
            topic = topic_form.save(commit=False)
            topic.unit = unit
            topic.sequence = (Topic.objects.filter(unit=unit).order_by('-sequence')
                              .values_list('sequence', flat=True).first() or 0) + 1
            topic.save()
            messages.success(request, 'Topic added.')
            return redirect('college_001:course_builder', offering_id=offering.id)
        if action in ('update_unit', 'delete_unit', 'restore_unit', 'move_unit'):
            unit = get_object_or_404(Unit, id=request.POST.get('unit_id'), offering=offering)
            if action == 'delete_unit':
                unit.is_active = False
                unit.save(update_fields=['is_active'])
                messages.success(request, f'Section "{unit.title}" deleted.')
            elif action == 'restore_unit':
                unit.is_active = True
                unit.save(update_fields=['is_active'])
            elif action == 'move_unit':
                _move_item(Unit, unit, request.POST.get('direction'), offering=offering)
            else:
                new_title = request.POST.get('title', '').strip()
                if new_title:
                    unit.title = new_title
                    unit.description = request.POST.get('description', unit.description)
                    unit.save(update_fields=['title', 'description'])
                    messages.success(request, f'Section updated.')
                else:
                    form = UnitForm(request.POST, instance=unit, college=request.college)
                    if form.is_valid():
                        form.save()
                    else:
                        unit_edit_forms[unit.id] = form
            return redirect('college_001:course_builder', offering_id=offering.id)
        if action in ('update_topic', 'delete_topic', 'move_topic', 'restore_topic'):
            topic = get_object_or_404(Topic, id=request.POST.get('topic_id'), unit__offering=offering)
            if action == 'delete_topic':
                topic.is_active = False
                topic.save(update_fields=['is_active'])
            elif action == 'restore_topic':
                topic.is_active = True
                topic.save(update_fields=['is_active'])
            elif action == 'move_topic':
                _move_item(Topic, topic, request.POST.get('direction'), unit=topic.unit)
            else:
                form = TopicForm(request.POST, instance=topic, college=request.college)
                if form.is_valid():
                    form.save()
                else:
                    topic_edit_forms[topic.id] = form
            return redirect('college_001:course_builder', offering_id=offering.id)
        if action == 'add_resource':
            unit_id = request.POST.get('unit_id')
            title = request.POST.get('title', '').strip()
            drive_url = request.POST.get('drive_url', '').strip()
            pdf_file = request.FILES.get('pdf_file')
            if unit_id and title and (pdf_file or drive_url):
                unit = get_object_or_404(Unit, id=unit_id, offering=offering)
                topic, _ = Topic.objects.get_or_create(
                    unit=unit,
                    defaults={'title': unit.title, 'sequence': 1, 'status': Topic.Status.PUBLISHED, 'is_active': True}
                )
                if pdf_file:
                    lower_name = pdf_file.name.lower()
                    if not (lower_name.endswith('.pdf') or lower_name.endswith('.xlsx') or lower_name.endswith('.xls')):
                        messages.error(request, 'Only PDF (.pdf) or Excel (.xlsx, .xls) files are allowed for direct upload.')
                        return redirect('college_001:course_builder', offering_id=offering.id)
                    if pdf_file.size > 25 * 1024 * 1024:
                        messages.error(request, 'Uploaded file must be 25 MB or smaller.')
                        return redirect('college_001:course_builder', offering_id=offering.id)
                    is_excel = lower_name.endswith('.xlsx') or lower_name.endswith('.xls')
                    res_type = 'excel' if is_excel else 'pdf'
                    safe_name = get_valid_filename(pdf_file.name) or ('spreadsheet.xlsx' if is_excel else 'document.pdf')
                    rel_path = f'course_materials/college_{request.college.college_id}/{uuid.uuid4().hex}_{safe_name}'
                    dest_path = Path(settings.BASE_DIR) / 'media' / rel_path
                    dest_path.parent.mkdir(parents=True, exist_ok=True)
                    with open(dest_path, 'wb+') as dest:
                        for chunk in pdf_file.chunks():
                            dest.write(chunk)
                    resource = LearningResource.objects.create(
                        college=request.college,
                        offering=offering,
                        unit=unit,
                        topic=topic,
                        title=title,
                        description='',
                        resource_type=res_type,
                        drive_url='https://localhost/pending',
                        drive_file_id=f'local:{rel_path}',
                        status=LearningResource.Status.PUBLISHED,
                        faculty_owner_id=request.college_account.id,
                    )
                    resource.drive_url = request.build_absolute_uri(
                        reverse('college_001:serve_resource_file', args=[resource.id])
                    )
                    resource.save(update_fields=['drive_url'])
                    label = 'Excel file' if is_excel else 'PDF'
                    messages.success(request, f'{label} "{title}" uploaded to {unit.title}.')
                    return redirect('college_001:course_builder', offering_id=offering.id)
                else:
                    resource_type = request.POST.get('resource_type')
                    if not resource_type:
                        if 'pdf' in title.lower() or drive_url.lower().endswith('.pdf') or '/pdf' in drive_url.lower():
                            resource_type = 'pdf'
                        elif any(x in drive_url.lower() for x in ('youtube', 'youtu.be', 'video', 'vimeo')):
                            resource_type = 'video'
                        else:
                            resource_type = 'other'
                    match = re.search(r'/d/(?:e/)?([^/]+)', urlparse(drive_url).path)
                    file_id = match.group(1) if match else parse_qs(urlparse(drive_url).query).get('id', [None])[0]
                    LearningResource.objects.create(
                        college=request.college,
                        offering=offering,
                        unit=unit,
                        topic=topic,
                        title=title,
                        description=request.POST.get('description', ''),
                        resource_type=resource_type,
                        drive_url=drive_url,
                        drive_file_id=file_id or '',
                        status=LearningResource.Status.PUBLISHED,
                        faculty_owner_id=request.college_account.id,
                    )
                    messages.success(request, f'Link "{title}" added to {unit.title}.')
                    return redirect('college_001:course_builder', offering_id=offering.id)
            elif resource_form.is_valid():
                resource = resource_form.save(commit=False)
                resource.college = request.college
                resource.offering = offering
                resource.faculty_owner_id = request.college_account.id
                resource.save()
                messages.success(request, f'Resource "{resource.title}" saved.')
                return redirect('college_001:course_builder', offering_id=offering.id)
            else:
                messages.error(request, 'Please provide a Title and either upload a PDF or enter a Link.')
        if action == 'add_assignment' and not is_closed_year:
            unit_id = request.POST.get('unit_id')
            title = request.POST.get('title', '').strip()
            max_marks = request.POST.get('maximum_marks', 25)
            deadline = request.POST.get('deadline')
            instructions_url = request.POST.get('instructions_url', '').strip()
            if unit_id and title:
                unit = get_object_or_404(Unit, id=unit_id, offering=offering)
                topic, _ = Topic.objects.get_or_create(
                    unit=unit,
                    defaults={'title': unit.title, 'sequence': 1, 'status': Topic.Status.PUBLISHED, 'is_active': True}
                )
                from ..assignments.models import Assignment
                Assignment.objects.create(
                    college=request.college,
                    owner=request.college_account,
                    offering=offering,
                    unit=unit,
                    topic=topic,
                    title=title,
                    instructions_url=instructions_url or '',
                    maximum_marks=int(max_marks) if max_marks else 25,
                    deadline=deadline or None,
                    status='published',
                )
                messages.success(request, f'Assignment "{title}" created under {unit.title}.')
                return redirect('college_001:course_builder', offering_id=offering.id)
        if action == 'delete_assignment' and not is_closed_year:
            from ..assignments.models import Assignment
            assignment_id = request.POST.get('assignment_id')
            Assignment.objects.filter(id=assignment_id, offering=offering, college=request.college).delete()
            messages.success(request, 'Assignment deleted.')
            return redirect('college_001:course_builder', offering_id=offering.id)
        if action == 'add_quiz':
            if is_closed_year or is_closed_sem:
                messages.error(request, 'Cannot create a quiz in a closed semester or archived year.')
                return redirect('college_001:course_builder', offering_id=offering.id)
            from datetime import datetime, timedelta
            from decimal import Decimal, InvalidOperation
            from ..quizzes.models import Quiz, QuizSection
            from ..quizzes.services import parse_ampm_datetime

            unit_id = request.POST.get('unit_id')
            unit = None
            if unit_id:
                unit = Unit.objects.filter(id=unit_id, offering=offering).first()
            if not unit:
                unit = Unit.objects.filter(offering=offering, is_active=True).order_by('sequence').first()
            if not unit:
                unit = Unit.objects.create(
                    offering=offering, title='Quizzes', sequence=1,
                    status=Unit.Status.PUBLISHED, is_active=True,
                )
            title = request.POST.get('title', '').strip()
            if not title:
                messages.error(request, 'Quiz name / title is required.')
                return redirect('college_001:course_builder', offering_id=offering.id)
            duration = request.POST.get('duration_minutes', '30')
            marks_raw = request.POST.get('default_marks', '1')
            topic, _ = Topic.objects.get_or_create(
                unit=unit,
                defaults={'title': unit.title, 'sequence': 1, 'status': Topic.Status.PUBLISHED, 'is_active': True}
            )
            now = timezone.now()
            starts_dt = parse_ampm_datetime(
                request.POST.get('open_date'),
                request.POST.get('open_hour'),
                request.POST.get('open_minute'),
                request.POST.get('open_ampm'),
            )
            if not starts_dt:
                starts_raw = request.POST.get('starts_at', '').strip()
                try:
                    starts_dt = timezone.make_aware(datetime.fromisoformat(starts_raw)) if starts_raw else now
                except ValueError:
                    starts_dt = now

            ends_dt = parse_ampm_datetime(
                request.POST.get('close_date'),
                request.POST.get('close_hour'),
                request.POST.get('close_minute'),
                request.POST.get('close_ampm'),
            )
            if not ends_dt:
                ends_raw = request.POST.get('ends_at', '').strip()
                try:
                    ends_dt = timezone.make_aware(datetime.fromisoformat(ends_raw)) if ends_raw else (starts_dt + timedelta(days=7))
                except ValueError:
                    ends_dt = starts_dt + timedelta(days=7)

            if ends_dt <= starts_dt:
                ends_dt = starts_dt + timedelta(hours=2)
            try:
                def_marks = Decimal(str(marks_raw))
                if def_marks <= 0:
                    def_marks = Decimal('1')
            except (InvalidOperation, ValueError):
                def_marks = Decimal('1')
            try:
                pass_pct = Decimal(str(request.POST.get('passing_percentage', '40') or '40'))
                if pass_pct < 0 or pass_pct > 100:
                    pass_pct = Decimal('40')
            except (InvalidOperation, ValueError):
                pass_pct = Decimal('40')
            att_limit_raw = request.POST.get('attempt_limit', '1')
            att_limit = int(att_limit_raw) if str(att_limit_raw).isdigit() else 1
            review_vis = request.POST.get('review_visibility')
            if review_vis not in (
                Quiz.Review.AFTER_CLOSE, Quiz.Review.HIDDEN,
                Quiz.Review.IMMEDIATE, Quiz.Review.AFTER_PUBLICATION,
            ):
                review_vis = Quiz.Review.AFTER_CLOSE
            q_per_page_raw = request.POST.get('questions_per_page', '1')
            q_per_page = int(q_per_page_raw) if str(q_per_page_raw).isdigit() else 1

            new_quiz = Quiz.objects.create(
                college=request.college,
                course_offering=offering,
                unit=unit,
                topic=topic,
                faculty_owner=request.college_account,
                title=title,
                status=Quiz.Status.DRAFT,
                starts_at=starts_dt,
                ends_at=ends_dt,
                duration_minutes=max(1, int(duration)) if str(duration).isdigit() else 30,
                attempt_limit=att_limit,
                default_marks=def_marks,
                passing_percentage=pass_pct,
                review_visibility=review_vis,
                shuffle_questions=('shuffle_questions' in request.POST),
                shuffle_options=False,
                questions_per_page=q_per_page,
            )
            QuizSection.objects.create(
                quiz=new_quiz, title='Questions', sequence=1,
                marks_per_question=def_marks,
            )
            messages.success(request, f'Quiz "{title}" created under {unit.title}. Add your MCQ questions below and publish.')
            return redirect('college_001:quiz_questions_manage', quiz_id=new_quiz.id)
        if action == 'delete_quiz' and not (is_closed_year or is_closed_sem):
            from ..quizzes.models import Quiz
            quiz_id = request.POST.get('quiz_id')
            q_obj = Quiz.objects.filter(id=quiz_id, course_offering=offering, college=request.college).first()
            if q_obj:
                if q_obj.attempts.exists():
                    q_obj.status = Quiz.Status.ARCHIVED
                    q_obj.save(update_fields=['status', 'updated_at'])
                    messages.info(request, f'Quiz "{q_obj.title}" has student attempts and was archived instead of deleted.')
                else:
                    q_obj.delete()
                    messages.success(request, 'Quiz deleted.')
            return redirect('college_001:course_builder', offering_id=offering.id)
        if action == 'edit_resource':
            resource_form = ResourceForm(
                request.POST, instance=edit_resource, college=request.college, offering=offering
            )
            if resource_form.is_valid():
                saved = resource_form.save(commit=False)
                saved.drive_file_id = resource_form.cleaned_data.get('drive_file_id', '')
                saved.save()
                return redirect('college_001:course_builder', offering_id=offering.id)
        if action == 'delete_resource' and not is_closed_year:
            res_id = request.POST.get('resource_id')
            resource = get_object_or_404(LearningResource, id=res_id, offering=offering)
            if request.college_account.role in (CollegeAccount.Role.ADMIN, CollegeAccount.Role.HOD) or resource.faculty_owner_id == request.college_account.id:
                res_title = resource.title
                if resource.drive_file_id.startswith('local:'):
                    rel_path = resource.drive_file_id[len('local:'):]
                    media_root = (Path(settings.BASE_DIR) / 'media').resolve()
                    file_path = (media_root / rel_path).resolve()
                    if str(file_path).startswith(str(media_root)) and file_path.is_file():
                        try:
                            file_path.unlink(missing_ok=True)
                        except OSError:
                            pass
                resource.delete()
                messages.success(request, f'Resource "{res_title}" has been deleted.')
            else:
                messages.error(request, 'You do not have permission to delete this resource.')
            return redirect('college_001:course_builder', offering_id=offering.id)
        if action == 'upload_students' and not is_closed_year:
            upload = request.FILES.get('student_file')
            if not upload or upload.size > 5 * 1024 * 1024:
                messages.error(request, 'Upload a valid Excel workbook (.xlsx) no larger than 5 MB.')
            else:
                division_id = request.POST.get('division_id')
                rows, errs = parse_student_workbook(
                    upload, request.college, offering.department,
                    default_program_class_id=offering.program_class_id,
                    default_academic_year_id=offering.academic_year_id,
                    default_semester_id=offering.semester_id,
                    default_division_id=division_id if division_id else None,
                )
                if errs:
                    for err in errs[:3]:
                        messages.error(request, err)
                elif rows:
                    temp_pw = request.POST.get('temporary_password', '').strip() or 'Pass@1470'
                    create_students(rows, request.college, offering.department, temp_pw)
                    for r in rows:
                        phone = r.get('phone')
                        enrollment = r.get('enrollment_number')
                        st_profile = StudentProfile.objects.filter(
                            Q(account__phone_number=phone) | Q(account__enrollment_number=enrollment),
                            account__college=request.college
                        ).first()
                        if st_profile:
                            CourseEnrollment.objects.get_or_create(
                                offering=offering, student_profile=st_profile,
                                defaults={'student_id': st_profile.account_id}
                            )
                    messages.success(request, f'Successfully imported {len(rows)} students into {offering.code} - {offering.title}.')
                    return redirect('college_001:course_builder', offering_id=offering.id)

    from ..assignments.models import Assignment
    from ..quizzes.models import Quiz

    units = Unit.objects.filter(offering=offering, is_active=True).order_by('sequence')
    for unit in units:
        unit.edit_form = unit_edit_forms.get(unit.id) or UnitForm(
            instance=unit, college=request.college
        )
        unit.unit_resources = list(LearningResource.objects.filter(
            offering=offering, unit=unit
        ).order_by('created_at'))
        unit.unit_assignments = list(Assignment.objects.filter(
            offering=offering, unit=unit
        ).order_by('created_at'))
        unit.unit_quizzes = list(Quiz.objects.filter(
            course_offering=offering, unit=unit
        ).order_by('starts_at', 'created_at'))
    resources = LearningResource.objects.filter(
        offering=offering, college=request.college,
    ).select_related('unit', 'topic').order_by('unit__sequence', 'topic__sequence')
    for resource in resources:
        resource.edit_form = (
            resource_form if edit_resource and resource.id == edit_resource.id
            else ResourceForm(instance=resource, college=request.college, offering=offering)
        )
    enrolled_students = CourseEnrollment.objects.filter(
        offering=offering, is_active=True
    ).select_related('student_profile__account', 'student_profile__division').order_by('student_profile__account__full_name')
    divisions = Division.objects.filter(college=request.college, program_class=offering.program_class)

    return render(request, 'shivaji_polytechnic_college/faculty/course_builder.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'offering': offering,
        'units': units, 'resources': resources, 'unit_form': unit_form,
        'topic_form': topic_form, 'resource_form': resource_form,
        'course_form': course_form, 'is_closed_year': is_closed_year,
        'is_closed_sem': is_closed_sem,
        'is_read_only': (is_closed_year or is_closed_sem),
        'enrolled_students': enrolled_students,
        'divisions': divisions,
    })


@tenant_atomic
def _move_item(model, item, direction, **scope):
    delta = -1 if direction == 'up' else 1
    items = list(model.objects.filter(**scope).order_by('sequence', 'id'))
    index = items.index(item)
    target_index = index + delta
    if target_index < 0 or target_index >= len(items):
        return
    items[index], items[target_index] = items[target_index], items[index]
    for sequence, ordered_item in enumerate(items, start=1):
        if ordered_item.sequence != sequence:
            ordered_item.sequence = sequence
            ordered_item.save(update_fields=['sequence'])


def _student_access(request, offering_id):
    profile = get_object_or_404(
        StudentProfile.objects.select_related('account', 'department', 'program_class'),
        account=request.college_account, account__college=request.college,
    )
    enrollment = get_object_or_404(
        CourseEnrollment.objects.select_related('offering', 'offering__semester'),
        Q(student_profile=profile) | Q(student_profile__isnull=True, student_id=profile.account_id),
        offering_id=offering_id, offering__college=request.college, is_active=True,
    )
    if not enrollment.offering.is_available():
        raise PermissionDenied
    return profile, enrollment.offering


def _available_resource_queryset(offering, now=None):
    return LearningResource.objects.filter(
        college=offering.college, offering=offering,
        status__in=(LearningResource.Status.PUBLISHED, LearningResource.Status.SCHEDULED),
    ).select_related('unit', 'topic')


@role_required(CollegeAccount.Role.STUDENT)
def student_courses(request):
    profile = get_object_or_404(
        StudentProfile.objects.select_related('semester', 'program_class', 'department', 'academic_year'),
        account=request.college_account, account__college=request.college,
    )
    # Keep student's assigned semester if it is open & active; otherwise resolve an open one
    if profile.semester and profile.semester.is_open and profile.semester.is_active:
        open_sem = profile.semester
    else:
        open_sem = Semester.objects.filter(
            college=request.college,
            program_class=profile.program_class,
            is_open=True,
            is_active=True,
        ).first()
        if not open_sem and profile.department:
            open_sem = Semester.objects.filter(
                college=request.college,
                program_class__program__department=profile.department,
                is_open=True,
                is_active=True,
            ).first()

    if not open_sem:
        return render(request, 'shivaji_polytechnic_college/student/semester_closed.html', {
            'college': request.college,
            'account': request.college_account,
            'profile': profile,
        })

    if profile.semester_id != open_sem.id:
        profile.semester = open_sem
        profile.program_class = open_sem.program_class
        profile.save(update_fields=['semester', 'program_class'])

    sync_semester_offerings_and_enrollments(
        request.college, profile.department, open_sem, profile.academic_year,
        student_profile=profile,
    )

    enrollments = CourseEnrollment.objects.filter(
        Q(student_profile=profile) | Q(student_profile__isnull=True, student_id=profile.account_id),
        offering__college=request.college, offering__is_active=True, is_active=True,
    ).filter(
        Q(offering__semester=open_sem) | Q(offering__semester__isnull=True)
    ).select_related('offering', 'offering__semester')
    courses = []
    for enrollment in enrollments:
        offering = enrollment.offering
        if not offering.is_available():
            continue
        resources = list(_available_resource_queryset(offering))
        available = [resource for resource in resources if resource.is_available()]
        if offering.completion_rule == CourseOffering.CompletionRule.ALL_TOPICS:
            topic_queryset = Topic.objects.filter(
                unit__offering=offering, unit__is_active=True, is_active=True,
            )
            available_topic_ids = [
                topic.id for topic in topic_queryset if topic.is_available()
            ]
            total = len(available_topic_ids)
            completed_count = TopicProgress.objects.filter(
                topic_id__in=available_topic_ids, student=profile,
            ).count()
        else:
            total = len(available)
            completed_count = LearningProgress.objects.filter(
                resource__in=available, student_id=profile.account_id, completed=True
            ).count()
        from ..assignments.models import Assignment, AssignmentCompletion
        assignments = [a for a in Assignment.objects.filter(offering=offering) if a.available()]
        completed_count += AssignmentCompletion.objects.filter(assignment__in=assignments,student=profile).count()
        total += len(assignments)
        courses.append({
            'offering': offering,
            'progress_percent': round(completed_count * 100 / total) if total else 0,
            'resource_count': total,
        })
    course_ids = [entry['offering'].id for entry in courses]
    continue_learning = LearningProgress.objects.filter(
        student_id=profile.account_id, opened_at__isnull=False,
        completed=False, resource__status__in=(
            LearningResource.Status.PUBLISHED, LearningResource.Status.SCHEDULED,
        ),
        resource__offering_id__in=course_ids,
    ).select_related('resource', 'resource__offering').order_by('-opened_at').first()
    if continue_learning and not continue_learning.resource.is_available():
        continue_learning = None
    return render(request, 'shivaji_polytechnic_college/student/courses.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'courses': courses,
        'continue_learning': continue_learning,
    })


@role_required(CollegeAccount.Role.STUDENT, CollegeAccount.Role.FACULTY, CollegeAccount.Role.HOD, CollegeAccount.Role.ADMIN)
def student_course(request, offering_id):
    is_preview = request.college_account.role != CollegeAccount.Role.STUDENT
    if is_preview:
        offering = _faculty_offering(request, offering_id)
        profile = None
    else:
        profile, offering = _student_access(request, offering_id)

    if request.method == 'POST' and request.POST.get('action') == 'complete_topic' and profile:
        topic = get_object_or_404(
            Topic, id=request.POST.get('topic_id'), unit__offering=offering,
            unit__is_active=True, is_active=True,
        )
        if topic.is_available():
            TopicProgress.objects.get_or_create(topic=topic, student=profile)
        return redirect('college_001:student_course', offering_id=offering.id)

    from ..assignments.models import Assignment, AssignmentCompletion
    from ..quizzes.models import Quiz

    units = Unit.objects.filter(offering=offering, is_active=True).order_by('sequence')
    visible_units = []
    total_items = 0
    completed_items = 0

    for unit in units:
        if not unit.is_available():
            continue

        unit_resources = list(LearningResource.objects.filter(
            offering=offering, unit=unit,
            status__in=(LearningResource.Status.PUBLISHED, LearningResource.Status.SCHEDULED)
        ).select_related('topic').order_by('created_at'))

        unit_quizzes = list(Quiz.objects.filter(
            course_offering=offering, unit=unit,
            status__in=(Quiz.Status.PUBLISHED, Quiz.Status.SCHEDULED),
        ).order_by('starts_at', 'created_at'))

        unit_assignments = list(Assignment.objects.filter(
            offering=offering, unit=unit, status='published'
        ).order_by('created_at'))

        items = []
        for r in unit_resources:
            if r.is_available():
                is_done = False
                if profile:
                    is_done = LearningProgress.objects.filter(
                        resource=r, student_id=profile.account_id, completed=True
                    ).exists()
                items.append({
                    'type': 'resource',
                    'id': r.id,
                    'title': r.title,
                    'resource_type': r.resource_type,
                    'url': r.drive_url,
                    'preview_url': r.get_preview_url(),
                    'is_completed': is_done,
                    'obj': r,
                })
                total_items += 1
                if is_done:
                    completed_items += 1

        for q in unit_quizzes:
            items.append({
                'type': 'quiz',
                'id': q.id,
                'title': q.title,
                'starts_at': q.starts_at,
                'ends_at': q.ends_at,
                'duration': q.duration_minutes,
                'obj': q,
            })
            total_items += 1

        for a in unit_assignments:
            is_done = False
            if profile:
                is_done = AssignmentCompletion.objects.filter(assignment=a, student=profile).exists()
            items.append({
                'type': 'assignment',
                'id': a.id,
                'title': a.title,
                'deadline': a.deadline,
                'max_marks': a.maximum_marks,
                'is_completed': is_done,
                'obj': a,
            })
            total_items += 1
            if is_done:
                completed_items += 1

        unit.section_items = items
        visible_units.append(unit)

    enrolled_count = CourseEnrollment.objects.filter(offering=offering, is_active=True).count()

    return render(request, 'shivaji_polytechnic_college/student/course.html', {
        'college': request.college,
        'account': request.college_account,
        'role': request.college_account.role,
        'offering': offering,
        'units': visible_units,
        'progress': completed_items,
        'resource_total': total_items,
        'is_preview': is_preview,
        'enrolled_count': enrolled_count,
    })


@role_required(CollegeAccount.Role.STUDENT)
def student_bookmarks(request):
    profile = get_object_or_404(
        StudentProfile, account=request.college_account, account__college=request.college
    )
    bookmarks = LearningBookmark.objects.filter(
        student_id=profile.account_id,
        resource__college=request.college,
    ).select_related('resource', 'resource__offering')
    allowed = set(CourseEnrollment.objects.filter(
        Q(student_profile=profile) | Q(student_profile__isnull=True, student_id=profile.account_id),
        offering__college=request.college, is_active=True,
    ).values_list('offering_id', flat=True))
    bookmarks = [
        item for item in bookmarks
        if item.resource.offering_id in allowed and item.resource.is_available()
    ]
    return render(request, 'shivaji_polytechnic_college/student/bookmarks.html', {
        'college': request.college, 'account': request.college_account,
        'role': request.college_account.role, 'bookmarks': bookmarks,
    })


@college_login_required
def serve_resource_file(request, resource_id):
    resource = get_object_or_404(LearningResource, id=resource_id, college=request.college)
    if resource.drive_file_id.startswith('local:'):
        rel_path = resource.drive_file_id[len('local:'):]
        media_root = (Path(settings.BASE_DIR) / 'media').resolve()
        file_path = (media_root / rel_path).resolve()
        if not str(file_path).startswith(str(media_root)) or not file_path.is_file():
            raise Http404('File not found.')
        ext = file_path.suffix.lower()
        base_name = get_valid_filename(resource.title) or 'material'
        if ext == '.xlsx':
            return FileResponse(
                open(file_path, 'rb'),
                content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                as_attachment=True,
                filename=f'{base_name}.xlsx',
            )
        if ext == '.xls':
            return FileResponse(
                open(file_path, 'rb'),
                content_type='application/vnd.ms-excel',
                as_attachment=True,
                filename=f'{base_name}.xls',
            )
        return FileResponse(
            open(file_path, 'rb'),
            content_type='application/pdf',
            as_attachment=False,
            filename=f'{base_name}.pdf',
        )
    return redirect(resource.drive_url)
