from django.db import migrations

IMMUTABLE = ('assignmentversion','assignmentfile','assignmentextension','assignmentresubmission','assignmentpublication','assignmentresult')


def install(apps, schema_editor):
    if not schema_editor.connection.alias.startswith('college_'):
        return
    vendor = schema_editor.connection.vendor
    for model in IMMUTABLE:
        table = 'college_001_' + model
        for action in ('UPDATE','DELETE'):
            name = f'{model}_immutable_{action.lower()}'
            if vendor == 'sqlite':
                schema_editor.execute(f"CREATE TRIGGER {name} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT, 'Immutable assignment record'); END")
            elif vendor == 'postgresql':
                schema_editor.execute(f"CREATE OR REPLACE FUNCTION {name}_fn() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'Immutable assignment record'; END; $$")
                schema_editor.execute(f'CREATE TRIGGER {name} BEFORE {action} ON {table} FOR EACH ROW EXECUTE FUNCTION {name}_fn()')
    # Evaluation rows remain editable until their student's result publishes.
    for action in ('INSERT','UPDATE','DELETE'):
        name = 'assignment_evaluation_lock_' + action.lower()
        checks = []
        for ref in (('NEW',) if action == 'INSERT' else ('OLD',) if action == 'DELETE' else ('OLD','NEW')):
            checks.append(f"EXISTS (SELECT 1 FROM college_001_assignmentresult r JOIN college_001_assignmentversion v ON v.id = {ref}.version_id JOIN college_001_assignmentsubmission s ON s.id = v.submission_id WHERE r.assignment_id = s.assignment_id AND r.student_id = {ref}.student_id)")
        condition = ' OR '.join(checks)
        if vendor == 'sqlite':
            schema_editor.execute(f"CREATE TRIGGER {name} BEFORE {action} ON college_001_assignmentevaluation WHEN {condition} BEGIN SELECT RAISE(ABORT, 'Published evaluation is locked'); END")
        elif vendor == 'postgresql':
            ret = 'OLD' if action == 'DELETE' else 'NEW'
            schema_editor.execute(f"CREATE OR REPLACE FUNCTION {name}_fn() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF {condition} THEN RAISE EXCEPTION 'Published evaluation is locked'; END IF; RETURN {ret}; END; $$")
            schema_editor.execute(f'CREATE TRIGGER {name} BEFORE {action} ON college_001_assignmentevaluation FOR EACH ROW EXECUTE FUNCTION {name}_fn()')


def uninstall(apps, schema_editor):
    if not schema_editor.connection.alias.startswith('college_'):
        return
    vendor = schema_editor.connection.vendor
    items = [(f'{m}_immutable_{a}', 'college_001_'+m) for m in IMMUTABLE for a in ('update','delete')]
    items += [('assignment_evaluation_lock_'+a,'college_001_assignmentevaluation') for a in ('insert','update','delete')]
    for name,table in items:
        suffix = f' ON {table}' if vendor == 'postgresql' else ''
        schema_editor.execute(f'DROP TRIGGER IF EXISTS {name}{suffix}')
        if vendor == 'postgresql':
            schema_editor.execute(f'DROP FUNCTION IF EXISTS {name}_fn()')


class Migration(migrations.Migration):
    dependencies = [('college_001','0012_assignment_assignmentdiscussion_assignmentextension_and_more')]
    operations = [migrations.RunPython(install,uninstall)]
