from decimal import Decimal
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from ..models import CourseOffering, StudentProfile, Quiz, Assignment
from ..permissions import role_required
from ..services.course_access import course_access
from ..services.dashboard import scope, context
from ..services.report_exports import export_report
from .forms import CategoryForm
from .models import GradePolicyAudit, GradeCalculationAudit
from . import services as s


@role_required('admin','hod','faculty','student')
def dashboard(request):
    try:
        offerings,division,choices=scope(request)
        courses=[{'offering':o,'report':s.summary(o,request.college_account,division)} for o in offerings]
    except ValidationError as exc:
        return HttpResponse('; '.join(exc.messages),status=400)
    rows=[dict(row,offering=c['offering']) for c in courses for row in c['report']['rows']]
    values=[Decimal(r['percentage']) for r in rows if r['percentage'] is not None]
    average=s.rounded(sum(values)/len(values)) if values else None
    distribution=[{'label':label,'count':sum(low<=v<high for v in values)} for label,low,high in [('0-39',0,40),('40-59',40,60),('60-79',60,80),('80-100',80,101)]]
    exported=export_report(request.GET.get('export'),'lms-gradebook','Published LMS gradebook',['Course','Student','Division','Published-work percentage','Weight coverage %','Published assessments','Missing submissions','Awaiting results'],[[r['offering'].title,r['name'],r['division'],r['percentage'],r['coverage'],r['published'],r['missing'],r['pending']] for r in rows])
    if exported:
        return exported
    return render(request,'shivaji_polytechnic_college/gradebook/dashboard.html',context(request,courses=courses,rows=rows,choices=choices,average=average,distribution=distribution,total=len(rows),missing=sum(r['missing'] for r in rows),pending=sum(r['pending'] for r in rows)))


@role_required('admin','hod','faculty','student')
def breakdown(request,offering_id,student_id):
    offering=get_object_or_404(CourseOffering,pk=offering_id,college=request.college)
    student=get_object_or_404(StudentProfile,pk=student_id,account__college=request.college)
    data=s.calculate(offering,request.college_account,student)
    exported=export_report(request.GET.get('export'),'student-gradebook','Student published LMS grade breakdown',['Assessment','Source','Category','Status','Marks','Maximum','Percentage'],[[r['title'],r['source'],r['category'],r['status'],r['earned'],r['maximum'],r['percentage']] for r in data['assessments']])
    if exported:
        return exported
    return render(request,'shivaji_polytechnic_college/gradebook/student.html',context(request,offering=offering,student=student,data=data))


@role_required('faculty')
def categories(request,offering_id):
    offering=get_object_or_404(CourseOffering,pk=offering_id,college=request.college)
    course_access(offering,request.college_account,write=True)
    rows,revision=s.policy(offering)
    initial={'revision':revision,'categories':'\n'.join(f"{r['name']} | {r['weight']} | {r['source']} | {','.join(map(str,r['assessment_ids']))}" for r in rows)}
    form=CategoryForm(request.POST or None,initial=initial)
    if request.method=='POST' and form.is_valid():
        try:
            s.configure(offering.pk,request.college_account,form.cleaned_data['categories'],form.cleaned_data['reason'],expected_revision=form.cleaned_data['revision'])
            messages.success(request,'Grade categories saved with audit history. Current summaries use the new weights.')
            return redirect('college_001:gradebook_categories',offering_id=offering.pk)
        except ValidationError as exc:
            form.add_error(None,exc)
    return render(request,'shivaji_polytechnic_college/gradebook/categories.html',context(request,offering=offering,form=form,quizzes=Quiz.objects.filter(course_offering=offering),assignments=Assignment.objects.filter(offering=offering),audits=GradePolicyAudit.objects.filter(offering=offering).select_related('actor').order_by('-created_at'),calculations=GradeCalculationAudit.objects.filter(offering=offering).select_related('student__account','actor').order_by('-created_at')[:50]))


@role_required('faculty')
@require_POST
def recalculate(request,offering_id):
    offering=get_object_or_404(CourseOffering,pk=offering_id,college=request.college)
    try:
        count=s.recalculate(offering.pk,request.college_account)
        messages.success(request,f'Recalculated from published results; created {count} new audit snapshot(s).')
    except ValidationError as exc:
        messages.error(request,'; '.join(exc.messages))
    return redirect('college_001:gradebook_categories',offering_id=offering.pk)
