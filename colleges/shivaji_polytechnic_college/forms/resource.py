from django import forms
from django.core.exceptions import ValidationError
from urllib.parse import parse_qs, urlparse
import re

from ..models import LearningResource, Unit, Topic


class LearningResourceForm(forms.ModelForm):
    class Meta:
        model = LearningResource
        fields = ('offering', 'unit', 'topic', 'title', 'description', 'resource_type',
                  'drive_url', 'status', 'availability_start', 'availability_end')
        widgets = {
            'description': forms.Textarea(attrs={'rows': 4}),
            'availability_start': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
            'availability_end': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
        }

    def clean(self):
        cleaned = super().clean()
        offering = cleaned.get('offering')
        unit = cleaned.get('unit')
        topic = cleaned.get('topic')
        if unit and offering and unit.offering_id != offering.id:
            raise ValidationError('The selected unit does not belong to this course offering.')
        if topic and unit and topic.unit_id != unit.id:
            raise ValidationError('The selected topic does not belong to this unit.')
        if cleaned.get('status') == LearningResource.Status.SCHEDULED and not cleaned.get('availability_start'):
            self.add_error('availability_start', 'Set an availability start for scheduled resources.')
        start, end = cleaned.get('availability_start'), cleaned.get('availability_end')
        if start and end and end <= start:
            self.add_error('availability_end', 'Availability end must be after its start.')
        url = cleaned.get('drive_url')
        if url:
            match = re.search(r'/d/(?:e/)?([^/]+)', urlparse(url).path)
            file_id = match.group(1) if match else parse_qs(urlparse(url).query).get('id', [None])[0]
            if file_id:
                cleaned['drive_file_id'] = file_id
        return cleaned

    def save(self, commit=True):
        resource = super().save(commit=False)
        resource.drive_file_id = self.cleaned_data.get('drive_file_id', '')
        if commit:
            resource.save()
        return resource
