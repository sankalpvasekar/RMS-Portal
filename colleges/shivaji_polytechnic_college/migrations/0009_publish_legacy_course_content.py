from django.db import migrations


def publish_legacy_content(apps, schema_editor):
    alias = schema_editor.connection.alias
    CourseOffering = apps.get_model('college_001', 'CourseOffering')
    Unit = apps.get_model('college_001', 'Unit')
    Topic = apps.get_model('college_001', 'Topic')
    offering_ids = CourseOffering.objects.using(alias).filter(
        is_active=True, status='draft'
    ).values_list('id', flat=True)
    Unit.objects.using(alias).filter(
        offering_id__in=offering_ids, status='draft'
    ).update(status='published')
    Topic.objects.using(alias).filter(
        unit__offering_id__in=offering_ids, status='draft'
    ).update(status='published')
    CourseOffering.objects.using(alias).filter(
        is_active=True, status='draft'
    ).update(status='published')


class Migration(migrations.Migration):
    dependencies = [('college_001', '0008_alter_courseoffering_completion_rule')]

    operations = [
        migrations.RunPython(publish_legacy_content, migrations.RunPython.noop),
    ]
