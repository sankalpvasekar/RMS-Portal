from django.db import migrations

TABLES=('gradepolicyaudit','gradecalculationaudit','attendancepolicyaudit','attendanceaudit','liveclassaudit','liveclassvisit')


def install(apps,schema_editor):
    if not schema_editor.connection.alias.startswith('college_'):
        return
    vendor=schema_editor.connection.vendor
    for model in TABLES:
        table='college_001_'+model
        for action in ('UPDATE','DELETE'):
            name=f'{model}_immutable_{action.lower()}'
            if vendor=='sqlite':
                schema_editor.execute(f"CREATE TRIGGER {name} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT, 'Immutable learning audit'); END")
            elif vendor=='postgresql':
                schema_editor.execute(f"CREATE FUNCTION {name}_fn() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'Immutable learning audit'; END; $$")
                schema_editor.execute(f'CREATE TRIGGER {name} BEFORE {action} ON {table} FOR EACH ROW EXECUTE FUNCTION {name}_fn()')


def uninstall(apps,schema_editor):
    if not schema_editor.connection.alias.startswith('college_'):
        return
    for model in TABLES:
        for action in ('update','delete'):
            name=f'{model}_immutable_{action}'
            suffix=' ON college_001_'+model if schema_editor.connection.vendor=='postgresql' else ''
            schema_editor.execute(f'DROP TRIGGER IF EXISTS {name}{suffix}')
            if schema_editor.connection.vendor=='postgresql':
                schema_editor.execute(f'DROP FUNCTION IF EXISTS {name}_fn()')


class Migration(migrations.Migration):
    dependencies=[('college_001','0014_attendancepolicyaudit_attendancesession_and_more')]
    operations=[migrations.RunPython(install,uninstall)]
