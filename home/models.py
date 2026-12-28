from django.db import models
from django.contrib.auth.models import User
from config.tenant_context import college_database_ready, college_url_slug


class CollegeRegistry(models.Model):
    college_id = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=200)
    admin_email = models.EmailField(blank=True)
    db_name = models.CharField(max_length=100, blank=True)
    database_path = models.CharField(max_length=500, blank=True)
    is_active = models.BooleanField(default=True)
    is_provisioned = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def url_slug(self):
        return college_url_slug(self.name)

    @property
    def database_ready(self):
        return college_database_ready(self)

    @property
    def portal_ready(self):
        return self.is_provisioned and self.database_ready

    def __str__(self):
        return f"{self.name} ({self.college_id})"


class CollegeProvisioningLog(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending Review'
        SCAFFOLDED = 'scaffolded', 'Folder Scaffolded'
        ACTIVE = 'active', 'Fully Active'
        FAILED = 'failed', 'Failed'
        SUSPENDED = 'suspended', 'Suspended'

    college_id = models.CharField(max_length=20)
    college_name = models.CharField(max_length=200)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    folder_path = models.CharField(max_length=255)
    db_alias = models.CharField(max_length=50)
    created_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL)
    log_details = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-created_at',)


class PlatformAnnouncement(models.Model):
    title = models.CharField(max_length=200)
    message = models.TextField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-created_at',)


class SupportTicket(models.Model):
    class Status(models.TextChoices):
        OPEN = 'open', 'Open'
        IN_PROGRESS = 'in_progress', 'In Progress'
        RESOLVED = 'resolved', 'Resolved'

    college_id = models.CharField(max_length=20)
    sender_email = models.CharField(max_length=150)
    subject = models.CharField(max_length=200)
    message = models.TextField()
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.OPEN)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-created_at',)


class TenantLoginIndex(models.Model):
    """O(1) central identifier-to-college pointer (stores routing keys only, never passwords)."""
    identifier_key = models.CharField(max_length=255, db_index=True)
    college_id = models.CharField(max_length=20, db_index=True)
    account_id = models.PositiveIntegerField()
    role = models.CharField(max_length=20, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=('identifier_key', 'college_id', 'account_id'),
                name='unique_login_index_entry',
            ),
        ]
        indexes = [
            models.Index(
                fields=('identifier_key', 'is_active'),
                name='login_idx_ident_active',
            ),
            models.Index(
                fields=('college_id', 'account_id'),
                name='login_idx_college_acc',
            ),
        ]
