from django.db import migrations


def seed_registry(apps, schema_editor):
    CollegeRegistry = apps.get_model('home', 'CollegeRegistry')
    CollegeRegistry.objects.using(schema_editor.connection.alias).get_or_create(
        college_id='001',
        defaults={
            'name': 'Shivaji Polytechnic College',
            'is_active': True,
        },
    )


def remove_registry(apps, schema_editor):
    CollegeRegistry = apps.get_model('home', 'CollegeRegistry')
    CollegeRegistry.objects.using(schema_editor.connection.alias).filter(
        college_id='001'
    ).delete()


class Migration(migrations.Migration):
    dependencies = [('home', '0001_initial')]

    operations = [
        migrations.RunPython(seed_registry, remove_registry),
    ]
