from django import forms
from django.db.models import Q
from ..models import CourseOffering, FacultyCourseAssignment, Unit, Topic
from .models import Assignment


class AssignmentForm(forms.ModelForm):
    reference_urls = forms.CharField(required=False,widget=forms.Textarea(attrs={'rows':3}),label='Reference material links',help_text='One Google Drive link per line.')
    permitted_extensions = forms.CharField(required=False,label='Permitted file types',help_text='Separate with commas, for example: pdf, docx, txt.')
    criteria = forms.CharField(required=False,widget=forms.Textarea(attrs={'rows':4}),label='Evaluation criteria',help_text='Optional. One criterion per line: Analysis | 12. Criterion maxima must total the assignment maximum.')
    class Meta:
        model = Assignment
        exclude = ['college','owner','created_at']
        widgets = {'deadline':forms.DateTimeInput(attrs={'type':'datetime-local'},format='%Y-%m-%dT%H:%M'), 'scheduled_at':forms.DateTimeInput(attrs={'type':'datetime-local'},format='%Y-%m-%dT%H:%M')}
        help_texts = {'instructions_url':'HTTPS Google Drive link; learning materials are never uploaded here.', 'membership_locked':'Locking membership is permanent.'}
    def __init__(self,*args,actor,**kwargs):
        super().__init__(*args,**kwargs)
        assignments = FacultyCourseAssignment.objects.filter(faculty=actor).values('offering_id')
        offerings = CourseOffering.objects.filter(Q(faculty_owner_id=actor.pk)|Q(pk__in=assignments),college=actor.college,is_active=True)
        self.fields['offering'].queryset = offerings
        self.fields['unit'].queryset = Unit.objects.filter(offering__in=offerings,is_active=True)
        self.fields['topic'].queryset = Topic.objects.filter(unit__offering__in=offerings,is_active=True)
        self.instance.college = actor.college; self.instance.owner = actor
        for name,label in (('offering','title'),('unit','title'),('topic','title')):
            self.fields[name].label_from_instance = lambda obj,attr=label: getattr(obj,attr)
        if not self.is_bound:
            self.initial['reference_urls'] = '\n'.join(self.instance.reference_urls or [])
            self.initial['permitted_extensions'] = ', '.join(self.instance.permitted_extensions or [])
            self.initial['criteria'] = '\n'.join(f"{c['name']} | {c['maximum']}" for c in self.instance.criteria or [])
        for name in ('reference_urls','permitted_extensions','criteria'):
            self.fields[name].required = False
    def clean(self):
        data = super().clean()
        for key in ('reference_urls','permitted_extensions','criteria'):
            if data.get(key) is None:
                data[key] = []
        return data

    def clean_reference_urls(self):
        return [line.strip() for line in self.cleaned_data['reference_urls'].splitlines() if line.strip()]

    def clean_permitted_extensions(self):
        return list(dict.fromkeys(value.strip().lower().lstrip('.') for value in self.cleaned_data['permitted_extensions'].split(',') if value.strip()))

    def clean_criteria(self):
        from decimal import Decimal, InvalidOperation
        result = []
        for line in self.cleaned_data['criteria'].splitlines():
            if not line.strip():
                continue
            try:
                name,maximum = line.rsplit('|',1)
                value = Decimal(maximum.strip())
                if not value.is_finite() or value <= 0 or value.as_tuple().exponent < -2:
                    raise ValueError()
                result.append({'name':name.strip(),'maximum':str(value)})
            except (ValueError,InvalidOperation):
                raise forms.ValidationError('Use one criterion per line, for example: Analysis | 12')
        return result
