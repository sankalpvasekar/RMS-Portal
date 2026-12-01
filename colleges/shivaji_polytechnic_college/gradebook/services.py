"""Read published snapshots only. Never write quiz, assignment, or official results."""
import hashlib
import json
from copy import deepcopy
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone
from config.tenant_context import tenant_atomic
from ..models import CourseOffering, Quiz, QuizResult, Assignment, AssignmentResult
from ..services.course_access import course_access, student_access, roster, validate_division
from .models import GradebookPolicy, GradePolicyAudit, GradeCalculationAudit

DEFAULT_CATEGORIES = [
    {'name':'Quizzes', 'weight':'50', 'source':'quiz', 'assessment_ids':[]},
    {'name':'Assignments', 'weight':'50', 'source':'assignment', 'assessment_ids':[]},
]


def decimal(value):
    try:
        number = Decimal(str(value))
        if not number.is_finite() or number.as_tuple().exponent < -2:
            raise ValueError()
        return number
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError('Use a finite number with at most two decimal places.')


def rounded(value):
    return value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def policy(offering):
    obj = GradebookPolicy.objects.filter(offering=offering).first()
    return (deepcopy(obj.categories), obj.revision) if obj else (deepcopy(DEFAULT_CATEGORIES), 0)


def validate_categories(offering, categories):
    if not isinstance(categories, list) or not 2 <= len(categories) <= 30:
        raise ValidationError('Configure 2-30 categories, including remaining quizzes and assignments.')
    result, names, used, defaults = [], set(), {'quiz':set(), 'assignment':set()}, set()
    for row in categories:
        try:
            name, source, ids = row['name'].strip(), row['source'], row.get('assessment_ids', [])
            weight = decimal(row['weight'])
            if not name or len(name) > 100 or name.casefold() in names or source not in used or not 0 <= weight <= 100:
                raise ValueError()
            if not isinstance(ids,list) or any(type(i) is not int or i <= 0 for i in ids) or len(ids) != len(set(ids)):
                raise ValueError()
            if not ids:
                if source in defaults:
                    raise ValueError()
                defaults.add(source)
            elif used[source].intersection(ids):
                raise ValueError()
            model, field = (Quiz,'course_offering') if source == 'quiz' else (Assignment,'offering')
            if ids and model.objects.filter(pk__in=ids, **{field:offering}, college=offering.college).count() != len(ids):
                raise ValueError()
            names.add(name.casefold()); used[source].update(ids)
            result.append({'name':name,'source':source,'weight':str(weight),'assessment_ids':sorted(ids)})
        except (KeyError, AttributeError, TypeError, ValueError):
            raise ValidationError('Category names must be unique; sources and assessment selections must belong to this course without overlap.')
    if defaults != {'quiz','assignment'} or sum(Decimal(c['weight']) for c in result) != 100:
        raise ValidationError('Weights must total 100%. Include one remaining-assessments category for each source.')
    return result


@tenant_atomic
def configure(offering_id, actor, categories, reason, *, expected_revision=None):
    offering = CourseOffering.objects.select_for_update().get(pk=offering_id)
    course_access(offering,actor,write=True)
    before, revision = policy(offering)
    if expected_revision is not None and expected_revision != revision:
        raise ValidationError('Configuration changed. Reload before saving.')
    if not reason.strip():
        raise ValidationError('A reason is required for category changes.')
    categories = validate_categories(offering,categories)
    if before == categories:
        return GradebookPolicy.objects.filter(offering=offering).first()
    obj,_ = GradebookPolicy.objects.update_or_create(offering=offering,defaults={'categories':categories,'revision':revision+1})
    GradePolicyAudit.objects.create(offering=offering,actor=actor,before=before,after=categories,reason=reason.strip(),revision=obj.revision)
    return obj


def assessment_rows(offering, student, actor):
    now = timezone.now()
    quizzes = Quiz.objects.filter(course_offering=offering,college=offering.college).filter(
        Q(status='published') | Q(status='scheduled',starts_at__lte=now) | Q(status='archived') | Q(published_results__student=student)).distinct()
    # Assignment results have a reverse relation; archived tasks remain in the history.
    assignments = Assignment.objects.filter(offering=offering,college=offering.college).filter(
        Q(status='published') | Q(status='scheduled',scheduled_at__lte=now) | Q(status='archived') | Q(results__student=student)).distinct()
    quiz_results = {r.quiz_id:r for r in QuizResult.objects.filter(quiz__course_offering=offering,quiz__college=offering.college,student=student).select_related('attempt')}
    assignment_results = {r.assignment_id:r for r in AssignmentResult.objects.filter(assignment__offering=offering,assignment__college=offering.college,student=student).select_related('publication')}
    rows = []
    for kind, assessments, results in (('quiz',quizzes,quiz_results),('assignment',assignments,assignment_results)):
        for assessment in assessments:
            result = results.get(assessment.pk)
            restricted = kind == 'quiz' and actor.role == 'student' and assessment.review_visibility == 'hidden'
            if restricted:
                result = None
            earned = result.earned_points if kind == 'quiz' and result else result.marks if result else None
            possible = result.possible_points if kind == 'quiz' and result else result.maximum_marks if result else None
            percent, published_at = None, None
            if result:
                if possible <= 0 or not 0 <= earned <= possible:
                    raise ValidationError('A published result has invalid marks; review its source audit.')
                percent = earned * 100 / possible
                published_at = result.published_at if kind == 'quiz' else result.publication.created_at
            if kind == 'quiz':
                submitted = assessment.attempts.filter(student=student,state__in=['submitted','expired']).exists()
                deadline = assessment.closing_time_for(student)
            else:
                from ..assignments.services import effective_deadline
                submitted = assessment.submissions.filter(Q(student=student)|Q(group__memberships__student=student),versions__isnull=False).exists()
                deadline = effective_deadline(assessment,student)
            rows.append({'source':kind,'assessment_id':assessment.pk,'title':assessment.title,'result_id':result.pk if result else None,'earned':str(earned) if earned is not None else None,'maximum':str(possible) if possible is not None else None,'percentage':str(rounded(percent)) if percent is not None else None,'raw_percentage':percent,'published_at':published_at,'score_mode':assessment.score_mode if kind == 'quiz' else '', 'feedback':result.feedback if result and kind == 'assignment' else '', 'status':'Score visibility restricted' if restricted else 'Published' if result else 'Missing submission' if not submitted and deadline <= now else 'Awaiting published result','missing':not restricted and not result and not submitted and deadline <= now})
    return rows


def category_for(row, categories):
    for index,category in enumerate(categories):
        if category['source'] == row['source'] and row['assessment_id'] in category['assessment_ids']:
            return index
    return next(i for i,c in enumerate(categories) if c['source']==row['source'] and not c['assessment_ids'])


def weighted(rows, categories):
    breakdown, weighted_total, coverage = [], Decimal(0), Decimal(0)
    for index,category in enumerate(categories):
        values = [r['raw_percentage'] for r in rows if r['raw_percentage'] is not None and category_for(r,categories)==index]
        average = sum(values)/len(values) if values else None
        weight = Decimal(category['weight'])
        if average is not None:
            weighted_total += average*weight
            coverage += weight
        breakdown.append(dict(category, percentage=str(rounded(average)) if average is not None else None,published_count=len(values)))
    return (str(rounded(weighted_total/coverage)) if coverage else None), str(coverage), breakdown


def calculate(offering, actor, student):
    student_access(offering,actor,student)
    categories, revision = policy(offering)
    rows = assessment_rows(offering,student,actor)
    percentage, coverage, breakdown = weighted(rows,categories)
    trend = []
    published = sorted((r for r in rows if r['published_at']),key=lambda r:(r['published_at'],r['source'],r['assessment_id']))
    for index,row in enumerate(published):
        score,_,_ = weighted(published[:index+1],categories)
        trend.append({'date':row['published_at'].isoformat(),'label':row['title'],'percentage':score})
    for row in rows:
        row['category'] = categories[category_for(row,categories)]['name']
        row['published_at'] = row['published_at'].isoformat() if row['published_at'] else None
        del row['raw_percentage']
    return {'student_id':student.pk,'name':student.account.full_name,'division':student.division.name,'revision':revision,'percentage':percentage,'coverage':coverage,'categories':breakdown,'assessments':rows,'trend':trend,'missing':sum(r['missing'] for r in rows),'pending':sum(r['result_id'] is None and r['status'] != 'Score visibility restricted' for r in rows),'published':len(published)}


def summary(offering, actor, division=None):
    course_access(offering,actor)
    validate_division(offering,division)
    people = roster(offering,division)
    if actor.role == 'student':
        people = people.filter(account=actor)
    rows = [calculate(offering,actor,student) for student in people]
    values = [Decimal(r['percentage']) for r in rows if r['percentage'] is not None]
    distribution = [{'label':label,'count':sum(low <= x < high for x in values)} for label,low,high in [('0-39',0,40),('40-59',40,60),('60-79',60,80),('80-100',80,101)]]
    return {'rows':rows,'students':len(rows),'average':str(rounded(sum(values)/len(values))) if values else None,'missing':sum(r['missing'] for r in rows),'pending':sum(r['pending'] for r in rows),'distribution':distribution}


@tenant_atomic
def recalculate(offering_id, actor):
    offering = CourseOffering.objects.select_for_update().get(pk=offering_id)
    course_access(offering,actor,write=True)
    created = 0
    for student in roster(offering):
        snapshot = calculate(offering,actor,student)
        fingerprint = hashlib.sha256(json.dumps(snapshot,sort_keys=True).encode()).hexdigest()
        _,new = GradeCalculationAudit.objects.get_or_create(offering=offering,student=student,fingerprint=fingerprint,defaults={'actor':actor,'snapshot':snapshot})
        created += new
    return created
