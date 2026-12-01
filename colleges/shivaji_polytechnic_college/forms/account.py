from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from ..models import CollegeAccount


class CollegeLoginForm(forms.Form):
    identifier = forms.CharField(label='Login ID', max_length=150)
    password = forms.CharField(widget=forms.PasswordInput)


class AccountCreateForm(forms.ModelForm):
    password = forms.CharField(widget=forms.PasswordInput)
    password_confirm = forms.CharField(label='Confirm password', widget=forms.PasswordInput, required=False)

    class Meta:
        model = CollegeAccount
        fields = ('role', 'department', 'full_name', 'email', 'phone_number',
                  'is_active', 'must_change_password')

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get('password')
        confirmation = cleaned.get('password_confirm')
        if confirmation and password != confirmation:
            raise ValidationError('Passwords do not match.')
        if password:
            validate_password(password)
        role = cleaned.get('role')
        if role in (CollegeAccount.Role.HOD, CollegeAccount.Role.FACULTY):
            if not cleaned.get('department'):
                raise ValidationError('HOD and Faculty accounts must belong to a department.')
        if not cleaned.get('email'):
            raise ValidationError('Email address is required.')
        if not cleaned.get('full_name'):
            raise ValidationError('Full name is required.')
        return cleaned

    def save(self, commit=True):
        account = super().save(commit=False)
        account.set_password(self.cleaned_data['password'])
        if not account.username:
            email = self.cleaned_data.get('email', '')
            phone = self.cleaned_data.get('phone_number', '')
            import re
            base = email.split('@')[0] if email else (phone or 'user')
            base = re.sub(r'[^a-zA-Z0-9._-]', '', base).lower() or 'user'
            account.username = base
        if not account.employee_id:
            phone = self.cleaned_data.get('phone_number', '')
            account.employee_id = f"EMP-{phone[-4:] if phone else account.username[:8]}"
        if commit:
            account.save()
        return account


class PasswordChangeForm(forms.Form):
    current_password = forms.CharField(widget=forms.PasswordInput)
    new_password = forms.CharField(widget=forms.PasswordInput)
    confirm_password = forms.CharField(widget=forms.PasswordInput)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('new_password') != cleaned.get('confirm_password'):
            raise ValidationError('New passwords do not match.')
        validate_password(cleaned.get('new_password', ''))
        return cleaned
