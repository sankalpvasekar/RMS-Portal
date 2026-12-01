from django import forms
from .services import decimal


class CategoryForm(forms.Form):
    categories=forms.CharField(widget=forms.Textarea(attrs={'rows':8}),help_text='One category per line: Name | Weight % | quiz or assignment | Assessment IDs separated by commas. Leave IDs blank for remaining assessments. Include one remaining category for each source; weights must total 100%.')
    reason=forms.CharField(widget=forms.Textarea(attrs={'rows':2}))
    revision=forms.IntegerField(widget=forms.HiddenInput,min_value=0)

    def clean_categories(self):
        result=[]
        for line in self.cleaned_data['categories'].splitlines():
            if not line.strip():
                continue
            try:
                name,weight,source,ids=line.split('|')
                result.append({'name':name.strip(),'weight':str(decimal(weight.strip())),'source':source.strip(),'assessment_ids':[int(i.strip()) for i in ids.split(',') if i.strip()]})
            except ValueError:
                raise forms.ValidationError('Use Name | Weight | Source | IDs on each line.')
        return result
