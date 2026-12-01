import os
import sys
import io
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from openpyxl import Workbook
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from home.models import CollegeRegistry
from config.tenant_context import register_college_database, set_current_tenant, CollegeTenant, college_url_slug
from colleges.shivaji_polytechnic_college.models import (
    College, CollegeAccount, Department, AcademicYear, Semester, Division, StudentProfile
)

registry = CollegeRegistry.objects.get(id=2)
slug = college_url_slug(registry.name)
register_college_database(registry)
set_current_tenant(CollegeTenant('002', slug, 'college_002'))

college = College.objects.get(college_id='002')
dept = Department.objects.filter(college=college, hod__isnull=False, hod__is_active=True).first()
hod = dept.hod
year = AcademicYear.objects.filter(college=college, is_active=True).first()
sem = Semester.objects.filter(college=college, program_class__program__department=dept, is_open=True, is_active=True).first()
div = Division.objects.filter(college=college, program_class=sem.program_class, academic_year=year, is_active=True).first()

print(f"Testing on HOD={hod.full_name} ({dept.code}), Year={year.name}, Sem={sem.name}, Div={div.name if div else 'single'}")

client = Client()
session = client.session
session['college_001_account_id'] = hod.id
session['college_001_role'] = hod.role
session['college_tenant_id'] = '002'
session['college_slug'] = slug
session.save()

# 1. Test Download Format
tmpl_resp = client.get(f'/{slug}/students/import-template/')
assert tmpl_resp.status_code == 200
assert 'spreadsheetml' in tmpl_resp['Content-Type']
print("PASS 1: Sample Excel format download works (HTTP 200).")

# 2. Upload workbook with Roll Number, Phone Number, Password (no Full Name)
wb = Workbook()
ws = wb.active
ws.append(['Roll Number', 'Phone Number', 'Password'])
ws.append(['TESTROLL99', '9988776655', 'InitPass@99'])
buf = io.BytesIO()
wb.save(buf)
buf.seek(0)
xl_file = SimpleUploadedFile('students.xlsx', buf.read(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

upload_resp = client.post(f'/{slug}/hod/academics/', {
    'action': 'direct_upload_students',
    'academic_year_id': year.id,
    'department_id': dept.id,
    'semester_id': sem.id,
    'division_id': div.id if div else 'single',
    'student_file': xl_file,
}, follow=True)
assert upload_resp.status_code == 200
st_acc = CollegeAccount.objects.filter(college=college, enrollment_number='TESTROLL99').first()
assert st_acc is not None
assert st_acc.visible_password == 'InitPass@99'
assert st_acc.check_password('InitPass@99')
print("PASS 2: Excel upload (Roll Number, Phone Number, Password) created student with visible_password.")

# 3. Verify HOD roster displays Roll Number, Password, and Change option
hod_html = client.get(f'/{slug}/hod/academics/?year_id={year.id}&semester_id={sem.id}&division_id={div.id if div else "single"}').content.decode('utf-8')
assert 'TESTROLL99' in hod_html
assert 'InitPass@99' in hod_html
assert 'Download Format' in hod_html
print("PASS 3: HOD roster displays Roll Number, Password, and Download Format box.")

# 4. HOD changes student password directly in roster
chg_resp = client.post(f'/{slug}/admin/accounts/{st_acc.id}/password/', {
    'new_password': 'HodUpdated@123',
}, follow=True)
assert chg_resp.status_code == 200
st_acc.refresh_from_db()
assert st_acc.visible_password == 'HodUpdated@123'
assert st_acc.check_password('HodUpdated@123')
print("PASS 4: HOD changed student password directly; visible_password & hash updated.")

# 5. Student Login & Dashboard (auto-fetch active sem/year)
st_client = Client()
login_resp = st_client.post(f'/{slug}/login/', {
    'identifier': '9988776655',
    'password': 'HodUpdated@123',
}, follow=True)
assert login_resp.status_code == 200
dash_html = login_resp.content.decode('utf-8')
assert year.name in dash_html
assert sem.name in dash_html
print("PASS 5: Student logged in with updated password and sees active batch/semester automatically.")

# 6. Student changes own password -> updates visible_password for HOD
pw_resp = st_client.post(f'/{slug}/password/change/', {
    'current_password': 'HodUpdated@123',
    'new_password': 'StudentNew@456',
    'confirm_password': 'StudentNew@456',
}, follow=True)
assert pw_resp.status_code == 200
st_acc.refresh_from_db()
assert st_acc.visible_password == 'StudentNew@456'
assert st_acc.check_password('StudentNew@456')
print("PASS 6: Student changed own password (Current + New) and visible_password updated for HOD.")

# 7. Closed semester blocks student login with invalid message
sem.is_open = False
sem.save(update_fields=['is_open'])
closed_client = Client()
bad_login = closed_client.post(f'/{slug}/login/', {
    'identifier': '9988776655',
    'password': 'StudentNew@456',
})
assert bad_login.status_code == 200
assert 'Invalid' in bad_login.content.decode('utf-8')
sem.is_open = True
sem.save(update_fields=['is_open'])
print("PASS 7: Closed/inactive semester rejects student login with invalid message.")

# Cleanup test student
StudentProfile.objects.filter(account=st_acc).delete()
st_acc.delete()
print("\nALL 7 CHECKS PASSED 100%!")
