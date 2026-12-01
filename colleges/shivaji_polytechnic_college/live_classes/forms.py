from django import forms
from ..models import Division
from .models import LiveClass


class LiveClassForm(forms.ModelForm):
    reason=forms.CharField(widget=forms.Textarea(attrs={'rows':2}),help_text='Required for the schedule audit.')
    revision=forms.IntegerField(widget=forms.HiddenInput,min_value=0,initial=0)

    class Meta:
        model=LiveClass
        exclude=['offering','owner','created_at','revision']
        widgets={'starts_at':forms.DateTimeInput(attrs={'type':'datetime-local'},format='%Y-%m-%dT%H:%M'),'ends_at':forms.DateTimeInput(attrs={'type':'datetime-local'},format='%Y-%m-%dT%H:%M'),'announcement':forms.Textarea(attrs={'rows':3})}
        help_texts={'meeting_url':'HTTPS Google Meet, Microsoft Teams, or Zoom meeting link.','recording_url':'Optional Google Drive recording link.'}

    def __init__(self,*args,offering,actor,**kwargs):
        super().__init__(*args,**kwargs)
        self.instance.offering=offering
        if not self.instance.pk:
            self.instance.owner=actor
        self.initial['revision']=self.instance.revision if self.instance.pk else 0
        self.fields['division'].queryset=Division.objects.filter(college=offering.college,program_class_id=offering.program_class_id,academic_year_id=offering.academic_year_id,is_active=True)
        self.fields['division'].empty_label='Entire class'
