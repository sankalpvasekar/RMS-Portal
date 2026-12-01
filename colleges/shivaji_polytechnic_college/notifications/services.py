from django.utils import timezone
from .models import UnifiedNotification, NotificationPreference


def send_notification(college, recipient, category, title, message, link_url=''):
    """Sends in-app notification respecting user preferences and preventing duplicates."""
    pref, _ = NotificationPreference.objects.get_or_create(account=recipient)
    if not pref.in_app_enabled:
        return None

    if category == UnifiedNotification.Category.QUIZ and not pref.quiz_reminders:
        return None
    if category == UnifiedNotification.Category.ASSIGNMENT and not pref.assignment_reminders:
        return None
    if category == UnifiedNotification.Category.LIVE_CLASS and not pref.live_class_reminders:
        return None
    if category in [UnifiedNotification.Category.COLLEGE, UnifiedNotification.Category.COURSE] and not pref.announcement_alerts:
        return None

    # Duplicate prevention within 1 hour for same title and recipient
    one_hour_ago = timezone.now() - timezone.timedelta(hours=1)
    existing = UnifiedNotification.objects.filter(
        recipient=recipient,
        category=category,
        title=title,
        created_at__gte=one_hour_ago,
    ).first()
    if existing:
        return existing

    return UnifiedNotification.objects.create(
        college=college,
        recipient=recipient,
        category=category,
        title=title,
        message=message,
        link_url=link_url,
    )


def mark_notification_read(notification_id, recipient):
    notif = UnifiedNotification.objects.filter(id=notification_id, recipient=recipient).first()
    if notif:
        notif.mark_read()
        return True
    return False


def mark_all_notifications_read(recipient):
    return UnifiedNotification.objects.filter(
        recipient=recipient, is_read=False
    ).update(is_read=True, read_at=timezone.now())


def get_unread_notifications_count(recipient):
    return UnifiedNotification.objects.filter(recipient=recipient, is_read=False).count()


def get_user_notifications(recipient, category=None):
    qs = UnifiedNotification.objects.filter(recipient=recipient)
    if category:
        qs = qs.filter(category=category)
    return qs[:50]
