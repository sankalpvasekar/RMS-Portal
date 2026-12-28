from django.urls import path
from .views import (
    index, unified_login, super_admin_login, super_admin_logout, super_admin_dashboard,
    super_admin_enter_college, super_admin_exit_college,
    super_admin_provision_college, super_admin_toggle_college,
    super_admin_edit_college,
    super_admin_create_college_admin, super_admin_edit_college_admin,
    super_admin_tickets,
)

urlpatterns = [
    path('', index, name='home'),
    path('login/', unified_login, name='unified_login'),
    path('super-admin/login/', super_admin_login, name='super_admin_login'),
    path('super-admin/logout/', super_admin_logout, name='super_admin_logout'),
    path('super-admin/dashboard/', super_admin_dashboard, name='super_admin_dashboard'),
    path('super-admin/exit-college/', super_admin_exit_college, name='super_admin_exit_college'),
    path('super-admin/provision/', super_admin_provision_college, name='super_admin_provision'),
    path('super-admin/colleges/<int:pk>/enter/', super_admin_enter_college, name='super_admin_enter_college'),
    path('super-admin/colleges/<int:pk>/edit/', super_admin_edit_college, name='super_admin_edit_college'),
    path('super-admin/colleges/<int:pk>/toggle/', super_admin_toggle_college, name='super_admin_toggle_college'),
    path('super-admin/colleges/<int:pk>/admins/create/', super_admin_create_college_admin, name='super_admin_create_college_admin'),
    path('super-admin/colleges/<int:pk>/admins/<int:account_id>/edit/', super_admin_edit_college_admin, name='super_admin_edit_college_admin'),
    path('super-admin/tickets/', super_admin_tickets, name='super_admin_tickets'),
]
