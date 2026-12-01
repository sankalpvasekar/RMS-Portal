import calendar
from datetime import date
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from ..models import CourseOffering
from ..permissions import role_required
from ..services.course_access import course_access
from ..services.dashboard import scope, context, integer
from ..services.report_exports import export_report
from .forms import SessionForm
from .models import AttendanceSession, AttendancePolicy, AttendancePolicyAudit
from . import services as s


@role_required('admin','hod','faculty','student')
def dashboard(request):
    try:
        offerings,division,choices=scope(request)
        courses=[{'offering':o,'report':s.summary(o,request.college_account,division)} for o in offerings]
        current=request.GET.get('month') or timezone.localdate().strftime('%Y-%m')
        year,month=map(int,current.split('-')); first=date(year,month,1)
        if not 1900<=year<=2200:
            raise ValueError()
    except (ValidationError,ValueError,TypeError):
        return HttpResponse('Select valid academic filters and a month in YYYY-MM format.',status=400)
    sessions=AttendanceSession.objects.filter(offering__in=offerings,date__year=year,date__month=month).select_related('offering','owner','division')
    if division:
        sessions=sessions.filter(s.Q(division=division)|s.Q(division__isnull=True))
    if request.college_account.role=='student':
        sessions=sessions.filter(records__student__account=request.college_account).distinct()
    sessions=list(sessions)
    weeks=[[{'day':day,'sessions':[session for session in sessions if session.date.day==day]} for day in week] for week in calendar.monthcalendar(year,month)]
    rows=[dict(row,offering=c['offering']) for c in courses for row in c['report']['rows']]
    rollups=[]
    for field,label in (('subject','Subject attendance'),('program_class','Class attendance'),('department','Department attendance')):
        groups={}
        for row in rows:
            obj=getattr(row['offering'],field)
            key=obj.pk if obj else None
            group=groups.setdefault(key,{'name':obj.name if obj else 'Unspecified','counted':0,'attended':0,'shortages':0})
            group['counted']+=row['counted']; group['attended']+=row['present']+row['late']; group['shortages']+=row['shortage']
        for group in groups.values():
            group['percentage']=s.rounded(s.Decimal(group['attended'])*100/group['counted']) if group['counted'] else None
        rollups.append({'label':label,'groups':list(groups.values())})
    exported=export_report(request.GET.get('export'),'attendance','Course and subject attendance',['Course','Subject','Student','Division','Present','Absent','Late','Excused','Attendance %','Threshold %','Shortage','Open registers'],[[r['offering'].title,r['offering'].subject.name if r['offering'].subject else '',r['name'],r['division'],r['present'],r['absent'],r['late'],r['excused'],r['percentage'],r['threshold'],r['shortage'],r['open_sessions']] for r in rows])
    if exported:
        return exported
    denominator=sum(r['counted'] for r in rows); numerator=sum(r['present']+r['late'] for r in rows)
    overall=s.rounded(s.Decimal(numerator)*100/denominator) if denominator else None
    return render(request,'shivaji_polytechnic_college/attendance/dashboard.html',context(request,rollups=rollups,courses=courses,rows=rows,choices=choices,weeks=weeks,month=current,overall=overall,shortages=sum(r['shortage'] for r in rows),unmarked=sum(r['unmarked'] for r in rows),session_count=len(sessions)))


@role_required('faculty')
def create(request,offering_id):
    offering=get_object_or_404(CourseOffering,pk=offering_id,college=request.college)
    course_access(offering,request.college_account,write=True)
    form=SessionForm(request.POST or None,offering=offering,initial={'date':timezone.localdate()})
    if request.method=='POST' and form.is_valid():
        try:
            session=s.create_session(offering.pk,request.college_account,**form.cleaned_data)
            return redirect('college_001:attendance_register',pk=session.pk)
        except ValidationError as exc:
            form.add_error(None,ValidationError(exc.messages))
    return render(request,'shivaji_polytechnic_college/attendance/form.html',context(request,offering=offering,form=form))


@role_required('admin','hod','faculty','student')
def register(request,pk):
    session=get_object_or_404(AttendanceSession.objects.select_related('offering','owner','division'),pk=pk,offering__college=request.college)
    s.session_access(session,request.college_account)
    can_edit=request.college_account.role=='faculty' and session.owner_id==request.college_account.pk
    if request.method=='POST':
        s.session_access(session,request.college_account,write=True)
        try:
            revision=integer(request.POST.get('revision'))
            if revision is None:
                raise ValidationError('Reload the register before saving.')
            if request.POST.get('action') in ('completed','cancelled'):
                s.transition(session.pk,request.college_account,request.POST['action'],request.POST.get('reason',''),expected_revision=revision)
            else:
                statuses={}
                bulk=request.POST.get('bulk')
                for record in session.records.all():
                    value=bulk or request.POST.get('status_'+str(record.student_id))
                    if value:
                        statuses[record.student_id]=value
                s.mark(session.pk,request.college_account,statuses,request.POST.get('reason',''),expected_revision=revision)
            return redirect('college_001:attendance_register',pk=pk)
        except ValidationError as exc:
            messages.error(request,'; '.join(exc.messages))
    records=session.records.select_related('student__account').order_by('student__account__full_name')
    audits=session.attendanceaudit_set.select_related('actor','student__account').order_by('-created_at')
    if request.college_account.role=='student':
        records=records.filter(student__account=request.college_account)
        audits=audits.filter(student__account=request.college_account)
    session.refresh_from_db()
    return render(request,'shivaji_polytechnic_college/attendance/register.html',context(request,session=session,records=records,audits=audits,can_edit=can_edit,statuses=s.MARKING_STATUSES))


@role_required('faculty')
def policy(request,offering_id):
    offering=get_object_or_404(CourseOffering,pk=offering_id,college=request.college)
    course_access(offering,request.college_account,write=True)
    obj=AttendancePolicy.objects.filter(offering=offering).first()
    if request.method=='POST':
        try:
            revision=integer(request.POST.get('revision'))
            if revision is None:
                raise ValidationError('Reload the attendance policy before saving.')
            s.configure_threshold(offering.pk,request.college_account,request.POST.get('threshold'),request.POST.get('reason',''),expected_revision=revision)
            return redirect('college_001:attendance_policy',offering_id=offering.pk)
        except ValidationError as exc:
            messages.error(request,'; '.join(exc.messages))
    return render(request,'shivaji_polytechnic_college/attendance/policy.html',context(request,offering=offering,policy=obj,threshold=obj.threshold if obj else 75,revision=obj.revision if obj else 0,audits=AttendancePolicyAudit.objects.filter(offering=offering).select_related('actor').order_by('-created_at')))
