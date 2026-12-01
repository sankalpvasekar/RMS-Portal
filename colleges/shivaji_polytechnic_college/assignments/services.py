import hashlib
import io
import re
import zipfile
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from pathlib import Path
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q, Max
from django.utils import timezone
from config.tenant_context import get_current_college_id, get_current_database_alias, tenant_atomic
from ..models import CollegeAccount, CourseEnrollment, StudentProfile, CourseOffering, FacultyCourseAssignment
from .models import *

def check_account(account):
    if (not account.is_active or account.college.college_id != get_current_college_id()
            or not account.college.is_active or account._state.db != get_current_database_alias()):
        raise PermissionDenied


def faculty_access(assignment, actor):
    check_account(actor)
    assigned = assignment.offering.faculty_owner_id == actor.id or FacultyCourseAssignment.objects.filter(offering=assignment.offering,faculty=actor).exists()
    if actor.role != 'faculty' or actor.college_id != assignment.college_id or assignment.offering.college_id != assignment.college_id or assignment.owner_id != actor.id or not assigned:
        raise PermissionDenied


def enrolled(assignment, student):
    check_account(student.account)
    if student.account.role != 'student' or student.account.college_id != assignment.college_id or assignment.offering.college_id != assignment.college_id or not CourseEnrollment.objects.filter(Q(student_profile=student)|Q(student_profile__isnull=True,student_id=student.account_id),offering=assignment.offering,is_active=True).exists():
        raise PermissionDenied


def students(assignment):
    enrollments = CourseEnrollment.objects.filter(offering=assignment.offering,is_active=True)
    return StudentProfile.objects.filter(Q(pk__in=enrollments.values('student_profile_id'))|Q(account_id__in=enrollments.filter(student_profile__isnull=True).values('student_id')),account__college=assignment.college,account__is_active=True,account__role='student').distinct()


def student_access(assignment, student):
    enrolled(assignment,student)
    history = assignment.status == 'archived' and assignment.offering.is_available() and AssignmentVersion.objects.filter(submission__assignment=assignment).filter(Q(submission__student=student)|Q(submission__group__memberships__student=student)).exists()
    if not assignment.available() and not history:
        raise PermissionDenied


def effective_deadline(assignment, student):
    latest = assignment.extensions.filter(Q(division__isnull=True)|Q(division_id=student.division_id)).aggregate(value=Max('deadline'))['value']
    return max(assignment.deadline,latest) if latest else assignment.deadline


@tenant_atomic
def save_assignment(assignment, actor):
    faculty_access(assignment,actor)
    if assignment.pk:
        old = Assignment.objects.select_for_update().get(pk=assignment.pk)
        faculty_access(old,actor)
        if old.submissions.filter(versions__isnull=False).exists():
            immutable = ['offering_id','unit_id','topic_id','maximum_marks','group_mode','individual_grading','criteria','completion_rule','discussion_mode','resubmission_limit','min_group_size','max_group_size']
            if any(getattr(old,k) != getattr(assignment,k) for k in immutable):
                raise ValidationError('Submitted work locks assessment configuration.')
        if old.deadline != assignment.deadline:
            raise ValidationError('Use the audited deadline extension action.')
        if old.membership_locked and not assignment.membership_locked:
            raise ValidationError('Membership locking cannot be reversed.')
    assignment.full_clean()
    assignment.save()
    return assignment


@tenant_atomic
def create_group(assignment_id, actor, name):
    a = Assignment.objects.select_for_update().get(pk=assignment_id)
    faculty_access(a,actor)
    if a.group_mode == 'individual' or a.membership_locked:
        raise ValidationError('Groups cannot be created now.')
    g = AssignmentGroup(assignment=a,name=name.strip()); g.full_clean(); g.save()
    return g


@tenant_atomic
def change_membership(group_id, student, actor, *, leave=False):
    group = AssignmentGroup.objects.select_related('assignment').get(pk=group_id)
    a = Assignment.objects.select_for_update().get(pk=group.assignment_id)
    enrolled(a,student)
    if actor.role == 'faculty':
        faculty_access(a,actor)
    else:
        student_access(a,student)
        if actor.pk != student.account_id or a.group_mode != 'self':
            raise PermissionDenied
    if a.group_mode == 'individual' or a.membership_locked or timezone.now() >= effective_deadline(a,student) or a.submissions.filter(versions__isnull=False).exists():
        raise ValidationError('Membership is locked.')
    if leave:
        AssignmentMembership.objects.filter(assignment=a,group=group,student=student).delete()
        return
    if AssignmentMembership.objects.filter(assignment=a,student=student).exists():
        raise ValidationError('A student may join only one group.')
    if group.memberships.count() >= a.max_group_size:
        raise ValidationError('Group is full.')
    AssignmentMembership.objects.create(assignment=a,group=group,student=student)


def submission_members(submission):
    if submission.student_id:
        return [submission.student_id]
    return list(submission.group.memberships.order_by('student_id').values_list('student_id',flat=True))


def _writable(assignment, student, now):
    student_access(assignment,student)
    if not assignment.available():
        raise ValidationError('This assignment is closed.')
    deadline = effective_deadline(assignment,student)
    group = None
    if assignment.group_mode != 'individual':
        membership = AssignmentMembership.objects.select_related('group').filter(assignment=assignment,student=student).first()
        if not membership:
            raise ValidationError('Join an assignment group first.')
        group = membership.group
        members = list(group.memberships.select_related('student'))
        if not assignment.min_group_size <= len(members) <= assignment.max_group_size:
            raise ValidationError('Group does not satisfy the configured size.')
        for member in members:
            enrolled(assignment,member.student)
        deadline = min(effective_deadline(assignment,m.student) for m in members)
    if now >= deadline:
        raise ValidationError('The assignment deadline has passed.')
    submission,_ = AssignmentSubmission.objects.get_or_create(assignment=assignment,student=None if group else student,group=group)
    members = submission_members(submission)
    if AssignmentResult.objects.filter(assignment=assignment,student_id__in=members).exists():
        raise ValidationError('Published results prevent further submission.')
    latest = submission.versions.first()
    if latest:
        count = latest.number
        if assignment.resubmission_limit != -1 and count > assignment.resubmission_limit:
            raise ValidationError('Resubmission limit reached.')
        if not submission.grants.filter(for_version=count+1).exists():
            raise ValidationError('Faculty authorization is required for each resubmission.')
    return submission


@tenant_atomic
def save_draft(assignment_id, student, text, *, now=None):
    a = Assignment.objects.select_for_update().get(pk=assignment_id)
    submission = _writable(a,student,now or timezone.now())
    validate_text(a,text)
    submission.draft_text = text; submission.save()
    return submission


def validate_text(a,text):
    if not isinstance(text,str) or len(text) > 200000:
        raise ValidationError('Text must contain at most 200,000 characters.')
    if a.submission_type == 'file' and text.strip():
        raise ValidationError('This assignment accepts files only.')


def inspect_file(a, upload):
    ext = Path(upload.name).suffix.lower().lstrip('.')
    if ext not in a.permitted_extensions or not upload.size or upload.size > a.max_file_bytes:
        raise ValidationError('File type or size is not permitted.')
    data = upload.read(a.max_file_bytes+1); upload.seek(0)
    if len(data) != upload.size or len(data) > a.max_file_bytes:
        raise ValidationError('Invalid file size.')
    text = ''
    try:
        if ext == 'pdf':
            if not data.startswith(b'%PDF-'):
                raise ValueError()
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted or len(reader.pages) > 500:
                raise ValueError()
            text = '\n'.join(page.extract_text() or '' for page in reader.pages)
        elif ext in ('docx','xlsx','pptx','zip'):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if sum(i.file_size for i in z.infolist()) > 52428800 or len(z.infolist()) > 5000:
                    raise ValueError()
                for i in z.infolist():
                    if i.filename.lower().endswith(('.exe','.js','.vbs','.bat','.cmd','.ps1','vbaproject.bin')):
                        raise ValueError()
                if ext != 'zip' and '[Content_Types].xml' not in z.namelist():
                    raise ValueError()
            if ext == 'docx':
                from docx import Document
                doc = Document(io.BytesIO(data))
                text = '\n'.join([p.text for p in doc.paragraphs]+[c.text for t in doc.tables for r in t.rows for c in r.cells])
        elif ext in ('txt','csv'):
            text = data.decode('utf-8')
            if '\x00' in text:
                raise ValueError()
        elif ext == 'png' and not data.startswith(b'\x89PNG\r\n\x1a\n'):
            raise ValueError()
        elif ext in ('jpg','jpeg') and not data.startswith(b'\xff\xd8\xff'):
            raise ValueError()
    except Exception as exc:
        raise ValidationError('File content is invalid, encrypted, or cannot be safely extracted.') from exc
    if len(text) > 1000000:
        raise ValidationError('Extracted document is too large.')
    return text,hashlib.sha256(data).hexdigest()


@tenant_atomic
def submit(assignment_id, student, text, uploads=(), *, confirmed=False, now=None):
    if not confirmed:
        raise ValidationError('Confirm final submission.')
    a = Assignment.objects.select_for_update().get(pk=assignment_id)
    submission = _writable(a,student,now or timezone.now())
    validate_text(a,text)
    uploads = list(uploads)
    if a.submission_type in ('text','both') and not text.strip():
        raise ValidationError('Online text is required.')
    if a.submission_type == 'text' and uploads:
        raise ValidationError('Files are not permitted.')
    if a.submission_type in ('file','both') and not uploads:
        raise ValidationError('At least one file is required.')
    if len(uploads) > a.max_files:
        raise ValidationError('Too many files.')
    checked = [inspect_file(a,f) for f in uploads]
    latest = submission.versions.first()
    members = submission_members(submission)
    version = AssignmentVersion.objects.create(submission=submission,number=latest.number+1 if latest else 1,text=text,extracted_text='\n'.join([text]+[x[0] for x in checked]),submitted_by=student.account,member_ids=members)
    stored = []
    try:
        for upload,(_,digest) in zip(uploads,checked):
            record = AssignmentFile(version=version,original_name=Path(upload.name).name[:255],size=upload.size,sha256=digest)
            record.file.save(upload.name,upload,save=False)
            stored.append((record.file.storage,record.file.name)); record.save()
    except Exception:
        for storage,name in stored:
            storage.delete(name)
        raise
    submission.draft_text = ''; submission.save()
    if submission.group_id:
        a.membership_locked = True; a.save(update_fields=['membership_locked'])
    if a.completion_rule == 'submission':
        for sid in members:
            AssignmentCompletion.objects.get_or_create(assignment=a,student_id=sid)
    return version


@tenant_atomic
def authorize_resubmission(submission_id, actor, reason):
    sub = AssignmentSubmission.objects.select_related('assignment').get(pk=submission_id)
    a = Assignment.objects.select_for_update().get(pk=sub.assignment_id)
    faculty_access(a,actor)
    latest = sub.versions.first()
    if not reason.strip() or not latest or AssignmentResult.objects.filter(assignment=a,student_id__in=submission_members(sub)).exists():
        raise ValidationError('A reason and unpublished submission are required.')
    if a.resubmission_limit != -1 and latest.number > a.resubmission_limit:
        raise ValidationError('Resubmission limit reached.')
    if any(timezone.now() >= effective_deadline(a,s) for s in StudentProfile.objects.filter(pk__in=submission_members(sub))):
        raise ValidationError('Extend the deadline before authorizing resubmission.')
    grant,_ = AssignmentResubmission.objects.get_or_create(submission=sub,for_version=latest.number+1,defaults={'reason':reason,'actor':actor})
    return grant


@tenant_atomic
def extend_deadline(assignment_id, actor, deadline, reason, division=None):
    a = Assignment.objects.select_for_update().get(pk=assignment_id); faculty_access(a,actor)
    if division and (division.college_id != a.college_id or (a.offering.program_class_id and division.program_class_id != a.offering.program_class_id) or (a.offering.academic_year_id and division.academic_year_id != a.offering.academic_year_id)):
        raise PermissionDenied
    targets = students(a)
    if division:
        targets = targets.filter(division=division)
    previous = max([a.deadline]+[effective_deadline(a,s) for s in targets])
    if not reason.strip() or deadline <= previous or deadline <= timezone.now():
        raise ValidationError('Provide a reason and a later, future deadline.')
    event = AssignmentExtension.objects.create(assignment=a,division=division,deadline=deadline,previous_deadline=previous,reason=reason,actor=actor)
    for s in targets:
        AssignmentNotification.objects.get_or_create(assignment=a,student=s,event_key=f'extension:{event.pk}',defaults={'message':f'Deadline extended: {a.title}. {reason}'[:300]})
    return event


def _decimal(value):
    try:
        value = Decimal(str(value))
        if not value.is_finite() or value.as_tuple().exponent < -2:
            raise ValueError()
        return value
    except (ValueError,InvalidOperation,TypeError):
        raise ValidationError('Enter finite marks with at most two decimal places.')


@tenant_atomic
def evaluate(version_id, actor, *, marks=None, criteria_marks=None, feedback='', student_id=None):
    v = AssignmentVersion.objects.select_related('submission__assignment').get(pk=version_id)
    a = Assignment.objects.select_for_update().get(pk=v.submission.assignment_id); faculty_access(a,actor)
    if v.submission.versions.first().pk != v.pk:
        raise ValidationError('Only the latest version can be evaluated.')
    ids = v.member_ids
    if a.individual_grading:
        if student_id not in ids:
            raise ValidationError('Select a member of this submission.')
        ids = [student_id]
    if AssignmentResult.objects.filter(assignment=a,student_id__in=ids).exists():
        raise ValidationError('Published marks and feedback are permanently locked.')
    criteria_marks = criteria_marks or {}
    if a.criteria:
        expected = {c['name']:_decimal(c['maximum']) for c in a.criteria}
        if set(criteria_marks) != set(expected):
            raise ValidationError('Evaluate every criterion.')
        values = {k:_decimal(v) for k,v in criteria_marks.items()}
        if any(v < 0 or v > expected[k] for k,v in values.items()):
            raise ValidationError('Criterion marks exceed their limits.')
        marks = sum(values.values())
        criteria_marks = {k:str(v) for k,v in values.items()}
    else:
        marks = _decimal(marks)
    if not 0 <= marks <= a.maximum_marks or not feedback.strip():
        raise ValidationError('Valid marks and written feedback are required.')
    for sid in ids:
        AssignmentEvaluation.objects.update_or_create(version=v,student_id=sid,defaults={'marks':marks,'criteria_marks':criteria_marks,'feedback':feedback,'evaluator':actor})


def publication_preview(a, actor, student_id=None):
    faculty_access(a,actor)
    targets = []
    for sub in a.submissions.all():
        v = sub.versions.first()
        if v:
            for sid in v.member_ids:
                if student_id and sid != student_id:
                    continue
                if a.results.filter(student_id=sid).exists():
                    continue
                evaluation = v.evaluations.filter(student_id=sid).first()
                targets.append({'student_id':sid,'version':v,'evaluation':evaluation})
    if student_id and not a.individual_grading:
        for row in list(targets):
            for sid in row['version'].member_ids:
                if not any(r['student_id']==sid for r in targets) and not a.results.filter(student_id=sid).exists():
                    targets.append({'student_id':sid,'version':row['version'],'evaluation':row['version'].evaluations.filter(student_id=sid).first()})
    return targets


def publication_snapshot(rows):
    return [{'student':r['student_id'],'version':r['version'].pk,'evaluation':r['evaluation'].pk if r['evaluation'] else None,'marks':str(r['evaluation'].marks) if r['evaluation'] else None,'feedback':r['evaluation'].feedback if r['evaluation'] else None,'criteria':r['evaluation'].criteria_marks if r['evaluation'] else None} for r in rows]


@tenant_atomic
def publish(assignment_id, actor, *, student_id=None, confirmation='', expected_preview=None):
    a = Assignment.objects.select_for_update().get(pk=assignment_id)
    targets = publication_preview(a,actor,student_id)
    if expected_preview is not None and expected_preview != publication_snapshot(targets):
        raise ValidationError('Results changed since preview. Review them again.')
    if confirmation != 'PUBLISH' or not targets or any(r['evaluation'] is None for r in targets):
        raise ValidationError('Confirm PUBLISH after fully evaluating every selected latest submission.')
    event = AssignmentPublication.objects.create(assignment=a,actor=actor,student_ids=[r['student_id'] for r in targets],scope='individual' if student_id else 'all')
    for row in targets:
        ev = row['evaluation']
        if ev.marks < 0 or ev.marks > a.maximum_marks:
            raise ValidationError('Invalid evaluation marks.')
        AssignmentResult.objects.create(assignment=a,student_id=row['student_id'],version=row['version'],marks=ev.marks,maximum_marks=a.maximum_marks,feedback=ev.feedback,criteria_marks=ev.criteria_marks,publication=event)
        if a.completion_rule == 'result':
            AssignmentCompletion.objects.get_or_create(assignment=a,student_id=row['student_id'])
        AssignmentNotification.objects.get_or_create(assignment=a,student_id=row['student_id'],event_key='result',defaults={'message':f'Marks and feedback published: {a.title}'})
    return event


def similarity(version, actor):
    a = version.submission.assignment; faculty_access(a,actor)
    text = re.sub(r'\s+',' ',version.extracted_text.casefold()).strip()[:100000]
    matches = []
    if not text:
        return matches
    for sub in a.submissions.exclude(pk=version.submission_id):
        other = sub.versions.first()
        if not other or not other.extracted_text.strip():
            continue
        candidate = re.sub(r'\s+',' ',other.extracted_text.casefold()).strip()[:100000]
        matcher = SequenceMatcher(None,text,candidate,autojunk=True)
        blocks = [text[b.a:b.a+b.size] for b in matcher.get_matching_blocks() if b.size >= 12]
        matches.append({'version_id':other.pk,'percentage':round(matcher.ratio()*100,2),'matching_text':blocks[:30]})
    return sorted(matches,key=lambda x:x['percentage'],reverse=True)


def discussion_messages(a, actor):
    check_account(actor)
    if actor.role == 'faculty':
        faculty_access(a,actor)
    else:
        student = StudentProfile.objects.get(account=actor); student_access(a,student)
    qs = AssignmentDiscussion.objects.filter(assignment=a).select_related('author','private_student__account').order_by('created_at')
    if a.discussion_mode == 'disabled':
        return qs.none()
    if a.discussion_mode == 'class':
        return qs.filter(private_student__isnull=True)
    if actor.role == 'student':
        return qs.filter(private_student=student)
    return qs.filter(private_student__isnull=False)


def post_message(a, actor, message, private_student=None):
    discussion_messages(a,actor)
    if a.discussion_mode == 'disabled' or not message.strip() or len(message) > 10000:
        raise ValidationError('Discussion is disabled or message is invalid.')
    if a.discussion_mode == 'private':
        if actor.role == 'student':
            private_student = StudentProfile.objects.get(account=actor)
        if not private_student:
            raise ValidationError('Select the student for this private reply.')
        enrolled(a,private_student)
    else:
        private_student = None
    return AssignmentDiscussion.objects.create(assignment=a,author=actor,private_student=private_student,message=message)


def send_reminders(now=None):
    now = now or timezone.now(); count = 0
    for a in Assignment.objects.filter(status__in=['published','scheduled']):
        if not a.available():
            continue
        for s in students(a):
            if AssignmentVersion.objects.filter(submission__assignment=a).filter(Q(submission__student=s)|Q(submission__group__memberships__student=s)).exists():
                continue
            deadline = effective_deadline(a,s); seconds = (deadline-now).total_seconds()
            for hours in (24,1):
                if 0 < seconds <= hours*3600:
                    _,created = AssignmentNotification.objects.get_or_create(assignment=a,student=s,event_key=f'reminder:{hours}:{deadline.isoformat()}',defaults={'message':f'{a.title}: deadline in less than {hours} hour(s).'})
                    count += created
    return count


def analytics(a,actor,division_id=None):
    faculty_access(a,actor)
    roster = students(a)
    if division_id:
        roster = roster.filter(division_id=division_id)
    rows = []
    for s in roster.select_related('account','division'):
        sub = a.submissions.filter(Q(student=s)|Q(group__memberships__student=s)).distinct().first()
        v = sub.versions.first() if sub else None
        result = a.results.filter(student=s).first()
        ev = v.evaluations.filter(student=s).first() if v else None
        rows.append({'student':s,'name':s.account.full_name,'division':s.division.name,'group':sub.group.name if sub and sub.group else '', 'version':v,'evaluation':ev,'result':result,'marks':result.marks if result else None,'status':'Published' if result else 'Evaluated' if ev else 'Pending evaluation' if v else 'Pending submission'})
    group_stats = {}
    division_stats = {}
    for row in rows:
        for key,container in ((row['group'],group_stats),(row['division'],division_stats)):
            if not key:
                continue
            bucket = container.setdefault(key,{'name':key,'students':0,'submitted':0,'published':0,'marks':[]})
            bucket['students'] += 1; bucket['submitted'] += bool(row['version']); bucket['published'] += bool(row['result'])
            if row['marks'] is not None:
                bucket['marks'].append(row['marks'])
    for container in (group_stats,division_stats):
        for bucket in container.values():
            bucket['average'] = round(sum(bucket['marks'])/len(bucket['marks']),2) if bucket['marks'] else None
    return {'groups':list(group_stats.values()),'divisions':list(division_stats.values()),'rows':rows,'total':len(rows),'submitted':sum(bool(r['version']) for r in rows),'pending_submission':sum(not r['version'] for r in rows),'pending_evaluation':sum(r['status']=='Pending evaluation' for r in rows),'published':sum(bool(r['result']) for r in rows)}
