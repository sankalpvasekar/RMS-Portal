from django.db import migrations


def seed_college(apps, schema_editor):
    College = apps.get_model('college_001', 'College')
    Department = apps.get_model('college_001', 'Department')
    college, _ = College.objects.using(schema_editor.connection.alias).get_or_create(
        college_id='001',
        defaults={'name': 'Shivaji Polytechnic College', 'is_active': True},
    )
    Department.objects.using(schema_editor.connection.alias).get_or_create(
        college_id=college.pk,
        code='GENERAL',
        defaults={'name': 'General', 'is_active': True},
    )


def remove_seed(apps, schema_editor):
    College = apps.get_model('college_001', 'College')
    College.objects.using(schema_editor.connection.alias).filter(college_id='001').delete()


class Migration(migrations.Migration):
    dependencies = [('college_001', '0002_department_collegeaccount')]

    operations = [
        migrations.RunPython(seed_college, remove_seed),
    ]
