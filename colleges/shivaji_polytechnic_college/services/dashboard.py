from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404
from ..models import Division
from .course_access import visible_offerings, filtered_offerings


def integer(value):
    try:
        return int(value) if value not in ('',None) else None
    except (ValueError,TypeError):
        raise ValidationError('Select a valid record.')


def scope(request):
    base=visible_offerings(request.college_account)
    offerings=filtered_offerings(request.college_account,request.GET)
    division=None
    if request.GET.get('division'):
        division=get_object_or_404(Division,pk=integer(request.GET.get('division')),college=request.college,
            program_class_id__in=base.values('program_class_id'),academic_year_id__in=base.values('academic_year_id'))
        offerings=offerings.filter(program_class_id=division.program_class_id,academic_year_id=division.academic_year_id)
    choices={}
    for field in ('academic_year','semester','program_class','department'):
        choices[field]=list(base.exclude(**{field+'__isnull':True}).values_list(field+'_id',field+'__name').distinct())
    choices['offering']=list(base.values_list('pk','title'))
    choices['division']=list(Division.objects.filter(college=request.college,program_class_id__in=base.values('program_class_id'),academic_year_id__in=base.values('academic_year_id')).values_list('pk','name'))
    if request.college_account.role=='student':
        choices['division']=list(Division.objects.filter(studentprofile__account=request.college_account).values_list('pk','name'))
        if division and not Division.objects.filter(pk=division.pk,studentprofile__account=request.college_account).exists():
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied
    return offerings,division,choices


def context(request,**values):
    labels={'academic_year':'Academic year','semester':'Semester','program_class':'Class','department':'Department','offering':'Course offering','division':'Division'}
    values['filter_fields']=[(key,labels[key],options,request.GET.get(key,'')) for key,options in values.get('choices',{}).items()]
    return dict(college=request.college,account=request.college_account,role=request.college_account.role,**values)
