from django.urls import path
from ..views.resources import (
    faculty_resource_list, faculty_resource_create,
    student_resources, learning_viewer,
)
from ..views.auth import (
    college_login, college_logout, dashboard, account_management,
    toggle_account, password_change, change_staff_password,
)
from ..views.academic import (
    admin_academics, admin_active_semesters, hod_academics, assign_faculty, toggle_semester_status,
    toggle_academic_year_status,
    delete_student, bulk_delete_students, delete_division, delete_subject,
    download_student_import_template,
)
from ..views.courses import (
    faculty_courses, course_builder, student_courses, student_course, student_bookmarks,
    serve_resource_file,
)
from ..quizzes.views import (
    download_question_import_template,
    faculty_attempt_review, faculty_quizzes, quiz_manage,
    quiz_questions_manage, question_bank, question_archive,
    quiz_grading, quiz_publish, quiz_retake, quiz_extension, quiz_analytics,
    student_all_quizzes, student_attempt_summary, student_quiz_list,
    student_quiz_detail, student_quiz_attempt,
    student_save_answer, student_submit_attempt, student_monitoring_event,
    student_quiz_results, student_notifications, student_mark_notification_read,
)

app_name = 'college_001'

urlpatterns = [
    path('login/', college_login, name='college_login'),
    path('logout/', college_logout, name='college_logout'),
    path('dashboard/', dashboard, name='dashboard'),
    path('admin/accounts/', account_management, name='account_management'),
    path('admin/accounts/<int:account_id>/toggle/', toggle_account, name='toggle_account'),
    path('admin/accounts/<int:account_id>/password/', change_staff_password, name='change_staff_password'),
    path('password/change/', password_change, name='password_change'),
    path('admin/academics/', admin_academics, name='admin_academics'),
    path('admin/semesters/', admin_active_semesters, name='admin_active_semesters'),
    path('years/<int:year_id>/toggle/', toggle_academic_year_status, name='toggle_academic_year_status'),
    path('semesters/<int:semester_id>/toggle/', toggle_semester_status, name='toggle_semester_status'),
    path('divisions/<int:division_id>/delete/', delete_division, name='delete_division'),
    path('subjects/<int:subject_id>/delete/', delete_subject, name='delete_subject'),
    path('students/<int:student_id>/delete/', delete_student, name='delete_student'),
    path('students/bulk-delete/', bulk_delete_students, name='bulk_delete_students'),
    path('students/import-template/', download_student_import_template, name='download_student_import_template'),
    path('hod/academics/', hod_academics, name='hod_academics'),
    path('hod/courses/<int:offering_id>/faculty/', assign_faculty, name='assign_faculty'),
    path('faculty/courses/', faculty_courses, name='faculty_courses'),
    path('faculty/courses/<int:offering_id>/builder/', course_builder, name='course_builder'),
    path('faculty/courses/<int:offering_id>/builder/', course_builder, name='faculty_course_builder'),
    path('student/courses/', student_courses, name='student_courses'),
    path('student/courses/<int:offering_id>/', student_course, name='student_course'),
    path('student/bookmarks/', student_bookmarks, name='student_bookmarks'),
    path('faculty/resources/', faculty_resource_list, name='faculty_resources'),
    path('faculty/resources/add/', faculty_resource_create, name='faculty_resource_create'),
    path('student/topics/<int:topic_id>/resources/', student_resources, name='student_resources'),
    path('learning/resources/<int:resource_id>/', learning_viewer, name='learning_viewer'),
    path('learning/resources/<int:resource_id>/file/', serve_resource_file, name='serve_resource_file'),
    path('faculty/quizzes/', faculty_quizzes, name='faculty_quizzes'),
    path('faculty/quizzes/new/', quiz_manage, name='quiz_create'),
    path('faculty/quizzes/<int:quiz_id>/edit/', quiz_manage, name='quiz_manage'),
    path('faculty/quizzes/<int:quiz_id>/questions/', quiz_questions_manage, name='quiz_questions_manage'),
    path('faculty/quizzes/<int:quiz_id>/attempt/<int:attempt_id>/', faculty_attempt_review, name='faculty_attempt_review'),
    path('faculty/questions/', question_bank, name='question_bank'),
    path('faculty/questions/import-template/', download_question_import_template, name='download_question_import_template'),
    path('faculty/questions/<int:question_id>/edit/', question_bank, name='question_edit'),
    path('faculty/questions/<int:question_id>/archive/', question_archive, name='question_archive'),
    path('faculty/quizzes/<int:quiz_id>/grading/', quiz_grading, name='quiz_grading'),
    path('faculty/quizzes/<int:quiz_id>/publish/', quiz_publish, name='quiz_publish'),
    path('faculty/quizzes/<int:quiz_id>/retake/', quiz_retake, name='quiz_retake'),
    path('faculty/quizzes/<int:quiz_id>/extension/', quiz_extension, name='quiz_extension'),
    path('faculty/quizzes/<int:quiz_id>/analytics/', quiz_analytics, name='quiz_analytics'),
    path('student/quizzes/', student_all_quizzes, name='student_all_quizzes'),
    path('student/courses/<int:offering_id>/quizzes/', student_quiz_list, name='student_quiz_list'),
    path('student/quizzes/<int:quiz_id>/', student_quiz_detail, name='student_quiz_detail'),
    path('student/quiz-attempts/<int:attempt_id>/', student_quiz_attempt, name='quiz_attempt'),
    path('student/quiz-attempts/<int:attempt_id>/summary/', student_attempt_summary, name='student_attempt_summary'),
    path('student/quiz-attempts/<int:attempt_id>/answer/', student_save_answer, name='quiz_save_answer'),
    path('student/quiz-attempts/<int:attempt_id>/submit/', student_submit_attempt, name='quiz_submit_attempt'),
    path('student/quiz-attempts/<int:attempt_id>/monitor/', student_monitoring_event, name='quiz_monitoring_event'),
    path('student/quizzes/<int:quiz_id>/results/', student_quiz_results, name='student_quiz_results'),
    path('student/notifications/', student_notifications, name='quiz_notifications'),
    path('student/notifications/<int:notification_id>/read/', student_mark_notification_read, name='quiz_notification_read'),
]

from ..assignments import views as assignment_views
urlpatterns += [
    path('assignments/', assignment_views.assignment_list, name='assignments'),
    path('faculty/assignments/new/', assignment_views.assignment_edit, name='assignment_create'),
    path('faculty/assignments/<int:pk>/edit/', assignment_views.assignment_edit, name='assignment_edit'),
    path('assignments/<int:pk>/', assignment_views.assignment_detail, name='assignment_detail'),
    path('assignments/<int:pk>/autosave/', assignment_views.autosave, name='assignment_autosave'),
    path('assignments/<int:pk>/submit/', assignment_views.assignment_submit, name='assignment_submit'),
    path('assignments/files/<int:pk>/', assignment_views.download, name='assignment_download'),
    path('faculty/assignments/<int:pk>/grade/<int:version_id>/', assignment_views.grading, name='assignment_grading'),
    path('faculty/assignments/<int:pk>/publish/', assignment_views.publication, name='assignment_publish'),
    path('faculty/assignments/<int:pk>/reports/', assignment_views.reports, name='assignment_reports'),
]

from ..gradebook import views as gradebook_views
from ..attendance import views as attendance_views
from ..live_classes import views as live_class_views
urlpatterns += [
    path('gradebook/',gradebook_views.dashboard,name='gradebook'),
    path('gradebook/courses/<int:offering_id>/students/<int:student_id>/',gradebook_views.breakdown,name='gradebook_student'),
    path('gradebook/courses/<int:offering_id>/categories/',gradebook_views.categories,name='gradebook_categories'),
    path('gradebook/courses/<int:offering_id>/recalculate/',gradebook_views.recalculate,name='gradebook_recalculate'),
    path('attendance/',attendance_views.dashboard,name='attendance'),
    path('attendance/courses/<int:offering_id>/new/',attendance_views.create,name='attendance_create'),
    path('attendance/courses/<int:offering_id>/policy/',attendance_views.policy,name='attendance_policy'),
    path('attendance/sessions/<int:pk>/',attendance_views.register,name='attendance_register'),
    path('live-classes/',live_class_views.schedule,name='live_classes'),
    path('live-classes/courses/<int:offering_id>/new/',live_class_views.manage,name='live_class_create'),
    path('live-classes/courses/<int:offering_id>/<int:pk>/edit/',live_class_views.manage,name='live_class_manage'),
    path('live-classes/<int:pk>/join/',live_class_views.join,name='live_class_join'),
    path('live-classes/<int:pk>/recording/',live_class_views.recording,name='live_class_recording'),
]

from ..workspace import views as workspace_views
from ..analytics import views as analytics_views
from ..certificates import views as certificate_views
from ..notifications import views as notification_views
from ..communication import views as comm_views
from ..views import admin_features as admin_feature_views
from django.views.generic import TemplateView

urlpatterns += [
    # Student Workspace
    path('workspace/', workspace_views.student_workspace_dashboard, name='student_workspace'),
    path('workspace/planner/', workspace_views.study_planner, name='study_planner'),
    path('workspace/goals/<int:pk>/toggle/', workspace_views.toggle_goal_complete, name='toggle_goal_complete'),
    path('workspace/tasks/', workspace_views.student_tasks_view, name='student_tasks'),
    path('workspace/tasks/<int:pk>/toggle/', workspace_views.toggle_task_complete, name='toggle_task_complete'),
    path('workspace/notes/', workspace_views.student_notes_view, name='student_notes'),
    path('workspace/calendar/', workspace_views.student_calendar_view, name='student_calendar'),

    # Advanced Analytics
    path('analytics/student/', analytics_views.student_analytics_view, name='student_analytics'),
    path('analytics/faculty/', analytics_views.faculty_analytics_view, name='faculty_analytics'),
    path('analytics/hod/', analytics_views.hod_analytics_view, name='hod_analytics'),
    path('analytics/admin/', analytics_views.admin_analytics_view, name='admin_analytics'),

    # Certificates & Badges
    path('student/certificates/', certificate_views.student_certificates_gallery, name='student_certificates'),
    path('student/certificates/<int:certificate_id>/download/', certificate_views.download_certificate_pdf, name='download_certificate_pdf'),
    path('student/certificates/claim/<int:offering_id>/', certificate_views.claim_certificate, name='claim_certificate'),
    path('verify-certificate/<str:identifier>/', certificate_views.public_verify_certificate, name='public_verify_certificate'),

    # Unified Notifications
    path('notifications/', notification_views.notification_center, name='notification_center'),
    path('notifications/<int:pk>/read/', notification_views.mark_notification_read_view, name='mark_notification_read'),
    path('notifications/mark-all-read/', notification_views.mark_all_read_view, name='mark_all_notifications_read'),
    path('notifications/preferences/', notification_views.notification_preferences_view, name='notification_preferences'),

    # Advanced Communication
    path('communication/announcements/', comm_views.announcements_list, name='announcements'),
    path('communication/announcements/new/', comm_views.create_announcement_view, name='create_announcement'),
    path('communication/queries/', comm_views.academic_queries_list, name='academic_queries'),
    path('communication/queries/new/', comm_views.create_academic_query_view, name='create_academic_query'),
    path('communication/queries/<int:pk>/', comm_views.academic_query_detail, name='academic_query_detail'),

    # Enterprise Admin Features
    path('admin/settings/', admin_feature_views.college_profile_settings, name='college_settings'),
    path('admin/reset-password/<int:account_id>/', admin_feature_views.admin_reset_password, name='admin_reset_password'),
    path('admin/audit-logs/', admin_feature_views.admin_audit_logs, name='admin_audit_logs'),
    path('admin/resource-usage/', admin_feature_views.admin_resource_usage, name='admin_resource_usage'),

    # PWA Offline Shell
    path('offline/', TemplateView.as_view(template_name='shivaji_polytechnic_college/offline.html'), name='offline'),
]
