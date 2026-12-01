from django.contrib import admin

from .models import (College, CollegeMember, CollegeAccount, Department,
                     CourseOffering, CourseEnrollment, Unit, Topic, LearningResource,
                     LearningBookmark, LearningNote, LearningProgress)

admin.site.register(College)
admin.site.register(CollegeMember)
admin.site.register(CollegeAccount)
admin.site.register(Department)
admin.site.register(CourseOffering)
admin.site.register(CourseEnrollment)
admin.site.register(Unit)
admin.site.register(Topic)
admin.site.register(LearningResource)
admin.site.register(LearningBookmark)
admin.site.register(LearningNote)
admin.site.register(LearningProgress)

# Register your models here.
