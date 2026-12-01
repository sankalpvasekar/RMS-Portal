from django import forms
from .models import StudyGoal, StudentTask, StudentCourseNote
from ..models import CourseOffering


class StudyGoalForm(forms.ModelForm):
    class Meta:
        model = StudyGoal
        fields = ['period', 'title', 'description', 'target_date']
        widgets = {
            'period': forms.Select(attrs={'class': 'form-control'}),
            'title': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'What do you want to achieve?'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Optional details'}),
            'target_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
        }


class StudentTaskForm(forms.ModelForm):
    class Meta:
        model = StudentTask
        fields = ['offering', 'title', 'description', 'priority', 'due_date']
        widgets = {
            'offering': forms.Select(attrs={'class': 'form-control'}),
            'title': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Task description'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Optional notes'}),
            'priority': forms.Select(attrs={'class': 'form-control'}),
            'due_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
        }

    def __init__(self, *args, student_profile=None, **kwargs):
        super().__init__(*args, **kwargs)
        if student_profile:
            self.fields['offering'].queryset = CourseOffering.objects.filter(
                courseenrollment__student_profile=student_profile,
                courseenrollment__is_active=True,
                is_active=True,
            )
        self.fields['offering'].required = False


class StudentCourseNoteForm(forms.ModelForm):
    class Meta:
        model = StudentCourseNote
        fields = ['offering', 'title', 'content', 'is_pinned']
        widgets = {
            'offering': forms.Select(attrs={'class': 'form-control'}),
            'title': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Note title'}),
            'content': forms.Textarea(attrs={'class': 'form-control', 'rows': 5, 'placeholder': 'Write your personal study note here...'}),
            'is_pinned': forms.CheckboxInput(),
        }

    def __init__(self, *args, student_profile=None, **kwargs):
        super().__init__(*args, **kwargs)
        if student_profile:
            self.fields['offering'].queryset = CourseOffering.objects.filter(
                courseenrollment__student_profile=student_profile,
                courseenrollment__is_active=True,
                is_active=True,
            )
