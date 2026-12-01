from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from ..models import CourseOffering
from ..permissions import role_required
from ..services.course_access import course_access
from ..services.dashboard import scope, context
from .models import LiveClass, LiveClassNotification
from .forms import LiveClassForm
from . import services as s


@role_required('admin','hod','faculty','student')
def schedule(request):
    try:
        offerings,division,choices=scope(request)
    except ValidationError as exc:
        return HttpResponse('; '.join(exc.messages),status=400)
    classes=LiveClass.objects.filter(offering__in=offerings).select_related('offering','owner','division').order_by('starts_at')
    if division:
        classes=classes.filter(s.Q(division=division)|s.Q(division__isnull=True))
    if request.college_account.role=='student':
        classes=classes.filter(s.Q(division__isnull=True)|s.Q(division__studentprofile__account=request.college_account)).distinct()
    upcoming=classes.filter(status='scheduled',ends_at__gt=timezone.now())
    history=classes.exclude(pk__in=upcoming.values('pk')).order_by('-starts_at')
    notifications=LiveClassNotification.objects.filter(student__account=request.college_account,live_class__in=classes).order_by('-created_at')[:30]
    return render(request,'shivaji_polytechnic_college/live_classes/schedule.html',context(request,offerings=offerings,choices=choices,upcoming=upcoming,history=history,notifications=notifications))


@role_required('faculty')
def manage(request,offering_id,pk=None):
    offering=get_object_or_404(CourseOffering,pk=offering_id,college=request.college)
    course_access(offering,request.college_account,write=True)
    obj=get_object_or_404(LiveClass,pk=pk,offering=offering) if pk else None
    if obj:
        s.access(obj,request.college_account,write=True)
    form=LiveClassForm(request.POST or None,instance=obj,offering=offering,actor=request.college_account)
    if request.method=='POST' and form.is_valid():
        try:
            obj=s.save_live_class(form.save(commit=False),request.college_account,form.cleaned_data['reason'],expected_revision=form.cleaned_data['revision'])
            messages.success(request,'Live class saved; enrolled students have an in-app announcement.')
            return redirect('college_001:live_classes')
        except ValidationError as exc:
            form.add_error(None,ValidationError(exc.messages))
    audits=obj.liveclassaudit_set.select_related('actor').order_by('-created_at') if obj else []
    return render(request,'shivaji_polytechnic_college/live_classes/form.html',context(request,offering=offering,form=form,audits=audits))


@role_required('admin','hod','faculty','student')
@require_POST
def join(request,pk):
    obj=get_object_or_404(LiveClass,pk=pk,offering__college=request.college)
    try:
        return redirect(s.join(obj.pk,request.college_account))
    except ValidationError as exc:
        messages.error(request,'; '.join(exc.messages))
        return redirect('college_001:live_classes')


@role_required('admin','hod','faculty','student')
def recording(request,pk):
    obj=get_object_or_404(LiveClass,pk=pk,offering__college=request.college)
    s.access(obj,request.college_account)
    if not obj.recording_url or obj.status!='completed':
        return HttpResponse('Recording is not available.',status=404)
    s.validate_google_drive_url(obj.recording_url)
    return redirect(obj.recording_url)
