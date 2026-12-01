import io
from django.contrib import messages
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import FileResponse, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_datetime
from django.utils import timezone
from django.views.decorators.http import require_POST
from ..models import CollegeAccount, StudentProfile, Division
from ..permissions import role_required
from .forms import AssignmentForm
from .models import *
from . import services as s


def context(request, **values):
    return dict(college=request.college,account=request.college_account,role=request.college_account.role,**values)


def assignment(request,pk):
    return get_object_or_404(Assignment,pk=pk,college=request.college)


def profile(request):
    return get_object_or_404(StudentProfile,account=request.college_account)


def integer(value):
    try:
        return int(value) if value else None
    except (TypeError,ValueError):
        raise ValidationError('Select a valid record.')


def date(value):
    try:
        dt = parse_datetime(value or '')
        if dt is None:
            raise ValueError()
        return timezone.make_aware(dt) if timezone.is_naive(dt) else dt
    except (ValueError,TypeError):
        raise ValidationError('Enter a valid deadline.')


@role_required('faculty','student')
def assignment_list(request):
    query = Assignment.objects.filter(college=request.college).select_related('offering','unit','topic')
    if request.college_account.role == 'faculty':
        query = query.filter(owner=request.college_account)
    else:
        student = profile(request)
        visible = []
        for a in query:
            try:
                s.student_access(a,student); visible.append(a.pk)
            except PermissionDenied:
                pass
        query = query.filter(pk__in=visible)
    dashboard = [dict(assignment=a,report=s.analytics(a,request.college_account)) for a in query] if request.college_account.role == 'faculty' else []
    return render(request,'shivaji_polytechnic_college/assignments/list.html',context(request,dashboard=dashboard,assignments=query,notifications=AssignmentNotification.objects.filter(student__account=request.college_account).order_by('-created_at')[:30]))


@role_required('faculty')
def assignment_edit(request,pk=None):
    obj = assignment(request,pk) if pk else None
    if obj:
        s.faculty_access(obj,request.college_account)
    form = AssignmentForm(request.POST or None,instance=obj,actor=request.college_account)
    if request.method == 'POST' and form.is_valid():
        try:
            obj = s.save_assignment(form.save(commit=False),request.college_account)
            return redirect('college_001:assignment_detail',pk=obj.pk)
        except ValidationError as exc:
            form.add_error(None,exc)
    return render(request,'shivaji_polytechnic_college/assignments/form.html',context(request,form=form))


@role_required('faculty','student')
def assignment_detail(request,pk):
    a = assignment(request,pk); actor = request.college_account
    faculty = actor.role == 'faculty'; student = None; submission = None
    if faculty:
        s.faculty_access(a,actor)
    else:
        student = profile(request); s.student_access(a,student)
        submission = a.submissions.filter(s.Q(student=student)|s.Q(group__memberships__student=student)).distinct().first()
    if request.method == 'POST':
        try:
            action = request.POST.get('action')
            if action == 'message':
                target = get_object_or_404(StudentProfile,pk=integer(request.POST.get('private_student'))) if faculty and a.discussion_mode == 'private' else None
                s.post_message(a,actor,request.POST.get('message',''),target)
            elif action in ('join','leave') and not faculty:
                group = get_object_or_404(AssignmentGroup,pk=integer(request.POST.get('group')),assignment=a)
                s.change_membership(group.pk,student,actor,leave=action=='leave')
            elif action == 'group' and faculty:
                s.create_group(a.pk,actor,request.POST.get('name',''))
            elif action == 'member' and faculty:
                group = get_object_or_404(AssignmentGroup,pk=integer(request.POST.get('group')),assignment=a)
                member = get_object_or_404(s.students(a),pk=integer(request.POST.get('student')))
                s.change_membership(group.pk,member,actor,leave=request.POST.get('leave')=='yes')
            elif action == 'lock' and faculty:
                a.membership_locked = True; s.save_assignment(a,actor)
            elif action == 'extend' and faculty:
                division = get_object_or_404(Division,pk=integer(request.POST.get('division')),college=request.college) if request.POST.get('division') else None
                s.extend_deadline(a.pk,actor,date(request.POST.get('deadline')),request.POST.get('reason',''),division)
            elif action == 'resubmit' and faculty:
                sub = get_object_or_404(AssignmentSubmission,pk=integer(request.POST.get('submission')),assignment=a)
                s.authorize_resubmission(sub.pk,actor,request.POST.get('reason',''))
            elif action == 'save' and not faculty:
                s.save_draft(a.pk,student,request.POST.get('text','')); messages.success(request,'Draft saved.')
            else:
                raise PermissionDenied
            return redirect('college_001:assignment_detail',pk=a.pk)
        except ValidationError as exc:
            messages.error(request,'; '.join(exc.messages))
    student_deadline = s.effective_deadline(a,student) if student else a.deadline
    if submission and submission.group_id:
        student_deadline = min(s.effective_deadline(a,m.student) for m in submission.group.memberships.select_related('student'))
    versions = submission.versions.prefetch_related('files') if submission else []
    rows = s.analytics(a,actor) if faculty else None
    return render(request,'shivaji_polytechnic_college/assignments/detail.html',context(request,a=a,faculty=faculty,student=student,submission=submission,versions=versions,deadline=student_deadline,result=a.results.filter(student=student).first() if student else None,groups=a.groups.prefetch_related('memberships__student__account'),roster=s.students(a) if faculty else [],divisions=Division.objects.filter(college=request.college,program_class_id=a.offering.program_class_id),discussion=s.discussion_messages(a,actor),report=rows,extensions=a.extensions.select_related('actor','division').order_by('-created_at')))


@role_required('student')
@require_POST
def autosave(request,pk):
    a = assignment(request,pk)
    try:
        sub = s.save_draft(a.pk,profile(request),request.POST.get('text',''))
        return JsonResponse({'saved':True,'at':sub.updated_at.isoformat()})
    except ValidationError as exc:
        return JsonResponse({'error':'; '.join(exc.messages)},status=400)


@role_required('student')
@require_POST
def assignment_submit(request,pk):
    a = assignment(request,pk)
    try:
        v = s.submit(a.pk,profile(request),request.POST.get('text',''),request.FILES.getlist('files'),confirmed=request.POST.get('confirm')=='yes')
        messages.success(request,f'Submission received. Receipt: {v.receipt}')
        return redirect('college_001:assignment_detail',pk=a.pk)
    except ValidationError as exc:
        # Preserve valid text when file validation or confirmation fails.
        try:
            s.save_draft(a.pk,profile(request),request.POST.get('text',''))
        except ValidationError:
            pass
        messages.error(request,'; '.join(exc.messages))
        return redirect('college_001:assignment_detail',pk=a.pk)


@role_required('faculty','student')
def download(request,pk):
    f = get_object_or_404(AssignmentFile.objects.select_related('version__submission__assignment'),pk=pk)
    a = f.version.submission.assignment
    if a.college_id != request.college.pk:
        raise PermissionDenied
    if request.college_account.role == 'faculty':
        s.faculty_access(a,request.college_account)
    else:
        student = profile(request); s.enrolled(a,student)
        if student.pk not in f.version.member_ids:
            raise PermissionDenied
    response = FileResponse(f.file.open('rb'),as_attachment=True,filename=f.original_name,content_type='application/octet-stream')
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@role_required('faculty')
def grading(request,pk,version_id):
    a = assignment(request,pk); s.faculty_access(a,request.college_account)
    v = get_object_or_404(AssignmentVersion,pk=version_id,submission__assignment=a)
    if request.method == 'POST':
        try:
            criteria = {c['name']:request.POST.get('criterion_'+str(i),'') for i,c in enumerate(a.criteria)}
            s.evaluate(v.pk,request.college_account,marks=request.POST.get('marks'),criteria_marks=criteria,feedback=request.POST.get('feedback',''),student_id=integer(request.POST.get('student')))
            messages.success(request,'Evaluation saved.')
            return redirect('college_001:assignment_detail',pk=a.pk)
        except ValidationError as exc:
            messages.error(request,'; '.join(exc.messages))
    return render(request,'shivaji_polytechnic_college/assignments/grading.html',context(request,a=a,v=v,members=StudentProfile.objects.filter(pk__in=v.member_ids).select_related('account'),evaluations=v.evaluations.select_related('student__account'),matches=s.similarity(v,request.college_account)))


@role_required('faculty')
def publication(request,pk):
    a = assignment(request,pk); s.faculty_access(a,request.college_account)
    try:
        sid = integer(request.POST.get('student') if request.method == 'POST' else request.GET.get('student'))
        rows = s.publication_preview(a,request.college_account,sid)
        if request.method == 'POST':
            try:
                preview = signing.loads(request.POST.get('preview_token',''),salt='assignment-publication',max_age=1800)
            except signing.BadSignature:
                raise ValidationError('Publication preview expired. Review the results again.')
            if preview != {'assignment':a.pk,'rows':s.publication_snapshot(rows)}:
                raise ValidationError('Results changed since preview. Review them again.')
            s.publish(a.pk,request.college_account,student_id=sid,confirmation=request.POST.get('confirmation',''),expected_preview=preview['rows'])
            messages.success(request,'Marks and feedback published and permanently locked.')
            return redirect('college_001:assignment_detail',pk=a.pk)
    except ValidationError as exc:
        messages.error(request,'; '.join(exc.messages)); rows = []; sid = None
    return render(request,'shivaji_polytechnic_college/assignments/publish.html',context(request,a=a,rows=rows,student_id=sid,preview_token=signing.dumps({'assignment':a.pk,'rows':s.publication_snapshot(rows)},salt='assignment-publication')))


@role_required('faculty')
def reports(request,pk):
    a = assignment(request,pk); s.faculty_access(a,request.college_account)
    try:
        division_id = integer(request.GET.get('division'))
    except ValidationError:
        return HttpResponse('Invalid division.',status=400)
    data = s.analytics(a,request.college_account,division_id)
    kind = request.GET.get('export')
    columns = ['Student','Division','Group','Status','Published marks','Maximum','Feedback']
    rows = [[r['name'],r['division'],r['group'],r['status'],str(r['marks']) if r['marks'] is not None else '',str(a.maximum_marks),r['result'].feedback if r['result'] else ''] for r in data['rows']]
    if kind == 'xlsx':
        from openpyxl import Workbook
        book = Workbook(); sheet = book.active; sheet.title = 'Assignments'; sheet.append(columns)
        for row in rows:
            sheet.append(row)
            for cell in sheet[sheet.max_row]:
                if isinstance(cell.value,str):
                    cell.data_type = 's'
        sheet.freeze_panes = 'A2'; sheet.auto_filter.ref = sheet.dimensions
        for label,buckets in (('Group performance',data['groups']),('Division performance',data['divisions'])):
            summary = book.create_sheet(label)
            summary.append(['Name','Students','Submitted','Published','Average published marks'])
            for bucket in buckets:
                summary.append([bucket['name'],bucket['students'],bucket['submitted'],bucket['published'],bucket['average']])
                summary.cell(summary.max_row,1).data_type = 's'
        stream = io.BytesIO(); book.save(stream); stream.seek(0)
        return FileResponse(stream,as_attachment=True,filename=f'assignment-{a.pk}.xlsx',content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    if kind == 'pdf':
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
        from reportlab.lib.styles import getSampleStyleSheet
        from xml.sax.saxutils import escape
        stream = io.BytesIO(); styles = getSampleStyleSheet()
        story = [Paragraph(escape(a.title),styles['Title'])]
        for buckets in (data['groups'],data['divisions']):
            for bucket in buckets:
                story += [Paragraph(escape(f"{bucket['name']}: {bucket['submitted']}/{bucket['students']} submitted, {bucket['published']} published, average {bucket['average']}"),styles['Normal']),Spacer(1,8)]
        for row in rows:
            story += [Paragraph(escape(' | '.join(row)),styles['Normal']),Spacer(1,12)]
        SimpleDocTemplate(stream).build(story); stream.seek(0)
        return FileResponse(stream,as_attachment=True,filename=f'assignment-{a.pk}.pdf',content_type='application/pdf')
    return render(request,'shivaji_polytechnic_college/assignments/report.html',context(request,a=a,report=data,divisions=Division.objects.filter(college=request.college,program_class_id=a.offering.program_class_id)))
