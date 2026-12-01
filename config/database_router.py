from .tenant_context import get_current_database_alias


class CollegeDatabaseRouter:
    college_apps = {'college_001'}

    def db_for_read(self, model, **hints):
        return get_current_database_alias() if model._meta.app_label in self.college_apps else 'default'

    def db_for_write(self, model, **hints):
        return get_current_database_alias() if model._meta.app_label in self.college_apps else 'default'

    def allow_relation(self, obj1, obj2, **hints):
        obj1_college = obj1._meta.app_label in self.college_apps
        obj2_college = obj2._meta.app_label in self.college_apps
        if obj1_college or obj2_college:
            if not (obj1_college and obj2_college):
                return False
            db1, db2 = obj1._state.db, obj2._state.db
            if db1 is None or db2 is None:
                active_alias = get_current_database_alias()
                return (db1 is None or db1 == active_alias) and (
                    db2 is None or db2 == active_alias
                )
            return db1 == db2
        return True

    def allow_migrate(self, db, app_label, model_name=None, **hints):
        if app_label in self.college_apps:
            return db.startswith('college_')
        if db.startswith('college_'):
            return False
        return db == 'default'
