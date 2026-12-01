from django import forms
from ..models import Division


class SessionForm(forms.Form):
    date=forms.DateField(widget=forms.DateInput(attrs={'type':'date'}))
    start_time=forms.TimeField(widget=forms.TimeInput(attrs={'type':'time'}))
    end_time=forms.TimeField(widget=forms.TimeInput(attrs={'type':'time'}))
    topic=forms.CharField(max_length=200)
    division=forms.ModelChoiceField(queryset=Division.objects.none(),required=False,empty_label='Entire class')

    def __init__(self,*args,offering,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['division'].queryset=Division.objects.filter(college=offering.college,program_class_id=offering.program_class_id,academic_year_id=offering.academic_year_id,is_active=True)
