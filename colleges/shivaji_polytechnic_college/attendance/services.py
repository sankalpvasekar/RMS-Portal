from datetime import datetime
from decimal import Decimal
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.utils import timezone
from config.tenant_context import tenant_atomic
from ..models import CourseOffering, StudentProfile
from ..services.course_access import course_access, student_access, roster, validate_division
from ..gradebook.services import decimal, rounded
from .models import AttendancePolicy, AttendancePolicyAudit, AttendanceSession, AttendanceRecord, AttendanceAudit

STATUSES = ('present','absent','late','excused')
MARKING_STATUSES = ('present', 'absent')


def session_time(session, end=False):
    return timezone.make_aware(datetime.combine(session.date, session.end_time if end else session.start_time))


def session_access(session, actor, *, write=False):
    course_access(session.offering,actor,write=write)
    if write and session.owner_id != actor.pk:
        raise PermissionDenied
    if actor.role == 'student' and not session.records.filter(student__account=actor).exists():
        raise PermissionDenied


@tenant_atomic
def configure_threshold(offering_id, actor, threshold, reason, *, expected_revision=None):
    offering = CourseOffering.objects.select_for_update().get(pk=offering_id)
    course_access(offering,actor,write=True)
    obj = AttendancePolicy.objects.filter(offering=offering).first()
    old = obj.threshold if obj else Decimal(75)
    revision = obj.revision if obj else 0
    value = decimal(threshold)
    if expected_revision is not None and expected_revision != revision:
        raise ValidationError('Attendance policy changed. Reload before saving.')
    if not 0 <= value <= 100 or not reason.strip():
        raise ValidationError('Threshold must be 0-100%; a reason is required.')
    if old == value:
        return obj
    obj,_ = AttendancePolicy.objects.update_or_create(offering=offering,defaults={'threshold':value,'revision':revision+1})
    AttendancePolicyAudit.objects.create(offering=offering,actor=actor,old_threshold=old,new_threshold=value,reason=reason)
    return obj


@tenant_atomic
def create_session(offering_id, actor, *, date, start_time, end_time, topic, division=None):
    offering = CourseOffering.objects.select_for_update().get(pk=offering_id)
    course_access(offering,actor,write=True); validate_division(offering,division)
    session = AttendanceSession(offering=offering,owner=actor,date=date,start_time=start_time,end_time=end_time,topic=topic.strip(),division=division)
    session.full_clean()
    conflicts = AttendanceSession.objects.filter(offering=offering,date=date,start_time__lt=end_time,end_time__gt=start_time).exclude(status='cancelled')
    if division:
        conflicts = conflicts.filter(Q(division=division)|Q(division__isnull=True))
    if conflicts.exists():
        raise ValidationError('A duplicate or overlapping session already exists for this class/division.')
    people = list(roster(offering,division))
    if not people:
        raise ValidationError('This session has no eligible enrolled students.')
    session.save()
    AttendanceRecord.objects.bulk_create([AttendanceRecord(session=session,student=student) for student in people])
    AttendanceAudit.objects.create(session=session,actor=actor,action='created',before={},after={'date':str(date),'start':str(start_time),'end':str(end_time),'topic':topic,'division_id':division.pk if division else None,'student_ids':[p.pk for p in people]},reason='Faculty created class session')
    return session


@tenant_atomic
def mark(session_id, actor, statuses, reason, *, expected_revision=None):
    session = AttendanceSession.objects.select_for_update().select_related('offering').get(pk=session_id)
    session_access(session,actor,write=True)
    if session.status == 'cancelled' or session_time(session) > timezone.now():
        raise ValidationError('Attendance cannot be marked for cancelled or future sessions.')
    if expected_revision is not None and session.revision != expected_revision:
        raise ValidationError('The register changed. Reload before editing.')
    if not reason.strip() or not isinstance(statuses,dict) or not statuses:
        raise ValidationError('Select attendance statuses and provide an audit reason.')
    records = {r.student_id:r for r in session.records.select_for_update()}
    # The register is a roster snapshot. Course withdrawal must not prevent
    # authorized faculty from correcting attendance for a historical session.
    eligible = set(StudentProfile.objects.filter(pk__in=records,account__college=session.offering.college).values_list('pk',flat=True))
    if any(type(sid) is not int or sid not in records or sid not in eligible or value not in STATUSES for sid,value in statuses.items()):
        raise ValidationError('Select enrolled register members and valid attendance statuses.')
    changed = 0
    for sid,value in statuses.items():
        record = records[sid]
        if record.status == value:
            continue
        old = record.status; record.status = value; record.save(update_fields=['status','updated_at'])
        AttendanceAudit.objects.create(session=session,student_id=sid,actor=actor,action='marked' if not old else 'corrected',before={'status':old},after={'status':value},reason=reason)
        changed += 1
    if changed:
        session.revision += 1; session.save(update_fields=['revision'])
    return changed


@tenant_atomic
def transition(session_id, actor, status, reason, *, expected_revision=None):
    session = AttendanceSession.objects.select_for_update().select_related('offering').get(pk=session_id)
    session_access(session,actor,write=True)
    if expected_revision is not None and session.revision != expected_revision:
        raise ValidationError('The register changed. Reload before editing.')
    if status not in ('completed','cancelled') or session.status == 'cancelled' or not reason.strip():
        raise ValidationError('Select a valid session action and provide a reason.')
    if status == 'completed' and (session_time(session,True) > timezone.now() or session.records.filter(status='').exists()):
        raise ValidationError('Complete the register after the session ends and every student is marked.')
    if session.status == status:
        return session
    old = session.status; session.status = status; session.revision += 1; session.save(update_fields=['status','revision'])
    AttendanceAudit.objects.create(session=session,actor=actor,action=status,before={'status':old},after={'status':status},reason=reason)
    return session


def student_summary(offering, actor, student, division=None):
    student_access(offering,actor,student)
    validate_division(offering,division)
    query = AttendanceRecord.objects.filter(session__offering=offering,student=student).exclude(session__status='cancelled').select_related('session')
    if division:
        query = query.filter(session__division=division) | query.filter(session__division__isnull=True)
    records = list(query.order_by('session__date','session__start_time'))
    counted = [r for r in records if r.session.status=='completed']
    counts = {status:sum(r.status==status for r in counted) for status in STATUSES}
    denominator = counts['present']+counts['absent']+counts['late']
    percent = rounded(Decimal(counts['present']+counts['late'])*100/denominator) if denominator else None
    policy = AttendancePolicy.objects.filter(offering=offering).first()
    threshold = policy.threshold if policy else Decimal(75)
    return {'student_id':student.pk,'name':student.account.full_name,'division':student.division.name,**counts,'counted':denominator,'percentage':percent,'threshold':threshold,'shortage':percent is not None and percent < threshold,'unmarked':sum(not r.status for r in records),'open_sessions':sum(r.session.status=='open' for r in records),'records':records}


def summary(offering,actor,division=None):
    course_access(offering,actor); validate_division(offering,division)
    people = roster(offering,division)
    if actor.role=='student':
        people=people.filter(account=actor)
    rows=[student_summary(offering,actor,p,division) for p in people]
    denominator=sum(r['counted'] for r in rows)
    numerator=sum(r['present']+r['late'] for r in rows)
    return {'rows':rows,'students':len(rows),'shortages':sum(r['shortage'] for r in rows),'unmarked':sum(r['unmarked'] for r in rows),'percentage':rounded(Decimal(numerator)*100/denominator) if denominator else None}
