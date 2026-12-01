from datetime import timedelta
from urllib.parse import urlparse
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.utils import timezone
from config.tenant_context import tenant_atomic
from ..models import CourseOffering, StudentProfile, validate_google_drive_url
from ..services.course_access import course_access, roster, validate_division
from .models import LiveClass, LiveClassAudit, LiveClassVisit, LiveClassNotification


def validate_meeting_url(value):
    try:
        parsed = urlparse(value)
        host = (parsed.hostname or '').lower()
        valid = (host=='meet.google.com' and len(parsed.path.strip('/'))>2) or (host in {'teams.microsoft.com','teams.live.com','teams.cloud.microsoft'} and parsed.path.startswith(('/l/meetup-join/','/meet/'))) or ((host=='zoom.us' or host.endswith('.zoom.us')) and parsed.path.startswith(('/j/','/my/')))
        if parsed.scheme!='https' or parsed.username or parsed.password or parsed.port not in (None,443) or not valid:
            raise ValueError()
    except ValueError:
        raise ValidationError('Use an HTTPS Google Meet, Microsoft Teams, or Zoom meeting link.')


def snapshot(obj):
    return {'title':obj.title,'topic':obj.topic,'division_id':obj.division_id,'starts_at':obj.starts_at.isoformat(),'ends_at':obj.ends_at.isoformat(),'meeting_url':obj.meeting_url,'announcement':obj.announcement,'recording_url':obj.recording_url,'status':obj.status,'revision':obj.revision}


def audience(obj):
    return roster(obj.offering,obj.division)


def access(obj,actor,*,write=False):
    course_access(obj.offering,actor,write=write)
    if write and obj.owner_id!=actor.pk:
        raise PermissionDenied
    if actor.role=='student' and not audience(obj).filter(account=actor).exists():
        raise PermissionDenied


@tenant_atomic
def save_live_class(obj,actor,reason,*,expected_revision=None):
    offering = CourseOffering.objects.select_for_update().get(pk=obj.offering_id)
    course_access(offering,actor,write=True); validate_division(offering,obj.division)
    if not reason.strip():
        raise ValidationError('A schedule change reason is required.')
    before = {}
    if obj.pk:
        old = LiveClass.objects.select_for_update().get(pk=obj.pk)
        access(old,actor,write=True)
        if old.offering_id != obj.offering_id or old.owner_id != obj.owner_id:
            raise PermissionDenied
        if expected_revision is not None and old.revision != expected_revision:
            raise ValidationError('The schedule changed. Reload before saving.')
        if old.status in ('completed','cancelled') and (obj.status != old.status or obj.starts_at != old.starts_at or obj.ends_at != old.ends_at or obj.division_id != old.division_id):
            raise ValidationError('Completed/cancelled sessions cannot be rescheduled or reopened.')
        before=snapshot(old); obj.revision=old.revision+1
    else:
        obj.owner=actor
        if obj.status!='scheduled' or obj.starts_at<=timezone.now():
            raise ValidationError('Create a future scheduled live class.')
    if obj.status=='completed' and obj.ends_at>timezone.now():
        raise ValidationError('The live class has not ended.')
    if obj.status=='scheduled' and obj.ends_at<=timezone.now():
        raise ValidationError('Use completion or cancellation for a session that has ended.')
    validate_meeting_url(obj.meeting_url)
    if obj.recording_url:
        validate_google_drive_url(obj.recording_url)
    obj.full_clean()
    conflicts=LiveClass.objects.filter(offering=offering,status='scheduled',starts_at__lt=obj.ends_at,ends_at__gt=obj.starts_at).exclude(pk=obj.pk)
    if obj.division_id:
        conflicts=conflicts.filter(Q(division_id=obj.division_id)|Q(division__isnull=True))
    if obj.status=='scheduled' and conflicts.exists():
        raise ValidationError('This class/division already has an overlapping live class.')
    obj.save()
    LiveClassAudit.objects.create(live_class=obj,actor=actor,before=before,after=snapshot(obj),reason=reason)
    for student in audience(obj):
        LiveClassNotification.objects.create(live_class=obj,student=student,event_key=f'schedule:{obj.revision}',message=f'{obj.title}: {obj.get_status_display()}. {obj.announcement}'[:300])
    return obj


@tenant_atomic
def join(obj_id,actor):
    obj=LiveClass.objects.select_for_update().select_related('offering').get(pk=obj_id)
    access(obj,actor)
    now=timezone.now()
    if obj.status!='scheduled' or now<obj.starts_at-timedelta(minutes=15) or now>=obj.ends_at:
        raise ValidationError('Meeting access opens 15 minutes before the scheduled start and closes at the end.')
    validate_meeting_url(obj.meeting_url)
    if actor.role=='student':
        student=StudentProfile.objects.get(account=actor)
        LiveClassVisit.objects.get_or_create(live_class=obj,student=student)
    return obj.meeting_url


def send_reminders(now=None):
    now=now or timezone.now(); count=0
    for obj in LiveClass.objects.filter(status='scheduled',starts_at__gt=now,starts_at__lte=now+timedelta(hours=24)).select_related('offering','division'):
        if not obj.offering.is_available():
            continue
        seconds=(obj.starts_at-now).total_seconds()
        for hours in (24,1):
            if seconds<=hours*3600:
                for student in audience(obj):
                    _,created=LiveClassNotification.objects.get_or_create(live_class=obj,student=student,event_key=f'reminder:{obj.revision}:{hours}',defaults={'message':f'{obj.title} starts in less than {hours} hour(s).'})
                    count+=created
    return count
