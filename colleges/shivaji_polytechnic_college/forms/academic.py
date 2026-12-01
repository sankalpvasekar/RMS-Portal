from django import forms
from django.core.exceptions import ValidationError
from django.contrib.auth.password_validation import validate_password

from ..models import (
    AcademicYear, CollegeAccount, Department, Division, FacultyCourseAssignment,
    Program, ProgramClass, Semester, StudentProfile, Subject, CourseOffering, Unit, Topic,
)
from urllib.parse import parse_qs, urlparse
import re


class CollegeScopedForm(forms.ModelForm):
    def __init__(self, *args, college, **kwargs):
        self.college = college
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        for field_name, related in cleaned.items():
            field = self.fields[field_name]
            queryset = getattr(field, 'queryset', None)
            if queryset is not None:
                if related is not None and hasattr(related, 'college_id') and related.college_id != self.college.id:
                    self.add_error(field_name, 'Select an item belonging to this college.')
        return cleaned


class DepartmentForm(CollegeScopedForm):
    class Meta:
        model = Department
        fields = ('code', 'name', 'is_active')


class AcademicYearForm(CollegeScopedForm):
    class Meta:
        model = AcademicYear
        fields = ('name', 'starts_on', 'ends_on', 'is_current', 'is_active')
        widgets = {
            'starts_on': forms.DateInput(attrs={'type': 'date'}),
            'ends_on': forms.DateInput(attrs={'type': 'date'}),
        }

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get('starts_on'), cleaned.get('ends_on')
        if start and end and end <= start:
            self.add_error('ends_on', 'End date must be after start date.')
        return cleaned


class ProgramForm(CollegeScopedForm):
    class Meta:
        model = Program
        fields = ('department', 'code', 'name', 'duration_years', 'is_active')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['department'].queryset = Department.objects.filter(college=self.college)


class ProgramClassForm(CollegeScopedForm):
    class Meta:
        model = ProgramClass
        fields = ('program', 'name', 'sequence')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['program'].queryset = Program.objects.filter(college=self.college)


class SemesterForm(CollegeScopedForm):
    class Meta:
        model = Semester
        fields = ('program_class', 'number', 'name', 'starts_on', 'ends_on', 'is_active')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['program_class'].queryset = ProgramClass.objects.filter(college=self.college)

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get('starts_on'), cleaned.get('ends_on')
        if start and end and end <= start:
            self.add_error('ends_on', 'Semester end must be after its start.')
        return cleaned


class DivisionForm(CollegeScopedForm):
    class Meta:
        model = Division
        fields = ('program_class', 'academic_year', 'name', 'is_active')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['program_class'].queryset = ProgramClass.objects.filter(college=self.college)
        self.fields['academic_year'].queryset = AcademicYear.objects.filter(college=self.college)

    def clean(self):
        cleaned = super().clean()
        program_class, year = cleaned.get('program_class'), cleaned.get('academic_year')
        if program_class and year and program_class.college_id != year.college_id:
            self.add_error('academic_year', 'Select an academic year from this class college.')
        return cleaned


class SubjectForm(CollegeScopedForm):
    class Meta:
        model = Subject
        fields = ('department', 'program_class', 'semester', 'code', 'name', 'credits', 'is_active')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['department'].queryset = Department.objects.filter(college=self.college)
        self.fields['program_class'].queryset = ProgramClass.objects.filter(college=self.college)
        self.fields['semester'].queryset = Semester.objects.filter(college=self.college)

    def clean(self):
        cleaned = super().clean()
        program_class, semester = cleaned.get('program_class'), cleaned.get('semester')
        if program_class and semester and semester.program_class_id != program_class.id:
            self.add_error('semester', 'Semester must belong to the selected class.')
        department = cleaned.get('department')
        if program_class and department and program_class.program.department_id != department.id:
            self.add_error('program_class', 'Class must belong to the selected department.')
        return cleaned


class HODAssignmentForm(CollegeScopedForm):
    class Meta:
        model = Department
        fields = ('hod',)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['hod'].queryset = CollegeAccount.objects.filter(
            college=self.college, role=CollegeAccount.Role.HOD, is_active=True
        )

    def clean_hod(self):
        hod = self.cleaned_data.get('hod')
        if hod and self.instance.pk and hod.department_id != self.instance.id:
            raise ValidationError('The assigned HOD must belong to this department.')
        return hod


class StudentRegistrationForm(forms.Form):
    full_name = forms.CharField(max_length=200, label="Full Name")
    phone = forms.CharField(max_length=30, required=True, label="Phone Number (for login)")
    enrollment_number = forms.CharField(max_length=100, required=False, label="Enrollment Number (optional)")
    email = forms.EmailField(required=False, label="Email (optional)")
    program_class = forms.ModelChoiceField(queryset=ProgramClass.objects.none(), label="Class")
    semester = forms.ModelChoiceField(queryset=Semester.objects.none(), required=False, label="Semester")
    academic_year = forms.ModelChoiceField(queryset=AcademicYear.objects.none(), label="Academic Year")
    division = forms.ModelChoiceField(queryset=Division.objects.none(), label="Division")
    temporary_password = forms.CharField(widget=forms.PasswordInput, required=False, label="Password (default Pass@1470)")

    def __init__(self, *args, college, department, **kwargs):
        super().__init__(*args, **kwargs)
        self.college, self.department = college, department
        self.fields['program_class'].queryset = ProgramClass.objects.filter(
            college=college, program__department=department, program__is_active=True
        )
        self.fields['semester'].queryset = Semester.objects.filter(
            college=college, program_class__program__department=department
        )
        self.fields['academic_year'].queryset = AcademicYear.objects.filter(college=college, is_active=True)
        self.fields['division'].queryset = Division.objects.filter(
            college=college, program_class__program__department=department, is_active=True
        )

    def clean(self):
        cleaned = super().clean()
        phone_raw = cleaned.get('phone', '')
        phone = re.sub(r'\D', '', str(phone_raw))
        cleaned['phone'] = phone

        enrollment = cleaned.get('enrollment_number', '').strip()
        if not enrollment:
            enrollment = phone
            cleaned['enrollment_number'] = enrollment

        year, division = cleaned.get('academic_year'), cleaned.get('division')
        program_class = cleaned.get('program_class')
        if division and program_class and division.program_class_id != program_class.id:
            self.add_error('division', 'Division must belong to the selected class.')
        if division and year and division.academic_year_id != year.id:
            self.add_error('division', 'Division must belong to the selected academic year.')
        return cleaned


class OfferingForm(CollegeScopedForm):
    faculty = forms.ModelMultipleChoiceField(queryset=CollegeAccount.objects.none())

    class Meta:
        model = CourseOffering
        fields = ('code', 'title', 'department', 'academic_year', 'program_class',
                  'semester', 'subject', 'description', 'objectives', 'completion_rule',
                  'status', 'scheduled_at')
        widgets = {'scheduled_at': forms.DateTimeInput(attrs={'type': 'datetime-local'})}

    def __init__(self, *args, department=None, **kwargs):
        super().__init__(*args, **kwargs)
        for field_name in ('department', 'academic_year', 'program_class', 'semester', 'subject'):
            self.fields[field_name].required = True
        self.department = department
        self.fields['faculty'].queryset = CollegeAccount.objects.filter(
            college=self.college, department=department,
            role=CollegeAccount.Role.FACULTY, is_active=True,
        )
        self.fields['department'].queryset = Department.objects.filter(
            college=self.college, **({'id': department.id} if department else {})
        )
        self.fields['academic_year'].queryset = AcademicYear.objects.filter(college=self.college, is_active=True)
        self.fields['program_class'].queryset = ProgramClass.objects.filter(
            college=self.college,
            **({'program__department': department} if department else {})
        )
        self.fields['semester'].queryset = Semester.objects.filter(
            college=self.college,
            **({'program_class__program__department': department} if department else {})
        )
        self.fields['subject'].queryset = Subject.objects.filter(
            college=self.college,
            **({'department': department} if department else {})
        )

    def clean(self):
        cleaned = super().clean()
        program_class, semester = cleaned.get('program_class'), cleaned.get('semester')
        if program_class and semester and semester.program_class_id != program_class.id:
            self.add_error('semester', 'Semester must belong to the selected class.')
        subject = cleaned.get('subject')
        if subject and semester and subject.semester_id != semester.id:
            self.add_error('subject', 'Subject must belong to the selected semester.')
        department = cleaned.get('department')
        if program_class and department and program_class.program.department_id != department.id:
            self.add_error('program_class', 'Class must belong to the selected department.')
        if subject and department and subject.department_id != department.id:
            self.add_error('subject', 'Subject must belong to the selected department.')
        if cleaned.get('status') == CourseOffering.Status.SCHEDULED and not cleaned.get('scheduled_at'):
            self.add_error('scheduled_at', 'Set a publication date for a scheduled course.')
        return cleaned


class CourseDetailsForm(CollegeScopedForm):
    class Meta:
        model = CourseOffering
        fields = ('title', 'description', 'objectives', 'completion_rule', 'status', 'scheduled_at')
        widgets = {
            'description': forms.Textarea(attrs={'rows': 4}),
            'objectives': forms.Textarea(attrs={'rows': 4}),
            'scheduled_at': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
        }

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('status') == CourseOffering.Status.SCHEDULED and not cleaned.get('scheduled_at'):
            self.add_error('scheduled_at', 'Set a publication date for a scheduled course.')
        return cleaned


class UnitForm(CollegeScopedForm):
    class Meta:
        model = Unit
        fields = ('title', 'section_type', 'sequence', 'description', 'status', 'scheduled_at', 'is_active')

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('status') == Unit.Status.SCHEDULED and not cleaned.get('scheduled_at'):
            self.add_error('scheduled_at', 'Set a publication date for a scheduled section.')
        return cleaned


class TopicForm(CollegeScopedForm):
    class Meta:
        model = Topic
        fields = ('title', 'sequence', 'content', 'status', 'scheduled_at', 'is_active')

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('status') == Topic.Status.SCHEDULED and not cleaned.get('scheduled_at'):
            self.add_error('scheduled_at', 'Set a publication date for a scheduled topic.')
        return cleaned


class ResourceForm(CollegeScopedForm):
    class Meta:
        from ..models import LearningResource
        model = LearningResource
        fields = ('unit', 'topic', 'title', 'description', 'resource_type', 'drive_url',
                  'status', 'availability_start', 'availability_end')
        widgets = {
            'availability_start': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
            'availability_end': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
        }

    def __init__(self, *args, offering, **kwargs):
        self.offering = offering
        super().__init__(*args, **kwargs)
        self.fields['unit'].queryset = Unit.objects.filter(offering=offering)
        self.fields['topic'].queryset = Topic.objects.filter(unit__offering=offering)
        self.fields['topic'].required = False

    def clean(self):
        cleaned = super().clean()
        unit, topic = cleaned.get('unit'), cleaned.get('topic')
        if unit and not topic:
            topic, _ = Topic.objects.get_or_create(
                unit=unit,
                defaults={'title': unit.title, 'sequence': 1, 'status': 'published', 'is_active': True}
            )
            cleaned['topic'] = topic
        elif unit and topic and topic.unit_id != unit.id:
            self.add_error('topic', 'Topic must belong to the selected unit.')
        if unit and unit.offering_id != self.offering.id:
            self.add_error('unit', 'Unit must belong to this course.')
        if cleaned.get('status') == 'scheduled' and not cleaned.get('availability_start'):
            self.add_error('availability_start', 'A start time is required for scheduled resources.')
        if cleaned.get('availability_start') and cleaned.get('availability_end'):
            if cleaned['availability_end'] <= cleaned['availability_start']:
                self.add_error('availability_end', 'End time must follow the start time.')
        url = cleaned.get('drive_url')
        if url:
            match = re.search(r'/d/(?:e/)?([^/]+)', urlparse(url).path)
            file_id = match.group(1) if match else parse_qs(urlparse(url).query).get('id', [None])[0]
            cleaned['drive_file_id'] = file_id or ''
        return cleaned

    def save(self, commit=True):
        resource = super().save(commit=False)
        if hasattr(self, 'cleaned_data') and self.cleaned_data.get('topic'):
            resource.topic = self.cleaned_data['topic']
        resource.drive_file_id = self.cleaned_data.get('drive_file_id', '')
        if commit:
            resource.save()
        return resource
