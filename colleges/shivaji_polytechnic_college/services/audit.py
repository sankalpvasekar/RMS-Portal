from django.core.exceptions import ValidationError
from django.db import models
from ..quizzes.models import ImmutableRecordManager


class ImmutableCollegeRecord(models.Model):
    objects = ImmutableRecordManager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError('Audit records are immutable.')
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Audit records cannot be deleted.')
