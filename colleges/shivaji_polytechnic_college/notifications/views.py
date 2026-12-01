from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from ..models import CollegeAccount
from ..permissions import COLLEGE_SESSION_KEY, college_login_required
from .models import UnifiedNotification, NotificationPreference
from .services import (
    get_user_notifications, mark_notification_read, mark_all_notifications_read,
    get_unread_notifications_count
)


@college_login_required
def notification_center(request):
    account_id = request.session.get(COLLEGE_SESSION_KEY)
    account = get_object_or_404(CollegeAccount, id=account_id, is_active=True)
    category = request.GET.get('category')
    notifications = get_user_notifications(account, category=category)
    unread_count = get_unread_notifications_count(account)

    return render(request, 'shivaji_polytechnic_college/notifications/center.html', {
        'notifications': notifications,
        'unread_count': unread_count,
        'selected_category': category,
        'categories': UnifiedNotification.Category.choices,
    })


@college_login_required
@require_POST
def mark_notification_read_view(request, pk):
    account_id = request.session.get(COLLEGE_SESSION_KEY)
    account = get_object_or_404(CollegeAccount, id=account_id, is_active=True)
    mark_notification_read(pk, account)
    next_url = request.POST.get('next') or request.META.get('HTTP_REFERER') or 'college_001:notification_center'
    return redirect(next_url)


@college_login_required
@require_POST
def mark_all_read_view(request):
    account_id = request.session.get(COLLEGE_SESSION_KEY)
    account = get_object_or_404(CollegeAccount, id=account_id, is_active=True)
    mark_all_notifications_read(account)
    messages.success(request, "All notifications marked as read.")
    return redirect('college_001:notification_center')


@college_login_required
def notification_preferences_view(request):
    account_id = request.session.get(COLLEGE_SESSION_KEY)
    account = get_object_or_404(CollegeAccount, id=account_id, is_active=True)
    pref, _ = NotificationPreference.objects.get_or_create(account=account)

    if request.method == 'POST':
        pref.in_app_enabled = 'in_app_enabled' in request.POST
        pref.quiz_reminders = 'quiz_reminders' in request.POST
        pref.assignment_reminders = 'assignment_reminders' in request.POST
        pref.live_class_reminders = 'live_class_reminders' in request.POST
        pref.announcement_alerts = 'announcement_alerts' in request.POST
        pref.save()
        messages.success(request, "Preferences updated.")
        return redirect('college_001:notification_preferences')

    return render(request, 'shivaji_polytechnic_college/notifications/preferences.html', {'pref': pref})
