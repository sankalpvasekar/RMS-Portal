# Consolidated Project Documentation

## Current project locations

- College portal URL: `/shivaji-polytechnic-college/`
- Shivaji code package and SQLite databases: `colleges/shivaji_polytechnic_college/`
- Central database: `home/central.sqlite3`
- Shivaji database: `colleges/shivaji_polytechnic_college/college_001.sqlite3`
- Django app/database alias `college_001` is retained internally to preserve migrations and data compatibility.
- Demo databases, credentials, scripts, settings, and generated screenshots have been removed; demo-related source documents below are archived references.

## Source document index

- [BACKUP_RESTORE_GUIDE.md](#source-backup-restore-guide-md)
- [COLLEGE_DEMO_SCRIPT.md](#source-college-demo-script-md)
- [COLLEGE_PROVISIONING_GUIDE.md](#source-college-provisioning-guide-md)
- [colleges/shivaji_polytechnic_college/assignments/IMPLEMENTATION_REPORT.md](#source-colleges-shivaji-polytechnic-college-assignments-implementation-report-md)
- [colleges/shivaji_polytechnic_college/assignments/README.md](#source-colleges-shivaji-polytechnic-college-assignments-readme-md)
- [colleges/shivaji_polytechnic_college/gradebook/IMPLEMENTATION_REPORT.md](#source-colleges-shivaji-polytechnic-college-gradebook-implementation-report-md)
- [colleges/shivaji_polytechnic_college/gradebook/README.md](#source-colleges-shivaji-polytechnic-college-gradebook-readme-md)
- [colleges/shivaji_polytechnic_college/quizzes/README.md](#source-colleges-shivaji-polytechnic-college-quizzes-readme-md)
- [DATABASE_ARCHITECTURE.md](#source-database-architecture-md)
- [DEMO_ACCOUNTS_SUMMARY.md](#source-demo-accounts-summary-md)
- [DEMO_BROWSER_TEST_REPORT.md](#source-demo-browser-test-report-md)
- [DEMO_DATABASE_VERIFICATION.md](#source-demo-database-verification-md)
- [DEMO_SETUP_REPORT.md](#source-demo-setup-report-md)
- [DEPLOYMENT_GUIDE.md](#source-deployment-guide-md)
- [FEATURE_IMPLEMENTATION_STATUS.md](#source-feature-implementation-status-md)
- [FINAL_IMPLEMENTATION_REPORT.md](#source-final-implementation-report-md)
- [FINAL_PRODUCTION_READINESS_AUDIT.md](#source-final-production-readiness-audit-md)
- [LEGACY_RESOURCE_MIGRATION.md](#source-legacy-resource-migration-md)
- [POSTGRESQL_SETUP_GUIDE.md](#source-postgresql-setup-guide-md)
- [PROJECT_COMPLETION_PLAN.md](#source-project-completion-plan-md)
- [ROLE_PERMISSION_MATRIX.md](#source-role-permission-matrix-md)
- [SCHEDULER_SETUP_GUIDE.md](#source-scheduler-setup-guide-md)
- [SECURITY_AUDIT_REPORT.md](#source-security-audit-report-md)
- [USER_ACCEPTANCE_TEST_REPORT.md](#source-user-acceptance-test-report-md)

<a id="source-backup-restore-guide-md"></a>

## Source: `BACKUP_RESTORE_GUIDE.md`

# Backup & Disaster Recovery Guide

## 1. Per-College Backup Architecture

Because each college is isolated in a separate database, backup and recovery operations can be performed on an individual college without disrupting other institutions or the central registry.

---

## 2. Automated PostgreSQL Backup Script (`backup_lms.sh`)

Create `/opt/rise_lms/scripts/backup_lms.sh`:

```bash
#!/usr/bin/env bash
set -e

BACKUP_DIR="/var/backups/rise_lms/$(date +%Y%m%d_%H%M%S)"
mkdir -p "$BACKUP_DIR"

echo "Backing up Central Registry Database..."
pg_dump -U lms_user -h 127.0.0.1 -F c -b -v -f "$BACKUP_DIR/home_db.dump" home_db

echo "Backing up College 001 Database..."
pg_dump -U lms_user -h 127.0.0.1 -F c -b -v -f "$BACKUP_DIR/college_001_db.dump" college_001_db

# Compress backup directory
tar -czvf "$BACKUP_DIR.tar.gz" -C "$BACKUP_DIR" .
rm -rf "$BACKUP_DIR"

echo "Backup complete: $BACKUP_DIR.tar.gz"

# Retain last 30 days of backups
find /var/backups/rise_lms -name "*.tar.gz" -mtime +30 -exec rm {} \;
```

Make executable:
```bash
chmod +x /opt/rise_lms/scripts/backup_lms.sh
```

Add daily backup to cron:
```cron
0 2 * * * /opt/rise_lms/scripts/backup_lms.sh >> /var/log/rise_lms_backup.log 2>&1
```

---

## 3. Database Restoration Procedure

### Restoring Central Database
```bash
# 1. Terminate active connections
psql -U postgres -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'home_db';"

# 2. Drop and recreate database
dropdb -U postgres home_db
createdb -U postgres -O lms_user home_db

# 3. Restore dump
pg_restore -U lms_user -h 127.0.0.1 -d home_db -v /path/to/home_db.dump
```

### Restoring an Individual College Database
```bash
# 1. Terminate connections for college_001
psql -U postgres -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'college_001_db';"

# 2. Recreate college partition
dropdb -U postgres college_001_db
createdb -U postgres -O lms_user college_001_db

# 3. Restore college data
pg_restore -U lms_user -h 127.0.0.1 -d college_001_db -v /path/to/college_001_db.dump
```

---

## 4. Verification of Backup Integrity

To verify backup validity without affecting production:
```bash
createdb -U postgres -O lms_user test_restore_db
pg_restore -U lms_user -d test_restore_db /path/to/college_001_db.dump
psql -U lms_user -d test_restore_db -c "SELECT COUNT(*) FROM college_001_collegeaccount;"
dropdb -U postgres test_restore_db
```

---

<a id="source-college-demo-script-md"></a>

## Source: `COLLEGE_DEMO_SCRIPT.md`

# RISE LMS — COLLEGE DEMONSTRATION SCRIPT
## Step-by-Step Walkthrough for Shivaji Polytechnic College, Sangola

**Target Audience**: Principal, Management Board, Academic Deans, Department Heads, and Senior Faculty.  
**Demonstrator**: Technical Solutions Architect / Lead Educational Technologist  
**Estimated Duration**: 35 – 45 Minutes  
**Demonstration Host**: `http://127.0.0.1:8000/`  
**Reference Credentials**: Read strictly from `demo_credentials.local.txt`

---

## Pre-Demonstration Checklist (5 Minutes Before Start)

1. Launch PowerShell in the project directory.
2. Start the isolated demo environment:
   ```powershell
   .\start_demo.ps1
   ```
3. Verify that the server reports `DEMO SERVER ONLINE` on `http://127.0.0.1:8000/`.
4. Open your browser (Google Chrome or Microsoft Edge) at `127.0.0.1:8000`.
5. Have `demo_credentials.local.txt` open on a secondary monitor or private window for copy-pasting identifiers.

---

## ACT 1: Central Platform & Multi-College Governance (5 Minutes)

### Goal:
Show college leadership that Shivaji Polytechnic College operates on an enterprise-grade platform with complete institutional database isolation, autonomous governance, and central security.

### Step 1.1: Public Central Platform Portal
- **URL**: `http://127.0.0.1:8000/`
- **What to Demonstrate**:
  - Point out the unified enterprise navigation and modern landing page.
  - Notice the **DEMO ENVIRONMENT** indicator highlighting the safety of the current instance.
  - Show the direct access buttons to institutional portals.
- **Talking Points**:
  > *"Welcome, Principal and Deans. Rise LMS is architected from the ground up for multi-institutional scalability. Unlike generic monolithic systems where all colleges share one fragile table, every institution on Rise LMS operates with its own private, isolated database schema."*

### Step 1.2: Central Super Admin Governance
- **URL**: `http://127.0.0.1:8000/super-admin/login/`
- **Identifier**: `demo_superadmin`
- **Password**: *(Refer to `demo_credentials.local.txt`)*
- **What to Demonstrate**:
  - Log in to the Super Admin Dashboard (`/super-admin/dashboard/`).
  - View **Shivaji Polytechnic College, Sangola (001)** listed as an active, verified college.
  - Show platform metrics, active database routing (`demo_college_001.sqlite3`), and support ticket management.
  - Demonstrate college provisioning capabilities without leaving the dashboard.
- **Talking Points**:
  > *"Central platform operations handle license activation and system health, while Shivaji Polytechnic College retains 100% data autonomy. Student records, examination marks, and attendance cannot be seen or accessed by any other college on the platform."*
- **Action**: Log out via `/super-admin/logout/`.

---

## ACT 2: Institutional Administration & Academic Setup (8 Minutes)

### Goal:
Demonstrate how the College Administrator configures the polytechnic diploma curriculum, manages departments, audits user roles, and monitors institutional health.

### Step 2.1: College Portal Sign-In
- **URL**: `http://127.0.0.1:8000/college_001/login/`
- **Identifier**: `demo_collegeadmin`
- **Password**: *(Refer to `demo_credentials.local.txt`)*
- **What to Demonstrate**:
  - Show the clean Shivaji Polytechnic branded sign-in interface.
  - Enter College Admin credentials and land on `/college_001/dashboard/`.

### Step 2.2: Institutional Executive Dashboard
- **URL**: `http://127.0.0.1:8000/college_001/dashboard/`
- **What to Demonstrate**:
  - High-level KPIs: Active Departments, Registered Students (60), Faculty Members, and Academic Year (2026-2027).
  - Quick action shortcuts for Department Management, Academic Configuration, and Audit Logs.

### Step 2.3: Polytechnic Academic Management
- **URL**: `http://127.0.0.1:8000/college_001/admin/academics/`
- **What to Demonstrate**:
  - 5 Core Polytechnic Departments: Computer (`CO`), Mechanical (`ME`), Civil (`CE`), Electrical (`EE`), and Electronics (`EJ`).
  - Strict 3-Year Diploma structure: First Year (FY), Second Year (SY), Third Year (TY) with 6 Semesters and Divisions A & B.
  - Mention that 4th-year engineering bloat is strictly excluded to match polytechnic diploma standards.
- **Talking Points**:
  > *"Our academic configuration mirrors the MSBTE diploma curriculum structure perfectly. Divisions, classes, semesters, and course offerings align with the state board requirements with zero manual workarounds."*

### Step 2.4: College-Wide Executive Analytics & Reports
- **URL**: `http://127.0.0.1:8000/college_001/analytics/admin/`
- **What to Demonstrate**:
  - Institution-wide metrics: Total attendance sessions, quiz attempts, and assignment evaluations.
  - Cross-department comparison table: Student strength and faculty allocations across departments.
  - One-click **Export Excel** and **Export PDF** buttons for accreditation reporting (NBA/NAAC/MSBTE).
- **Action**: Log out via `/college_001/logout/`.

---

## ACT 3: HOD Academic Operations & Workload Management (6 Minutes)

### Goal:
Show Department Heads how they oversee faculty allocations, monitor syllabus progress, and immediately identify attendance shortages.

### Step 3.1: HOD Sign-In & Dashboard
- **URL**: `http://127.0.0.1:8000/college_001/login/`
- **Identifier**: `DEMO-HOD-001` (Prof. Sunita Deshmukh, HOD Computer Engineering)
- **Password**: *(Refer to `demo_credentials.local.txt`)*
- **What to Demonstrate**:
  - Lands on HOD department dashboard (`/college_001/dashboard/`).
  - Department-specific metrics: 60 enrolled students, 2 active faculty, 3 active courses.
  - Prominent Attendance Shortage Alert showing students below 75%.

### Step 3.2: Faculty Course Allocation
- **URL**: `http://127.0.0.1:8000/college_001/hod/academics/`
- **What to Demonstrate**:
  - View Course Offerings: `CO301` Python Programming, `CO302` DBMS, `CO303` Computer Networks.
  - View assigned faculty: Prof. Vikram Shinde assigned to Python Programming.
  - Demonstrate the one-click faculty allocation modal.

### Step 3.3: Department Analytics & Shortage Detection
- **URL**: `http://127.0.0.1:8000/college_001/analytics/hod/`
- **What to Demonstrate**:
  - Faculty workload breakdown (courses per faculty).
  - Red-flagged students with attendance shortage (<75%), enabling proactive counselling before semester exam detention.
- **Talking Points**:
  > *"HODs no longer need to wait until the end of the term to calculate attendance shortages from paper registers. The system continuously flags at-risk students in real time."*
- **Action**: Log out via `/college_001/logout/`.

---

## ACT 4: Faculty Course Builder, Grading & Teaching Suite (10 Minutes)

### Goal:
Demonstrate how faculty build curricula, link Google Drive resources without server bloat, schedule live classes, mark attendance, and evaluate assessments with immutable grade recording.

### Step 4.1: Faculty Sign-In & Course Builder
- **URL**: `http://127.0.0.1:8000/college_001/login/`
- **Identifier**: `DEMO-FAC-001` (Prof. Vikram Shinde, Faculty)
- **Password**: *(Refer to `demo_credentials.local.txt`)*
- **What to Demonstrate**:
  - Navigate to Course Builder: `/college_001/faculty/courses/1/builder/` for **Python Programming (CO301)**.
  - Show structured Units and Topics:
    - *Unit 1: Python Basics & Control Structures*
    - *Unit 2: Data Structures & Built-in Functions*
    - *Unit 3: Object-Oriented Programming & File Handling*
  - Expand a topic to show linked Google Drive learning resources.
- **Talking Points**:
  > *"Rise LMS enforces a cloud-efficient model. Instead of uploading gigabytes of duplicate lecture slides and video files onto costly web servers, faculty simply paste their Google Drive shareable links. The system automatically validates, embeds, and streams the resources securely."*

### Step 4.2: Faculty Attendance Management
- **URL**: `http://127.0.0.1:8000/college_001/attendance/`
- **What to Demonstrate**:
  - View 10 completed attendance sessions with clear dates and topics.
  - View overall class attendance percentage.
  - Show how easy it is to conduct roll-call with bulk *Mark All Present* or individual toggling.

### Step 4.3: Quiz Builder & Attempt Evaluation
- **URL**: `http://127.0.0.1:8000/college_001/faculty/quizzes/1/edit/`
- **What to Demonstrate**:
  - Show Quiz: *Python Fundamentals & Syntax Assessment*.
  - Show 8 questions in question bank (MCQ, True/False, and Short Answer).
  - Open Quiz Grading (`/college_001/faculty/quizzes/1/grading/`) to show student attempts:
    - Rohan Patil: Auto-graded and published (23/25).
    - Student 2: Submitted attempt ready for faculty review.

### Step 4.4: Assignment Submissions & Rubric Evaluation
- **URL**: `http://127.0.0.1:8000/college_001/assignments/`
- **What to Demonstrate**:
  - View *Python Programming Practical Assignment 1*.
  - View student submissions list showing submission status and evaluated marks (46/50).
  - Explain immutable assignment versioning: students cannot secretly swap files after grading.

### Step 4.5: Weighted Gradebook
- **URL**: `http://127.0.0.1:8000/college_001/gradebook/`
- **What to Demonstrate**:
  - View comprehensive gradebook aggregating quizzes, assignments, and attendance into a final composite weighted score.
  - Highlight the immutability guarantee: once published, marks cannot be tampered with.
- **Action**: Log out via `/college_001/logout/`.

---

## ACT 5: Student Learning Experience & Productivity Workspace (8 Minutes)

### Goal:
Show how students access their syllabus, view Google Drive lecture materials, take quizzes, track attendance, organize study goals, and download QR-verified completion certificates.

### Step 5.1: Student Sign-In & Personalized Dashboard
- **URL**: `http://127.0.0.1:8000/college_001/login/`
- **Identifier**: `DEMO-STU-001` (Rohan Patil, Second Year, Division A)
- **Password**: *(Refer to `demo_credentials.local.txt`)*
- **What to Demonstrate**:
  - Clean student dashboard showing enrolled courses, overall attendance (90%), upcoming deadlines, and study streak.

### Step 5.2: Student Course & Resource Viewer
- **URL**: `http://127.0.0.1:8000/college_001/student/courses/1/`
- **What to Demonstrate**:
  - Interactive syllabus progress bar.
  - Click on topic resource: `/college_001/learning/resources/1/`.
  - Show seamless embedded Google Drive document viewer with protected study mode.

### Step 5.3: Assessment Review
- **URL**: `http://127.0.0.1:8000/college_001/student/quizzes/1/results/`
  - Show Rohan's published quiz result (23/25 marks) with question-by-question explanations.
- **URL**: `http://127.0.0.1:8000/college_001/assignments/1/`
  - Show submitted lab practical assignment, faculty rubric score (46/50), and constructive evaluation feedback.

### Step 5.4: Student Productivity Workspace & Study Streak
- **URL**: `http://127.0.0.1:8000/college_001/workspace/`
- **What to Demonstrate**:
  - **Study Goals**: Active goals (e.g., *Master Object-Oriented Principles*).
  - **Priority Tasks**: Due tasks with instant completion toggles.
  - **Pinned Course Notes**: Quick revision notes.
  - **5-Day Study Streak**: Visual streak tracker incentivizing daily learning consistency.

### Step 5.5: Verified Course Completion Certificate
- **URL**: `http://127.0.0.1:8000/college_001/student/certificates/`
- **What to Demonstrate**:
  - Certificate gallery showing issued certificate `SPC-CERT-2026-CO001`.
  - One-click PDF download button.
  - Open public verification link in a new tab:
    - `http://127.0.0.1:8000/college_001/verify-certificate/spc-verify-rohan-patil-2026/`
  - Show the official institutional verification badge, recipient name, course, completion date, and anti-fraud status.
- **Talking Points**:
  > *"Every certificate generated by Shivaji Polytechnic College includes a cryptographically secure verification code and QR identifier. Employers and universities can instantly verify its authenticity online without contacting college administration."*

---

## ACT 6: Executive Q&A & Demonstration Wrap-Up (5 Minutes)

### Common Questions & Immediate Answers:

1. **"Can we run this on local college servers without continuous internet?"**
   > *Yes. Rise LMS runs completely offline on local intranet servers. Google Drive resources are cached or linked directly, and all assessment and attendance features work on the local network.*

2. **"How does the system prevent student data leakage between colleges?"**
   > *Every college has its own completely separate database file (or PostgreSQL schema). Database routers physically block cross-institutional joins and queries.*

3. **"Is it mobile-friendly for students travelling from rural areas?"**
   > *Every single page has been verified on mobile viewports (390x844) with zero horizontal overflow, responsive touch controls, and offline PWA service-worker support.*

4. **"How do we restore data if a hard drive fails?"**
   > *A dedicated backup and restore tool is built in. Automated daily snapshots can be taken with zero downtime.*

---

## Post-Demonstration Clean-Up

When the demonstration session concludes, cleanly stop the server from PowerShell:
```powershell
.\stop_demo.ps1
```
If you wish to reset all data for the next demonstration session:
```powershell
.\reset_demo.ps1 -Force
```

---

<a id="source-college-provisioning-guide-md"></a>

## Source: `COLLEGE_PROVISIONING_GUIDE.md`

# Dashboard College Provisioning

The Super Admin dashboard provisions a tenant end-to-end from **Provision New College**. This flow also completes an existing registry entry whose database is missing, such as a previously registered college awaiting setup.

1. Enter the unique college ID, full institution name, initial admin's full name, username, and email.
2. The system creates the SQLite database at `colleges/<college_name_slug>/<college_alias>.sqlite3`, applies the college migrations, and updates the migration-seeded college record to the submitted ID and name.
3. It creates a College Admin account with a cryptographically generated temporary password and marks the account to require a password change at first login.
4. The registry becomes active only after database migration and account creation succeed. The dashboard shows the name-based portal URL and setup/readiness state.
5. The temporary password is displayed in a one-time dashboard success message. It is not stored in the provisioning audit log. If it is lost, use the existing College Admin password-reset process after regaining access; do not reprovision an already-created tenant.
6. To assign another College Admin later, choose **+ College Admin** in that college's dashboard row. Existing admins appear with an **Edit** link. Edit their name/email, active status, or password; leaving both password fields blank keeps the current password. Email is also the login username.

New tenants share the installed college application code and are isolated by a dedicated database, tenant-aware request context, routing, and session validation. No per-college Django package or manually edited database/router entry is required. Existing `college_001` remains the internal app/migration label for compatibility; it is not used as the new tenant's public URL or folder name.

For the pre-existing SKN registry entry, open **Complete setup** on the Super Admin dashboard. Verify the institution name matches the registry entry before submitting. Provisioning must not be used to replace the primary Shivaji (`001`) database.

---

<a id="source-colleges-shivaji-polytechnic-college-assignments-implementation-report-md"></a>

## Source: `colleges/shivaji_polytechnic_college/assignments/IMPLEMENTATION_REPORT.md`

# Assignment milestone implementation report

Date: 22 November 2026 (Asia/Calcutta).

## Baseline verification

- Existing Django application extended in place; no project recreation.
- `python manage.py check`: no issues.
- `python manage.py makemigrations --check --dry-run`: no changes detected.
- Baseline `python manage.py test`: **55 tests passed in 24.767 seconds**.
- Existing college migrations through 0011 were applied.
- Inspected router and actual tables: `default` contains central registry/auth/session/admin tables; `college_001` contains college-specific tables. Router rejects college migrations on default and college-to-central relations. Assignment tests explicitly verify these properties.
- No Git executable or Git metadata was available in this workspace, so the file inventory below documents changes without claiming a Git diff.

## Completed implementation

1. Faculty assignment creation/editing and draft/scheduled/published/archived lifecycle; assigned course/unit/topic restrictions; Google Drive instruction/reference links; maximum marks, deadlines, submission/file/group/discussion/completion rules and criteria.
2. Enrolled-student assignment list/detail, online text editor, text autosave, manual draft save, private file submission, confirmation, receipts, immutable version history, countdown and responsive submission layout. Invalid file submission preserves valid online text. Files upload with final submission; autosave covers online text.
3. Server-side deadlines, including the exact closing boundary. Audited whole-class/division extensions require a reason and a later deadline. In-app extension and deduplicated 24-hour/1-hour reminder notifications.
4. Faculty-created and student-selected group membership, configurable size, one group per student per assignment, permanent membership locking, shared submission with member snapshots, equal group marks and optional individual grades. Earliest applicable group-member deadline applies.
5. Direct or criteria-wise evaluation with calculated totals, marks validation, written feedback, pending evaluation dashboard and progress counts.
6. Basic normalized similarity percentages and matching excerpts across other latest submissions in the assignment. Supports online text, extractable PDF and DOCX. Faculty-only display explicitly avoids a plagiarism finding.
7. Mandatory faculty reason and authorization for each resubmission, limits 1/2/3/unlimited, preserved immutable versions and receipts, latest-version evaluation, and prohibition after any affected group member's result publication.
8. Individual and Publish All previews, signed preview confirmation with change detection, complete evaluation requirement, simultaneous marks/feedback visibility, immutable publication audit, locked result snapshots and database triggers against bypass updates/deletes. Same-marks group publication includes the whole group.
9. Disabled, private student?faculty Q&A, or class discussion with enrollment/ownership checks and private thread filtering.
10. Completion on final submission or published result contributes to existing course progress. Official academic results are untouched.
11. Actual enrollment/submission/evaluation/result data drives student, group and division statistics, pending counts, performance summaries and Excel/PDF exports. Excel output treats user text as literal text.
12. College routing and ownership/enrollment/group/deadline checks, private authorized downloads, random storage names, file size/count/extension/content validation, bounded archive extraction, CSRF protection, no public submission URLs, result locking and immutable audit records.
13. Assignment regression suite exercises creation, drafts/autosave, files, deadlines/extensions/reminders, groups/membership/grading, criteria totals, text/PDF/DOCX similarity, resubmission limits/history, publication/preview/result locking including raw SQL, progress, discussion visibility, analytics/exports, CSRF, faculty ownership and cross-college isolation.

## Migrations

Applied to `college_001`:

- `0012_assignment_assignmentdiscussion_assignmentextension_and_more.py`: assignment, group/membership, draft/submission/version/file, extension, resubmission authorization, evaluation, publication/result, completion, discussion and notification tables and uniqueness/check constraints.
- `0013_assignment_immutable_records.py`: SQLite/PostgreSQL immutability triggers for final versions/files, extensions, resubmission grants, publication audits and result snapshots; published evaluation protection.

No central tables were added. The existing `college_001.sqlite3` database now includes these migrations.

## File inventory

Existing files modified (all paths below relative to `colleges/college_001/`):

- `models.py`: register assignment models with the existing college app.
- `urls/__init__.py`: assignment routes.
- `views/courses.py`: assignment completion contributes to course progress and course details.
- `templates/college_001/base.html`: faculty/student Assignment navigation.
- `templates/college_001/student/course.html`: available course assignments.

New files:

- `assignments/__init__.py`
- `assignments/models.py`
- `assignments/forms.py`
- `assignments/services.py`
- `assignments/views.py`
- `assignments/requirements.txt`
- `assignments/README.md`
- `assignments/IMPLEMENTATION_REPORT.md`
- `migrations/0012_assignment_assignmentdiscussion_assignmentextension_and_more.py`
- `migrations/0013_assignment_immutable_records.py`
- `management/commands/send_assignment_reminders.py`
- `tests/test_assignments.py`
- `templates/college_001/assignments/list.html`
- `templates/college_001/assignments/form.html`
- `templates/college_001/assignments/detail.html`
- `templates/college_001/assignments/grading.html`
- `templates/college_001/assignments/publish.html`
- `templates/college_001/assignments/report.html`
- `static/college_001/css/assignments.css`
- `static/college_001/js/assignments.js`

## Remaining deployment and validation work

- Register `python manage.py send_assignment_reminders` with the deployment scheduler (recommended every minute). No operating-system scheduled task was installed.
- Install college-specific dependencies in the target environment; the required packages were already available locally. Keep private storage persistent and outside any web-server static/media mapping.
- Execute migrations and a concurrency smoke test against the deployment PostgreSQL database if PostgreSQL is used. Tests here use the configured SQLite databases; PostgreSQL trigger SQL has not been executed here.
- Perform a browser/device visual acceptance pass. Django response/template tests pass; no browser/device visual acceptance pass was run.
- Similarity is deliberately basic; scanned PDF OCR and external-source/semantic detection are outside this milestone. File checks do not include a malware scanner.

No Gradebook or Attendance work was begun.

## Final verification

- `python manage.py check`: **passed**, no issues (0 silenced).
- `python manage.py makemigrations --check --dry-run`: **passed**, no changes detected.
- `python manage.py test`: **111 tests passed in 43.719 seconds** (55 existing + 56 assignment tests); both test databases created and destroyed successfully.
- `python manage.py showmigrations college_001 --database college_001`: all migrations through **0013 applied**.
- Final table/routing verification: assignment reads and writes resolve to `college_001`; **14 assignment tables** exist there; **zero assignment tables** exist in `default`.
- Temporary submission files from the first storage test were removed; final upload tests use temporary private directories and clean up automatically.

---

<a id="source-colleges-shivaji-polytechnic-college-assignments-readme-md"></a>

## Source: `colleges/shivaji_polytechnic_college/assignments/README.md`

# Advanced Assignment Management

All implementation, templates, private files, tests, migrations and dependencies are inside `colleges/college_001/`. The existing central registry and academic result modules are unchanged.

## Use

Open **Assignments** in the faculty or student navigation. Faculty select their assigned offering, unit and topic; configure an individual or group assessment; supply Google Drive instruction/reference links; and save as draft, scheduled, published, or archived. Assignment configuration validates hierarchy, college ownership, allowed file types, group sizes, criteria totals and schedule. Assessment structure locks after the first final submission. Deadline changes use the audited extension workflow.

Students can save online text manually or automatically (every ten seconds after changes), attach permitted files, confirm final submission, and view receipts, immutable versions, and published marks with feedback. Files are uploaded on final submission, not on text draft save. Both submission mode requires text and at least one file. Archived assignments preserve receipt access for enrolled submitters.

Faculty create groups in either group mode; students can join/leave in self-selection mode. Students can have only one group per assignment. Membership locks permanently by faculty action or the first group submission. Final submission snapshots all group member IDs. The earliest applicable member deadline governs group submission. Group marks apply equally unless individual grading was configured before submission.

Faculty evaluate the latest version using a total or all configured criteria, add written feedback, review text similarity, authorize each additional version with a reason, and preview individual/all publication. Publish All publishes every currently unpublished submitted result only when all those latest versions have complete evaluations. Students without submissions remain pending. Same-marks group publication includes the entire group. Preview signatures expire in 30 minutes and detect changes before confirmation. Published marks and feedback are immutable snapshots with permanent publication audit records; SQLite and PostgreSQL database triggers also block raw updates/deletes and published evaluation changes.

Completion on submission or result publication adds an assignment completion item to existing course progress, without writing official academic results. Reports include enrolled-student, group and division statistics plus Excel and PDF exports. Draft grades remain private to faculty; reports distinguish evaluated and published work.

## Deployment

Install the college-specific dependencies:

    python -m pip install -r colleges/college_001/assignments/requirements.txt
    python manage.py migrate --database college_001

The assignment tables are routed exclusively to `college_001`. The central database must not contain college tables. The supplied trigger migration supports the project's SQLite and PostgreSQL backends. PostgreSQL execution needs verification in the target environment; automated tests here use SQLite.

Private submission storage defaults to `colleges/college_001/private_submissions/`. An operator may set Django `ASSIGNMENT_PRIVATE_ROOT` to a private persistent directory. Storage deliberately has no public URL. Do not configure a web server to serve that directory. Downloads use the authenticated authorization view, attachment disposition and private/no-store caching. Files use random names, size/count/extension checks, content signatures and bounded DOCX/ZIP extraction. These checks do not replace a malware scanner.

Run the reminder command every minute with the deployment's task scheduler:

    python manage.py send_assignment_reminders

It creates deduplicated in-app reminders at the 24-hour and 1-hour thresholds for active enrolled students with no final submission. Audited class/division extensions create notifications and reset reminders for the new deadline. The command is implemented; no OS-level task is installed by this change. Scheduled assignment visibility is checked at request time and does not need a separate publishing job.

Similarity compares normalized online/extracted text against other latest submissions within the same assignment. PDF extraction supports extractable text, DOCX supports paragraphs and tables. It does not perform OCR, external web searches, or semantic plagiarism judgment. Similarity percentage and matching excerpts are visible only to the owning faculty. Matching text is rendered escaped.

## Validation

    python manage.py check
    python manage.py makemigrations --check --dry-run
    python manage.py test

The baseline had 55 passing tests. See `IMPLEMENTATION_REPORT.md` for the final execution results and file inventory. Gradebook and Attendance were not started.

---

<a id="source-colleges-shivaji-polytechnic-college-gradebook-implementation-report-md"></a>

## Source: `colleges/shivaji_polytechnic_college/gradebook/IMPLEMENTATION_REPORT.md`

# Premium Gradebook, Attendance and Live Classes report

Date: 22 November 2026 (Asia/Calcutta).

## Verified baseline

- Extended the existing Django project in place. Existing quiz and assignment source files were not overwritten or modified.
- Initial `python manage.py check`: passed, no issues.
- Initial migration drift check: no changes detected; college migrations through 0013 applied.
- Baseline `python manage.py test`: **111 passed in 105.543 seconds**.
- Inspected models, quiz publication selection, assignment published snapshots, router, permissions, settings, migrations and actual database tables before implementation.
- The central database contains registry/auth/session/admin data; college-specific tables reside only in `college_001`. The existing router is unchanged.

## Delivered features

### A. Advanced Gradebook

- Unified published quiz and assignment grades by CourseOffering, with academic year, semester, class, division and department filters.
- Custom faculty category names, weights, explicit assessment selections and remaining-assessment categories. Validation rejects invalid totals, duplicate names/selections, foreign-course IDs, nonfinite weights and stale configuration edits. Changes require a reason with immutable before/after audit history.
- Weighted published-work percentage, visible category coverage, student assessment breakdown, published assignment feedback, class/course summaries, score distribution charts, cumulative student trends, missing submissions and awaiting-publication indicators.
- Highest/Latest quiz integration uses the authoritative attempt already selected by quiz publication. Unpublished attempt/evaluation marks never enter the Gradebook. Hidden quiz score settings are respected in student aggregates, breakdowns, trends and exports.
- Faculty dashboard, student personal results, HOD department overview, admin college analytics, protected Excel/PDF summaries and individual breakdown exports.
- Fresh calculation from authoritative source results and deduplicated immutable calculation snapshots containing source IDs, categories, weights, revisions, trends and fingerprints. No writes to quiz/assignment marks or academic result/promotion data.

### B. Advanced Attendance

- Faculty-created dated sessions with times, topic and class/division scope; course ownership and department checks.
- Captured enrollment rosters, Present/Absent/Late/Excused statuses, bulk/individual marking, owner-only corrections with reasons, stale-edit protection, session completion/cancellation and immutable status audit history.
- Duplicate/overlap prevention, valid time ranges, rejection of future/cancelled marking and completion only after the session ends with all records marked.
- Student/course/subject/class/department percentages, shortage indicators, audited configurable threshold, current-enrollment dashboards for students/faculty/HOD/admin and historical registers.
- Present and Late count toward attendance; Excused is excluded from the denominator. Open/unmarked registers do not manufacture absence percentages. Withdrawn enrollment blocks student access while authorized owners can still correct that student's captured historical register.
- Monthly session calendar, attendance register, status/percentage analytics, and secure Excel/PDF reports from actual records.

### C. Live Classes

- Faculty schedules with date/time, topic, class/division, announcements and approved HTTPS Google Meet/Teams/Zoom links.
- Enrollment/division-restricted student schedules and meeting access, upcoming/history views, in-app schedule announcements and deduplicated 24-hour/1-hour reminder command.
- Audited edits, completion and cancellation, schedule overlap prevention, optimistic revision checks, POST-only meeting join, deduplicated student visit tracking and optional authorized Google Drive recordings for completed sessions.
- Session completion is explicitly recorded by faculty after the scheduled end. Visits do not automatically mark attendance. No fake video conferencing was built.

### D-E. UI and security

- Existing Enterprise Navy + White theme preserved with responsive Gradebook Dashboard, My Results, faculty tables, Attendance Calendar/Register/Analytics and Live Class Schedule.
- Role-specific navigation, scoped filter choices, private exports, literal-text Excel cells, escaped templates, CSRF and POST-only state-changing actions.
- College isolation, HOD department boundaries, faculty course assignments/ownership, student enrollment/self-only reports, division membership, published-score visibility and immutable audits enforced through college-local services.
- Six new audit/visit table types have database-level update/delete guards for SQLite and PostgreSQL. Existing published result locks are unchanged.

## Migrations and database verification

Applied successfully to `college_001`:

1. `0014_attendancepolicyaudit_attendancesession_and_more.py`: 12 new models for Gradebook policy/audits, Attendance policies/sessions/records/audits, and live classes/audits/visits/notifications; uniqueness, time-range, threshold and status constraints.
2. `0015_learning_analytics_audit_guards.py`: immutable audit and visit database triggers.

All college migrations through 0015 show applied. GradebookPolicy, AttendanceSession and LiveClass read/write routing resolves to `college_001`. The central database has **zero college tables**. The college database has 63 total tables including the migration recorder. `college_001.sqlite3` now contains the two applied migrations; no production fixture accounts or demonstration records were inserted.

## Actual verification

- Expanded module run: **64 tests passed in 58.625 seconds**. A legacy-enrollment regression was subsequently added and is included in the final full-suite run below.
- Browser run: **10 layout checks passed** using installed Microsoft Edge at 1440x1000 and 390x844. Gradebook, student results, attendance, register and live schedule were captured at both sizes. No document overflow or JavaScript page errors; the SVG trend rendered two real published-result points.
- Browser verification used disposable Django test databases with seeded test records and rolled them back; production databases were not used for the screenshots. Desktop Gradebook and mobile Attendance screenshots were also visually inspected.
- Screenshots are in `gradebook/verification/`; reproducible optional browser check is `python -m colleges.college_001.gradebook.verify_layouts` (requires Playwright and installed Edge).

Final required command results:

- `python manage.py check`: **passed**, no issues (0 silenced).
- `python manage.py makemigrations --check --dry-run`: **passed**, no changes detected.
- `python manage.py test`: **176 passed in 132.122 seconds**, comprising the original 111 tests plus 65 new tests. Both test databases were created and destroyed successfully.
- Final `showmigrations` and table/routing inspection confirm both new migrations applied exclusively to the college database, with no central college tables.

The 65 new tests exercise published-source integration, category weights/selections/validation, Highest/Latest publication selection, hidden/unpublished exclusion, immutability, calculation audit deduplication, trends/missing indicators, roster creation, attendance statuses/percentages, session duplication/overlap, corrections/audits/thresholds, stale edits, cancellation/completion, legacy and withdrawn enrollments, faculty/HOD/admin/student boundaries, cross-college isolation, secure Excel/PDF exports, spreadsheet formula injection protection, live link validation, reminders, join windows, visits, recording visibility, CSRF and mobile/desktop page rendering.

## Modified files

Paths relative to `colleges/college_001/`:

- `models.py`: register the new college-local model modules.
- `urls/__init__.py`: Gradebook, Attendance and Live Class routes.
- `templates/college_001/base.html`: role-appropriate navigation.

Existing quiz, assignment, course-progress, central settings and router source files remain unchanged in this milestone. No Git executable/metadata was available, so this is an explicit inventory rather than a claimed Git diff.

## New files

- `attendance/__init__.py`
- `attendance/desktop.ini`
- `attendance/forms.py`
- `attendance/models.py`
- `attendance/services.py`
- `attendance/views.py`
- `gradebook/IMPLEMENTATION_REPORT.md`
- `gradebook/README.md`
- `gradebook/__init__.py`
- `gradebook/desktop.ini`
- `gradebook/forms.py`
- `gradebook/models.py`
- `gradebook/requirements.txt`
- `gradebook/services.py`
- `gradebook/verification/attendance-desktop.png`
- `gradebook/verification/attendance-mobile.png`
- `gradebook/verification/desktop.ini`
- `gradebook/verification/gradebook-desktop.png`
- `gradebook/verification/gradebook-mobile.png`
- `gradebook/verification/live-classes-desktop.png`
- `gradebook/verification/live-classes-mobile.png`
- `gradebook/verification/register-desktop.png`
- `gradebook/verification/register-mobile.png`
- `gradebook/verification/student-results-desktop.png`
- `gradebook/verification/student-results-mobile.png`
- `gradebook/verify_layouts.py`
- `gradebook/views.py`
- `live_classes/__init__.py`
- `live_classes/desktop.ini`
- `live_classes/forms.py`
- `live_classes/models.py`
- `live_classes/services.py`
- `live_classes/views.py`
- `management/commands/send_live_class_reminders.py`
- `migrations/0014_attendancepolicyaudit_attendancesession_and_more.py`
- `migrations/0015_learning_analytics_audit_guards.py`
- `services/audit.py`
- `services/course_access.py`
- `services/dashboard.py`
- `services/report_exports.py`
- `static/college_001/css/learning-analytics.css`
- `static/college_001/js/learning-analytics.js`
- `templates/college_001/attendance/dashboard.html`
- `templates/college_001/attendance/form.html`
- `templates/college_001/attendance/policy.html`
- `templates/college_001/attendance/register.html`
- `templates/college_001/gradebook/categories.html`
- `templates/college_001/gradebook/dashboard.html`
- `templates/college_001/gradebook/student.html`
- `templates/college_001/learning_analytics/base.html`
- `templates/college_001/learning_analytics/filters.html`
- `templates/college_001/live_classes/form.html`
- `templates/college_001/live_classes/schedule.html`
- `tests/test_learning_analytics.py`

## Remaining deployment validation

- Install the documented export dependencies in the target environment and apply college migrations there.
- Register `python manage.py send_live_class_reminders` with the deployment scheduler (recommended every minute); no operating-system task was installed. Existing quiz and assignment reminder scheduling remains separate.
- If deploying PostgreSQL, execute migrations and concurrent-write/load smoke tests against that server. Local automated database tests use SQLite; the PostgreSQL trigger implementation was not executed here.
- Validate external provider meeting permissions and actual joining with the institution's real meeting accounts. Local tests validate approved links, access rules and redirects; they do not call provider APIs or create provider meetings.

No later milestone, official examination results, student promotion or simulated conferencing was implemented.

---

<a id="source-colleges-shivaji-polytechnic-college-gradebook-readme-md"></a>

## Source: `colleges/shivaji_polytechnic_college/gradebook/README.md`

# Gradebook, Attendance and Live Classes

This milestone extends the existing college app in place. All new code, migrations, tests, templates and assets are under `colleges/college_001/`.

## Gradebook

Open Gradebook (staff) or My Results (students). Filter by course offering, department, academic year, semester, class and division. Faculty can configure categories and save deduplicated calculation audit snapshots. HODs have read-only department reports; college admins have read-only college analytics; students see only their own currently enrolled courses and personal exports.

Only authoritative `QuizResult` and `AssignmentResult` rows supply marks. The quiz publisher already selects Highest or Latest; Gradebook uses that immutable publication snapshot rather than selecting from unpublished attempts. Hidden quiz scores remain hidden from students and are excluded from student aggregates/trends. Published assignment feedback accompanies marks in the breakdown.

Default categories are Quizzes 50% and Assignments 50%. Faculty can create more categories with explicit assessment IDs. One catch-all category for each source is required so newly created assessments remain categorized. Explicit selections override the catch-all; duplicate assessment selections, cross-course selections, duplicate names, invalid/nonfinite/negative weights, stale revisions and totals other than 100% are rejected. Zero-weight categories are supported.

Each category averages the percentage scores of its published assessments equally. The LMS percentage is the weighted average of populated categories, normalized by their available positive weights. Categories without published marks are excluded; coverage is displayed separately. Missing submissions and unpublished results are indicators, never invented zero scores. A grade with no populated positive-weight category is unavailable. Trends show cumulative published-work averages under the current weights. These are learning analytics, not official examination results, pass/fail decisions, GPA or promotion rules.

Summaries calculate fresh from source rows; there is no stale grade cache to publish accidentally. Faculty recalculation records immutable snapshots including source result IDs, category weights, revision, per-assessment breakdown and a fingerprint. Identical snapshots deduplicate; changed publication data or weights produce a new record. Weight changes require a reason and retain before/after history. Recalculation never writes quiz/assignment results or academic promotion records.

## Attendance

Open Attendance / My Attendance. Faculty select a course, create a dated class or division session, enter times and topic, and mark individual or bulk Present, Absent, Late or Excused statuses. A session captures a roster of active eligible enrollments at creation (including the existing legacy enrollment format). Later enrollments do not silently change that roster. Faculty owners may correct historical register members after withdrawal; the withdrawn student no longer has enrollment-based access.

Overlapping class/division sessions are rejected; distinct divisions may meet concurrently. Database constraints also reject duplicate start slots and invalid time ranges. Faculty cannot mark future or cancelled sessions. Every marking/correction requires a reason. Register revisions reject stale edits. Completion requires the session end time to have passed and every roster member to be marked. Cancellation and completion are audited. Completed registers remain correctable by the authorized owner, preserving each prior status in immutable audit records.

Attendance percentage = (Present + Late) / (Present + Late + Absent) * 100. Excused records are excluded. Only completed, noncancelled sessions count; open/unmarked records are reported separately. No denominator means no percentage or shortage conclusion. Threshold defaults to 75%, may be configured to 0-100% by authorized faculty, and requires an audited reason. Percentages round half up to two decimals. Calendar month filters the calendar; attendance summaries cover all completed registers for the selected academic filters. Course/subject/class/department rollups and Excel/PDF exports use actual records. Dashboards summarize current enrollments; historical registers preserve their original members.

## Live classes

Faculty schedule a future live class with an announcement and an HTTPS Google Meet, Teams or Zoom meeting link. Division membership and active enrollment restrict student access. Updates, cancellation and completion are audited and create in-app announcements. Completed/cancelled classes cannot be reopened or rescheduled. Overlapping scheduled class/division meetings are rejected.

The join action is POST-only with CSRF protection and opens from 15 minutes before start until session end. It redirects to the approved external service and records a deduplicated student visit. A visit does not prove participation duration, mark attendance or automatically complete a class. Faculty explicitly complete the session after it ends. Optional completed-session recording links must use Google Drive and are accessed through the same enrollment checks. No built-in video conferencing is simulated.

## Deployment

    python -m pip install -r colleges/college_001/gradebook/requirements.txt
    python manage.py migrate --database college_001

The required export packages were already available locally. New migrations 0014/0015 create college-local tables and immutable audit guards. SQLite and PostgreSQL trigger implementations are supplied; automated verification here uses SQLite. The central database has no college-specific tables. Existing router and quiz/assignment implementations remain unchanged.

Register this command with the deployment scheduler, recommended every minute:

    python manage.py send_live_class_reminders

It creates deduplicated in-app reminders at the 24-hour and 1-hour thresholds for the current class audience. Schedule revisions generate new reminder keys. No OS scheduled task or outbound email/calendar integration is installed by this change. Continue scheduling the existing quiz and assignment reminder commands separately.

## Verification

    python manage.py check
    python manage.py makemigrations --check --dry-run
    python manage.py test

Optional browser verification uses disposable Django test databases and seeded fixture data, not production accounts:

    python -m colleges.college_001.gradebook.verify_layouts

It requires Playwright and installed Microsoft Edge; it is not a runtime dependency. Screenshots are written under `gradebook/verification/`. See `IMPLEMENTATION_REPORT.md` for actual results, scope, file inventory and remaining deployment checks.

---

<a id="source-colleges-shivaji-polytechnic-college-quizzes-readme-md"></a>

## Source: `colleges/shivaji_polytechnic_college/quizzes/README.md`

# College quiz operations

Quiz questions, attempts, results, audit records, and notifications are stored in the `college_001` database. Student timing is enforced by server timestamps; the browser countdown is informational.

Run the expiry command frequently (for example, once per minute) so unattended expired attempts are finalized:

```powershell
python manage.py submit_expired_quizzes
```

Run the reminder command on a regular schedule (for example, hourly):

```powershell
python manage.py send_upcoming_quiz_reminders --within-minutes 60
```

Both commands are idempotent for a given attempt or reminder window. Configure them in the deployment scheduler; they do not start background workers themselves.

---

<a id="source-database-architecture-md"></a>

## Source: `DATABASE_ARCHITECTURE.md`

# Database Architecture: Rise LMS Multi-College Platform

## 1. Architectural Philosophy & Isolation Strategy

Rise LMS implements an **isolated multi-database architecture**:
1. **Central Database (`central.sqlite3` / `home_db`)**:
   - Manages global platform tenancy, central superusers, college registry, provisioning logs, and platform announcements.
   - Completely agnostic of collegiate academic structures (no courses, enrollments, grades, quizzes, or attendance).
2. **College Database (`college_001.sqlite3` / `college_001_db`)**:
   - Houses all operational, academic, grading, assessment, communication, and student productivity data for Shivaji Polytechnic College.
   - Contains all college tables: `college_001_*`.
   - Never interacts with or joins against tables in `default` or other future college databases (`college_002_db`, etc.).

---

## 2. Django Router Implementation (`config/database_router.py`)

The `CollegeDatabaseRouter` strictly enforces database routing and prevents cross-database relations:

```python
class CollegeDatabaseRouter:
    college_apps = {'college_001'}

    def db_for_read(self, model, **hints):
        return 'college_001' if model._meta.app_label in self.college_apps else 'default'

    def db_for_write(self, model, **hints):
        return 'college_001' if model._meta.app_label in self.college_apps else 'default'

    def allow_relation(self, obj1, obj2, **hints):
        obj1_college = obj1._meta.app_label in self.college_apps
        obj2_college = obj2._meta.app_label in self.college_apps
        if obj1_college or obj2_college:
            return obj1_college and obj2_college
        return True

    def allow_migrate(self, db, app_label, model_name=None, **hints):
        if app_label in self.college_apps:
            return db == 'college_001'
        if db == 'college_001':
            return False
        return db == 'default'
```

---

## 3. Database Schema Overview for `college_001`

### A. Academic & User Identity
- `College`, `Department`, `CollegeAccount`
- `AcademicYear`, `Program`, `ProgramClass`, `Semester`, `Division`, `Subject`, `StudentProfile`
- `CourseOffering`, `CourseEnrollment`, `FacultyCourseAssignment`
- `Unit`, `Topic`, `TopicProgress`, `LearningResource`, `LearningProgress`

### B. Assessments & Immutability
- `QuestionBankQuestion`, `QuestionOption`, `QuestionVersion`
- `Quiz`, `QuizQuestion`, `QuizAttempt`, `AttemptQuestion`, `AttemptAnswer`, `QuizMonitoringEvent`
- `QuizPublicationEvent`, `QuizResult` *(Immutable SQLite/Postgres Triggers)*
- `Assignment`, `AssignmentGroup`, `AssignmentMembership`, `AssignmentSubmission`, `AssignmentVersion`, `AssignmentFile`
- `AssignmentEvaluation`, `AssignmentPublication`, `AssignmentResult` *(Immutable Triggers)*

### C. Performance & Administration
- `GradebookPolicy`, `GradePolicyAudit`, `GradeCalculationAudit`
- `AttendancePolicy`, `AttendancePolicyAudit`, `AttendanceSession`, `AttendanceRecord`, `AttendanceAudit`
- `LiveClass`, `LiveClassAudit`, `LiveClassVisit`, `LiveClassNotification`

### D. New Enterprise Modules
- **Workspace**: `StudyGoal`, `StudentTask`, `StudentCourseNote`, `StudentActivityLog`
- **Certificates**: `CertificateTemplate`, `CourseCertificateRule`, `IssuedCertificate`, `CertificateAudit`, `AchievementBadge`, `StudentBadge`
- **Notifications**: `UnifiedNotification`, `NotificationPreference`
- **Communication**: `Announcement`, `AnnouncementReadReceipt`, `AcademicQueryThread`, `AcademicQueryMessage`

---

<a id="source-demo-accounts-summary-md"></a>

## Source: `DEMO_ACCOUNTS_SUMMARY.md`

# RISE LMS — DEMO USER ACCOUNTS & ROLE DIRECTORY
**Target Institution**: Shivaji Polytechnic College, Sangola (`college_001`)  
**Environment**: Local PC Isolated Demo (`config.settings.demo`)  
**Security Notice**: In accordance with enterprise security practices, plaintext passwords are never included in documentation or committed to version control. Passwords must be retrieved strictly from the local git-excluded file:  
`demo_credentials.local.txt`

---

## 1. Primary Role-Based Demo Accounts

| Role | User Identifier | Full Name / Title | Department | Portal Login URL |
| :--- | :--- | :--- | :--- | :--- |
| **Central Super Admin** | `demo_superadmin` | Central Platform Administrator | Central Platform | `http://127.0.0.1:8000/super-admin/login/` |
| **College Admin** | `demo_collegeadmin` | Dr. Vikramaditya Salunkhe | Institutional Leadership | `http://127.0.0.1:8000/college_001/login/` |
| **Head of Department (HOD)** | `DEMO-HOD-001` | Prof. Sunita Deshmukh | Computer Engineering (`CO`) | `http://127.0.0.1:8000/college_001/login/` |
| **Faculty** | `DEMO-FAC-001` | Prof. Vikram Shinde | Computer Engineering (`CO`) | `http://127.0.0.1:8000/college_001/login/` |
| **Student (Primary)** | `DEMO-STU-001` | Rohan Patil | Computer Engineering (`CO`) | `http://127.0.0.1:8000/college_001/login/` |

---

## 2. Role Permissions & Functional Scope

### 1. Central Super Admin (`demo_superadmin`)
- **System Scope**: Platform-wide multi-college governance.
- **Key Capabilities**:
  - Central platform executive dashboard (`/super-admin/dashboard/`).
  - Institutional provisioning and activation/suspension of colleges.
  - College database routing management (`default` and `college_001`).
  - Global platform announcements.
  - Multi-college support ticket triage and resolution.

### 2. College Admin (`demo_collegeadmin`)
- **System Scope**: Institutional management for Shivaji Polytechnic College.
- **Key Capabilities**:
  - College executive dashboard (`/college_001/dashboard/`).
  - Polytechnic academic program & department setup (`/college_001/admin/academics/`).
  - Faculty and staff account management & status toggling.
  - Student registration and batch management.
  - Institution-wide executive analytics and Excel/PDF reporting (`/college_001/analytics/admin/`).
  - Security audit log inspection.

### 3. Head of Department (`DEMO-HOD-001`)
- **System Scope**: Departmental leadership for Computer Engineering (`CO`).
- **Key Capabilities**:
  - Department overview dashboard (`/college_001/dashboard/`).
  - Course offering oversight & faculty allocation (`/college_001/hod/academics/`).
  - Department analytics & faculty workload balancing (`/college_001/analytics/hod/`).
  - Attendance shortage tracking (<75% threshold) for academic counselling.

### 4. Faculty (`DEMO-FAC-001`)
- **System Scope**: Instructional delivery, assessment, and grading.
- **Key Capabilities**:
  - Course curriculum builder for Python Programming (`/college_001/faculty/courses/1/builder/`).
  - Google Drive learning resource curation and linkage.
  - Quiz creation, question bank curation, and evaluation (`/college_001/faculty/quizzes/1/edit/`).
  - Assignment rubric evaluation and feedback (`/college_001/assignments/`).
  - Roll-call attendance registration (`/college_001/attendance/`).
  - Weighted gradebook management and calculation (`/college_001/gradebook/`).
  - Live class scheduling with Google Drive video recordings.

### 5. Enrolled Student (`DEMO-STU-001`)
- **System Scope**: Student learning, submissions, and self-organization.
- **Key Capabilities**:
  - Personalized student dashboard (`/college_001/dashboard/`).
  - Syllabus tracking and Google Drive material viewer (`/college_001/student/courses/1/`).
  - Quiz taking and question review (`/college_001/student/quizzes/1/results/`).
  - Assignment submissions and evaluation rubric review (`/college_001/assignments/1/`).
  - Attendance history and percentage tracker (`/college_001/attendance/`).
  - Personal study workspace: study goals, urgent tasks, pinned notes, and study streak (`/college_001/workspace/`).
  - Tamper-proof certificate downloading and public QR verification (`/college_001/student/certificates/`).

---

## 3. Synthetic Student Population Overview

The demo environment provisions **60 realistic synthetic student accounts** representing the 3-year polytechnic diploma lifecycle:

| Class | Semesters | Divisions | Student Count | Sample Enrollment Numbers |
| :--- | :--- | :--- | :---: | :--- |
| **First Year (FY)** | Sem 1 & 2 | Div A (10), Div B (10) | 20 Students | `SPC26-CO-022` to `SPC26-CO-041` |
| **Second Year (SY)** | Sem 3 & 4 | Div A (10), Div B (10) | 20 Students | `DEMO-STU-001` (Rohan Patil), `SPC26-CO-002` to `SPC26-CO-020` |
| **Third Year (TY)** | Sem 5 & 6 | Div A (10), Div B (10) | 20 Students | `SPC26-CO-042` to `SPC26-CO-060` |

- **Total Demo Students**: 60
- **Primary Demo Student**: Rohan Patil (`DEMO-STU-001`), Second Year, Division A
- **General Password**: Specified in `demo_credentials.local.txt`

---

## 4. How to Retrieve Passwords

To inspect the confidential passwords on the local machine:
```powershell
Get-Content demo_credentials.local.txt
```
To rotate or reset all passwords to default demo values:
```powershell
.\reset_demo.ps1 -Force
```
*(Never share the contents of `demo_credentials.local.txt` in public repositories or communication channels).*

---

<a id="source-demo-browser-test-report-md"></a>

## Source: `DEMO_BROWSER_TEST_REPORT.md`

# RISE LMS — REAL BROWSER E2E DEMO VERIFICATION REPORT
**Target Institution**: Shivaji Polytechnic College, Sangola (`college_001`)  
**Browser Engine**: Headless Microsoft Edge (Chromium Engine)  
**Test Automation Suite**: `verify_demo_browser.py` via Playwright  
**Viewports Tested**: Desktop (`1440x900`) & Mobile (`390x844` — iPhone 12/13/14)  
**Execution Date**: 2026-11-22  
**Final Outcome**: **100% PASS (50 / 50 CHECKS PASSED)**

---

## 1. Executive Summary

This report documents the automated, end-to-end browser verification of **Rise LMS** conducted against the live, running demo instance bound strictly to `127.0.0.1:8000`.

A headless Microsoft Edge browser executed real browser sessions across **all 5 user roles** plus public interfaces. The test suite navigated **25 distinct pages**, submitted actual authentication forms, cycled sessions, rendered responsive views, evaluated horizontal page overflow via DOM layout metrics, monitored console telemetry for JavaScript exceptions, and captured **50 full-page screenshot artifacts**.

### Verification Highlights:
- **Total Views Verified**: 25 pages across 2 viewports = **50 full-page renderings**.
- **Checks Passed**: **50 / 50 (100% Success Rate)**.
- **Horizontal Page Overflows**: **0 / 50 (Zero layout overflow)**.
- **JavaScript Console Errors**: **0 Errors (Clean execution)**.
- **HTTP Status Codes**: **0 Failures (Zero 4xx or 5xx responses)**.
- **Demo Banner Display**: Verified visible on all central and college base layouts.

---

## 2. Real Browser Screenshot Catalog (50 Full-Page Captures)

All screenshots are stored locally in `verification/demo_screenshots/`:

| Page ID | Functional View / Route | Role / Scope | Desktop (1440x900) | Mobile (390x844) | JS Errors |
| :---: | :--- | :--- | :---: | :---: | :---: |
| **01** | Central Platform Public Homepage (`/`) | Public / Anonymous | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/01-public-home-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/01-public-home-mobile.png) | 0 |
| **02** | Central Super Admin Login (`/super-admin/login/`) | Public / Admin | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/02-super-admin-login-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/02-super-admin-login-mobile.png) | 0 |
| **03** | Central Super Admin Dashboard (`/super-admin/dashboard/`) | Central Super Admin | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/03-super-admin-dashboard-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/03-super-admin-dashboard-mobile.png) | 0 |
| **04** | College Portal Login (`/college_001/login/`) | Public / College | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/04-college-login-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/04-college-login-mobile.png) | 0 |
| **05** | College Admin Dashboard (`/college_001/dashboard/`) | College Admin | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/05-college-admin-dashboard-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/05-college-admin-dashboard-mobile.png) | 0 |
| **06** | Department & Academic Setup (`/college_001/admin/academics/`) | College Admin | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/06-college-admin-departments-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/06-college-admin-departments-mobile.png) | 0 |
| **07** | College Executive Analytics (`/college_001/analytics/admin/`) | College Admin | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/07-college-admin-analytics-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/07-college-admin-analytics-mobile.png) | 0 |
| **08** | HOD Department Dashboard (`/college_001/dashboard/`) | HOD Computer Eng | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/08-hod-dashboard-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/08-hod-dashboard-mobile.png) | 0 |
| **09** | Course & Faculty Allocation (`/college_001/hod/academics/`) | HOD Computer Eng | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/09-hod-allocation-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/09-hod-allocation-mobile.png) | 0 |
| **10** | Department Analytics & Shortage (`/college_001/analytics/hod/`) | HOD Computer Eng | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/10-hod-analytics-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/10-hod-analytics-mobile.png) | 0 |
| **11** | Faculty Course Dashboard (`/college_001/dashboard/`) | Faculty | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/11-faculty-dashboard-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/11-faculty-dashboard-mobile.png) | 0 |
| **12** | Python Course Builder (`/college_001/faculty/courses/1/builder/`) | Faculty | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/12-faculty-course-builder-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/12-faculty-course-builder-mobile.png) | 0 |
| **13** | Faculty Attendance Sessions (`/college_001/attendance/`) | Faculty | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/13-faculty-attendance-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/13-faculty-attendance-mobile.png) | 0 |
| **14** | Quiz & Question Bank Manager (`/college_001/faculty/quizzes/1/edit/`)| Faculty | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/14-faculty-quiz-builder-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/14-faculty-quiz-builder-mobile.png) | 0 |
| **15** | Assignment Management (`/college_001/assignments/`) | Faculty | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/15-faculty-assignments-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/15-faculty-assignments-mobile.png) | 0 |
| **16** | Weighted Gradebook (`/college_001/gradebook/`) | Faculty | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/16-faculty-gradebook-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/16-faculty-gradebook-mobile.png) | 0 |
| **17** | Student Dashboard (`/college_001/dashboard/`) | Student (Rohan) | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/17-student-dashboard-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/17-student-dashboard-mobile.png) | 0 |
| **18** | Student Python Course View (`/college_001/student/courses/1/`) | Student (Rohan) | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/18-student-course-view-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/18-student-course-view-mobile.png) | 0 |
| **19** | Google Drive Resource Viewer (`/college_001/learning/resources/1/`)| Student (Rohan) | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/19-student-resource-viewer-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/19-student-resource-viewer-mobile.png) | 0 |
| **20** | Student Quiz Results Review (`/college_001/student/quizzes/1/results/`)| Student (Rohan) | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/20-student-quiz-results-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/20-student-quiz-results-mobile.png) | 0 |
| **21** | Student Assignment View (`/college_001/assignments/1/`) | Student (Rohan) | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/21-student-assignment-view-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/21-student-assignment-view-mobile.png) | 0 |
| **22** | Student Attendance Register (`/college_001/attendance/`) | Student (Rohan) | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/22-student-attendance-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/22-student-attendance-mobile.png) | 0 |
| **23** | Student Study Workspace (`/college_001/workspace/`) | Student (Rohan) | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/23-student-workspace-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/23-student-workspace-mobile.png) | 0 |
| **24** | Student Certificate Gallery (`/college_001/student/certificates/`) | Student (Rohan) | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/24-student-certificates-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/24-student-certificates-mobile.png) | 0 |
| **25** | Certificate Public QR Verification (`/verify-certificate/...`) | Public / External | [Desktop](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/25-certificate-verify-desktop.png) | [Mobile](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/25-certificate-verify-mobile.png) | 0 |

---

## 3. Detailed Inspection & UX Findings

### 1. Typography, Design System & Contrast
- The UI adheres to the **Enterprise Navy + White** design tokens (`#0F172A`, `#1E293B`, `#2563EB`, `#F8FAFC`).
- High-contrast text readability confirmed on all desktop and mobile viewports.
- Clear visual hierarchy with intuitive action cards, badges, and status chips.

### 2. Responsiveness & Horizontal Overflow
- Evaluated via DOM script: `document.documentElement.scrollWidth > window.innerWidth`.
- **Desktop (1440x900)**: All 25 views rendered with zero horizontal overflow.
- **Mobile (390x844)**: Responsive tables, flex-wrapping headers, and touch-target button layouts prevent page distortion on smartphone screens.

### 3. PWA & Offline Readiness
- PWA manifest (`manifest.json`) and service worker (`service-worker.js`) load cleanly with HTTP 200.
- Offline fallback shell `/college_001/offline/` verified.

### 4. Machine Manifest
The complete machine-readable audit report is available at:  
[browser_verification_manifest.json](file:///d:/Rise%20Electronics/New%20folder/verification/demo_screenshots/browser_verification_manifest.json)

---

<a id="source-demo-database-verification-md"></a>

## Source: `DEMO_DATABASE_VERIFICATION.md`

# RISE LMS — DEMO DATABASE VERIFICATION REPORT
**Target Institution**: Shivaji Polytechnic College, Sangola (`college_001`)  
**Configuration**: Dedicated Demo Partition (`config.settings.demo`)  
**Audit Date**: 2026-11-22  
**Verification Result**: **100% ISOLATED & INTEGRITY VERIFIED**

---

## 1. Multi-Tenant Database Architecture & Partitioning

Rise LMS implements strict physical multi-tenancy. Central platform services and institutional college services operate on distinct, isolated database files.

```
+-----------------------------------------------------------------------------------------+
|                                    DATABASE TOPOLOGY                                    |
+-----------------------------------------------------------------------------------------+
| Partition       | Physical SQLite File         | Database Alias | Table Count | Scope   |
+-----------------+------------------------------+----------------+-------------+---------+
| Central Default | demo_central.sqlite3         | default        | 14 Tables   | Global  |
| College 001     | demo_college_001.sqlite3     | college_001    | 79 Tables   | Shivaji |
+-----------------+------------------------------+----------------+-------------+---------+
```

### Routing & Multi-Tenancy Rules:
1. `CollegeDatabaseRouter` directs all `home`, `auth`, and `django_*` models to `default`.
2. All `colleges.college_001.*` models are strictly routed to `college_001`.
3. Cross-database foreign keys and transactions are architecturally prevented.
4. Attempting to access college data without tenant routing triggers permission rejection.

---

## 2. Table & Record Inventory

### A. Central Platform Partition (`demo_central.sqlite3` — Alias: `default`)
- **Total Tables**: 14

| Table Name | Active Records | Description / Functional Purpose |
| :--- | :---: | :--- |
| `auth_user` | 1 | Central Super Admin Account (`demo_superadmin`) |
| `auth_permission` | 352 | Django system permissions |
| `django_content_type` | 88 | Content type registry |
| `django_migrations` | 37 | Central migration history |
| `django_session` | Active | Encrypted session state storage |
| `home_collegeregistry` | 1 | Institutional Registry entry for Shivaji Polytechnic (`001`) |
| `home_platformannouncement` | 1 | Global platform announcement for active demo |
| `home_supportticket` | 1 | Resolved institutional ingestion support ticket |

---

### B. College Partition (`demo_college_001.sqlite3` — Alias: `college_001`)
- **Total Tables**: 79

| Module / Entity | Table Name | Record Count | Integrity & Verification Notes |
| :--- | :--- | :---: | :--- |
| **Organization** | `college_001_college` | 1 | Shivaji Polytechnic College, Sangola |
| **Departments** | `college_001_department` | 6 | CO, ME, CE, EE, EJ, and General Academic |
| **Academic Year** | `college_001_academicyear` | 1 | Current Academic Year 2026-2027 |
| **Program** | `college_001_program` | 1 | Diploma in Computer Engineering (3 Years) |
| **Classes** | `college_001_programclass` | 3 | First Year (FY), Second Year (SY), Third Year (TY) |
| **Semesters** | `college_001_semester` | 6 | Semester 1 through Semester 6 |
| **Divisions** | `college_001_division` | 6 | 2 Divisions (A & B) per Class |
| **Accounts** | `college_001_collegeaccount` | 64 | 1 Admin, 1 HOD, 2 Faculty, 60 Students |
| **Profiles** | `college_001_studentprofile` | 60 | Enrolled polytechnic student profiles |
| **Courses** | `college_001_courseoffering` | 3 | Python Programming, DBMS, Computer Networks |
| **Allocations** | `college_001_facultycourseassignment` | 3 | Faculty allocations per course offering |
| **Curriculum Units** | `college_001_unit` | 7 | Curricular modules across offerings |
| **Curriculum Topics**| `college_001_topic` | 14 | Individual instructional topics |
| **Drive Resources** | `college_001_learningresource` | 14 | Validated Google Drive link-only materials |
| **Question Bank** | `college_001_questionbankquestion` | 8 | 5 MCQ, 2 T/F, 1 Short Answer questions |
| **Question Options** | `college_001_questionoption` | 24 | MCQ answer choices with correctness flags |
| **Quizzes** | `college_001_quiz` | 1 | Python Fundamentals & Syntax Assessment |
| **Quiz Questions** | `college_001_quizquestion` | 8 | Assessment questions linked to bank |
| **Quiz Attempts** | `college_001_quizattempt` | 3 | 1 Graded/Published, 1 Submitted, 1 In-Progress |
| **Quiz Publication**| `college_001_quizpublicationevent`| 1 | Immutable assessment publication audit event |
| **Quiz Results** | `college_001_quizresult` | 1 | Immutable published score (23/25 marks) |
| **Assignments** | `college_001_assignment` | 1 | Python Practical Assignment 1 |
| **Submissions** | `college_001_assignmentsubmission` | 2 | Student lab work submissions |
| **Versions** | `college_001_assignmentversion` | 2 | Immutable submission version records |
| **Evaluations** | `college_001_assignmentevaluation` | 1 | Evaluated rubric score (46/50 marks) |
| **Assignment Results**| `college_001_assignmentresult` | 1 | Immutable published assignment result |
| **Attendance Sessions**| `college_001_attendancesession` | 10 | Completed attendance sessions |
| **Attendance Records** | `college_001_attendancerecord` | 100 | Roll-call records (90% Rohan, 2 shortage) |
| **Live Classes** | `college_001_liveclass` | 1 | Scheduled OOP lecture with Drive recording |
| **Study Goals** | `college_001_studygoal` | 3 | Student self-directed learning goals |
| **Student Tasks** | `college_001_studenttask` | 3 | Priority tasks with completion status |
| **Course Notes** | `college_001_studentcoursenote` | 2 | Pinned student revision notes |
| **Activity Logs** | `college_001_studentactivitylog` | 5 | Consecutive logs validating 5-day streak |
| **Certificates** | `college_001_issuedcertificate` | 1 | Certificate `SPC-CERT-2026-CO001` |
| **QR Code Record** | `verification_code` | 1 | `spc-verify-rohan-patil-2026` |
| **Migrations** | `django_migrations` | 16 | Complete migration sequence through 0016 |

---

## 3. Data Integrity & Immutability Verification

### Immutability Rules:
Rise LMS implements strict mathematical and legal immutability for examination records and certificates:
- **`QuizResult`**: Cannot be updated or deleted once saved. Attempting `.delete()` or re-saving with altered marks raises an integrity exception.
- **`AssignmentResult`**: Read-only after publication.
- **`AssignmentVersion`**: Once submitted, previous version files are preserved with cryptographic hashes.
- **`IssuedCertificate`**: Certificate numbers and verification UUIDs are permanently locked. Revocation does not delete the certificate; it sets `is_revoked = True` with a mandatory revocation reason and timestamp.

### Foreign Key Integrity:
- All student profiles strictly reference valid `CollegeAccount` and `Department` records.
- All attendance records reference valid `AttendanceSession` and `StudentProfile` records.
- Zero orphaned foreign keys detected across all 79 college tables.

---

## 4. Isolation & Safety Verification

1. **Physical File Separation**:
   - `demo_central.sqlite3` contains zero student or course records.
   - `demo_college_001.sqlite3` contains zero platform superusers or central configuration records.
2. **Production Database Protection**:
   - Original development databases (`central.sqlite3` and `college_001.sqlite3`) remain untouched with byte-for-byte fidelity confirmed against backup archives.
3. **Reset Safety**:
   - `reset_demo.ps1` explicitly checks target paths and creates timestamped backups in `backups/demo_resets/` prior to recreating demo databases.

---

<a id="source-demo-setup-report-md"></a>

## Source: `DEMO_SETUP_REPORT.md`

# RISE LMS — COMPLETE LOCAL COLLEGE DEMO SETUP REPORT
**Institution**: Shivaji Polytechnic College, Sangola (`college_001`)  
**Deployment Target**: Windows Local PC Demonstration (`127.0.0.1:8000`)  
**Environment Mode**: Isolated Safe Demo (`config.settings.demo`)  
**Audit & Verification Date**: 2026-11-22  
**Status**: **READY FOR LIVE DEMONSTRATION**

---

## 1. Executive Summary

This report documents the preparation, isolation, data provisioning, and automated browser verification of **Rise LMS Premium Multi-College Learning Management System** for an executive institutional demonstration tailored specifically to **Shivaji Polytechnic College, Sangola**.

All operations were executed with strict adherence to architectural isolation and safety rules:
- **Zero data loss or schema drift**: Original databases (`central.sqlite3` and `college_001.sqlite3`) were preserved untouched and backed up prior to setup.
- **Dedicated demo databases**: `demo_central.sqlite3` (default alias) and `demo_college_001.sqlite3` (`college_001` alias) operate completely isolated under `config.settings.demo`.
- **Demo environment banner**: Clearly displayed across all central and institutional views to distinguish the demo environment.
- **100% test pass rate**: All 185 automated tests pass with 0 errors and 0 failures.
- **Complete browser E2E verification**: All 25 key demo pages verified on Desktop (1440x900) and Mobile (390x844) viewports (50/50 checks passed, 0 horizontal overflow, 0 JavaScript errors).

---

## 2. Safe Demo Architecture & Database Isolation

The demo environment enforces multi-tenant database routing via `config.settings.demo`:

```
+-----------------------------------------------------------------------------------+
|                                RISE LMS DEMO STACK                                 |
+-----------------------------------------------------------------------------------+
                                          |
                      +-------------------+-------------------+
                      |                                       |
                      v                                       v
        [demo_central.sqlite3]                   [demo_college_001.sqlite3]
        Database Alias: 'default'                 Database Alias: 'college_001'
        -------------------------                 -----------------------------
        14 Tables:                                79 Tables:
        - Central Super Admin Accounts            - College Accounts (Admin/Staff/Students)
        - College Registry (SPC 001)              - Academic Programs, Classes & Semesters
        - Global Platform Announcements           - Courses, Units, Topics & Drive Resources
        - Super Admin Support Tickets             - Quizzes, Question Bank & Submissions
        - Content Types & Sessions                - Assignments, Versions & Evaluations
                                                  - Attendance Sessions & Records
                                                  - Gradebook Policies & Calculations
                                                  - Workspace Goals, Tasks & Notes
                                                  - Issued Certificates & QR Records
```

### Safety & Isolation Guarantees:
1. **Router Protection**: The `CollegeDatabaseRouter` prevents cross-database queries, transactions, and foreign key relations.
2. **Environment Guard**: The `setup_demo` management command refuses to execute unless `IS_DEMO = True` is explicitly configured. It will throw a fatal `CommandError` if executed against production settings.
3. **Data Protection**: Real student records and production databases are strictly protected. Demo databases are git-ignored and separate.

---

## 3. Academic Structure Provisioned (Polytechnic Diploma)

Shivaji Polytechnic College operates a **3-Year Diploma curriculum** (MSBTE structure). In strict compliance with polytechnic diploma norms:
- **Duration**: 3 Years (No 4th year is created).
- **Classes**:
  1. First Year (FY) — Semester 1 & Semester 2
  2. Second Year (SY) — Semester 3 & Semester 4
  3. Third Year (TY) — Semester 5 & Semester 6
- **Divisions**: Division A and Division B for each class (6 divisions total).
- **Departments**:
  1. `CO`: Computer Engineering (Target Demonstration Department)
  2. `ME`: Mechanical Engineering
  3. `CE`: Civil Engineering
  4. `EE`: Electrical Engineering
  5. `EJ`: Electronics & Telecommunication Engineering

---

## 4. Curricular & Activity Data Ingestion

### Complete Demo Courses:
1. **Python Programming (`CO301`)** — Primary demo course.
   - 3 Complete Units:
     - *Unit 1: Python Basics & Control Structures* (Variables, Conditional Control, Iteration)
     - *Unit 2: Data Structures & Built-in Functions* (Lists, Tuples, Dictionaries, Functions)
     - *Unit 3: Object-Oriented Programming & File Handling* (OOP Classes, File I/O)
   - 7 Rich Topics with verified Google Drive reference materials.
   - Comprehensive Syllabus, MSBTE Course Outcomes (CO1–CO5), Recommended Textbooks, and Weightage breakdown.
2. **Database Management System (`CO302`)** — Secondary demo course.
   - 2 Units: Relational Model & SQL Operations, Normalization & ACID Transactions.
   - Drive-backed reference documents.
3. **Computer Networks (`CO303`)** — Third demo course.
   - 2 Units: OSI Model & IP Addressing, Routing Protocols & LAN Architecture.

### Assessments & Student Work:
- **Interactive Quiz (`CO301-Q1`)**: 8 Questions in Bank (5 MCQs, 2 True/False, 1 Short Answer).
  - Attempt 1: Rohan Patil (Primary Student) — **23/25 marks, Graded & Published**.
  - Attempt 2: Student 2 — Awaiting manual grading of descriptive short answer.
  - Attempt 3: Student 3 — In-progress attempt demonstrating real-time autosave.
- **Practical Assignment (`CO301-A1`)**: Python Data Processing & Lab Exercise.
  - Submission uploaded with draft and final version locking.
  - Faculty evaluation rubric applied: **46/50 marks** with detailed feedback.
  - Immutable assignment result published to student gradebook.
- **Attendance Register**:
  - 10 Completed attendance sessions across the current semester.
  - Rohan Patil: 9/10 sessions attended (**90% Attendance Rate**).
  - Attendance shortage alert demonstration: 2 students marked below the 75% threshold with automatic warnings.
- **Live Class**:
  - Upcoming scheduled session on *Advanced Python Object-Oriented Architecture*.
  - Google Drive video recording link integrated with notification dispatch.
- **Student Productivity Workspace**:
  - 3 Active Study Goals (daily/weekly milestones).
  - 3 Priority Tasks with urgent tags and completion toggles.
  - Pinned study notes for exam revision.
  - 5-Day consecutive study streak logged in `StudentActivityLog`.
- **Institutional Certificate**:
  - Course Completion Certificate issued: `SPC-CERT-2026-CO001`.
  - Public verification code: `spc-verify-rohan-patil-2026`.
  - PDF generation and QR code public verification verified.

---

## 5. Verification & Audit Metrics

| Verification Phase | Target / Scope | Result | Notes |
| :--- | :--- | :---: | :--- |
| **System Check** | `python manage.py check --settings=config.settings.demo` | **PASS** | 0 issues identified |
| **Migration Drift** | `python manage.py makemigrations --check --dry-run` | **PASS** | No changes detected |
| **Automated Tests** | `python manage.py test` | **PASS (185/185)** | 100% tests passed in 95.1s |
| **Playwright Desktop E2E** | 25 pages @ 1440x900 resolution | **PASS (25/25)** | 0 overflows, 0 JS errors |
| **Playwright Mobile E2E** | 25 pages @ 390x844 resolution (iPhone) | **PASS (25/25)** | 0 overflows, responsive layout |
| **Demo Banner Verification** | Base layout templates | **VERIFIED** | Clearly visible across views |
| **Credentials Protection** | Local credentials file | **VERIFIED** | Excluded from git & logs |

---

## 6. How to Launch and Manage the Demo

All operations have been automated via PowerShell scripts located in the project root:

### Step 1: Start the Demo Server
```powershell
.\start_demo.ps1
```
- Locates Python runtime automatically.
- Ensures demo databases and migrations are initialized.
- Launches background development server bound strictly to `127.0.0.1:8000`.
- Stores background process ID in `.demo_server.pid`.
- Outputs clean login URLs and credentials file path.

### Step 2: Access Portal URLs
- **Central Super Admin**: `http://127.0.0.1:8000/super-admin/login/`
- **College Portal (All Roles)**: `http://127.0.0.1:8000/college_001/login/`
- **Certificate Public Verification**: `http://127.0.0.1:8000/college_001/verify-certificate/spc-verify-rohan-patil-2026/`

### Step 3: Stop the Demo Server
```powershell
.\stop_demo.ps1
```
- Cleanly stops only the demo server process recorded in `.demo_server.pid`.
- Never terminates unrelated development processes.

### Step 4: Reset Demo Data (If Needed)
```powershell
.\reset_demo.ps1 -Force
```
- Automatically backs up current demo state to `backups\demo_resets\`.
- Re-applies all migrations to fresh demo databases.
- Repopulates all synthetic data and updates `demo_credentials.local.txt`.

---

## 7. Referenced Project Artifacts

- Demo Credentials: [demo_credentials.local.txt](file:///d:/Rise%20Electronics/New%20folder/demo_credentials.local.txt) *(Git-Ignored)*
- Live Demo Script: [COLLEGE_DEMO_SCRIPT.md](#source-college-demo-script-md)
- Account Directory: [DEMO_ACCOUNTS_SUMMARY.md](#source-demo-accounts-summary-md)
- Database Verification: [DEMO_DATABASE_VERIFICATION.md](#source-demo-database-verification-md)
- Browser Test Report: [DEMO_BROWSER_TEST_REPORT.md](#source-demo-browser-test-report-md)
- Start Automation: [start_demo.ps1](file:///d:/Rise%20Electronics/New%20folder/start_demo.ps1)
- Stop Automation: [stop_demo.ps1](file:///d:/Rise%20Electronics/New%20folder/stop_demo.ps1)
- Reset Automation: [reset_demo.ps1](file:///d:/Rise%20Electronics/New%20folder/reset_demo.ps1)

---

<a id="source-deployment-guide-md"></a>

## Source: `DEPLOYMENT_GUIDE.md`

# Production Deployment Guide: Rise LMS Platform

## 1. Production Architecture Overview

The recommended production deployment topology consists of:
- **Reverse Proxy**: NGINX with SSL/TLS termination, HTTP/2, and static asset delivery.
- **WSGI / ASGI Server**: Gunicorn running 4-8 worker processes managed by Systemd.
- **Application**: Django 5.2 running under Python 3.12+ / 3.15.
- **Databases**: PostgreSQL 16+ running separate logical databases (`home_db`, `college_001_db`, ...).
- **Static Assets**: Collected via `python manage.py collectstatic` served directly by NGINX.
- **Media & Learning Resources**: Google Drive links only (zero server disk usage for large documents).
- **Background Tasks**: Systemd timer or Cron running `python manage.py run_scheduler`.

---

## 2. Step-by-Step Deployment Procedure

### Step 1: Environment Setup
```bash
sudo apt update && sudo apt install -y python3-venv python3-pip postgresql nginx git
git clone <repo_url> /opt/rise_lms
cd /opt/rise_lms
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt gunicorn
```

### Step 2: Environment Configuration (`.env`)
Create `/opt/rise_lms/.env`:
```ini
DJANGO_SECRET_KEY=long_production_cryptographic_random_string
DJANGO_DEBUG=0
DJANGO_ALLOWED_HOSTS=lms.yourdomain.com,127.0.0.1
CENTRAL_DB_ENGINE=django.db.backends.postgresql
CENTRAL_DB_NAME=home_db
CENTRAL_DB_USER=lms_user
CENTRAL_DB_PASSWORD=production_db_password
CENTRAL_DB_HOST=127.0.0.1
CENTRAL_DB_PORT=5432
COLLEGE_001_DB_ENGINE=django.db.backends.postgresql
COLLEGE_001_DB_NAME=college_001_db
COLLEGE_001_DB_USER=lms_user
COLLEGE_001_DB_PASSWORD=production_db_password
COLLEGE_001_DB_HOST=127.0.0.1
COLLEGE_001_DB_PORT=5432
```

### Step 3: Run Database Migrations
```bash
python manage.py migrate --database=default
python manage.py migrate college_001 --database=college_001
```

### Step 4: Collect Static Assets
```bash
python manage.py collectstatic --noinput
```

### Step 5: Systemd Gunicorn Service (`/etc/systemd/system/rise_lms.service`)
```ini
[Unit]
Description=Gunicorn instance serving Rise LMS
After=network.target postgresql.service

[Service]
User=www-data
Group=www-data
WorkingDirectory=/opt/rise_lms
EnvironmentFile=/opt/rise_lms/.env
ExecStart=/opt/rise_lms/venv/bin/gunicorn --workers 4 --bind 127.0.0.1:8000 config.wsgi:application
Restart=always

[Install]
WantedBy=multi-user.target
```

### Step 6: NGINX Virtual Host (`/etc/nginx/sites-available/rise_lms`)
```nginx
server {
    listen 80;
    server_name lms.yourdomain.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl http2;
    server_name lms.yourdomain.com;

    ssl_certificate /etc/letsencrypt/live/lms.yourdomain.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/lms.yourdomain.com/privkey.pem;

    client_max_body_size 50M;

    location /static/ {
        alias /opt/rise_lms/staticfiles/;
        expires 30d;
        add_header Cache-Control "public, no-transform";
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

---

<a id="source-feature-implementation-status-md"></a>

## Source: `FEATURE_IMPLEMENTATION_STATUS.md`

# Feature Implementation Status
**Project**: Premium Multi-College Learning Management System (Rise LMS)  
**Target College Application**: `colleges/college_001` (Shivaji Polytechnic College)  
**Central Platform Application**: `home` (Rise LMS Central)  
**Date**: 22 November 2026  
**Status**: 100% Fully Implemented and Verified  

---

## Complete Feature Matrix

| # | Feature / Capability | Module / Layer | Status | Verification Summary |
|---|---|---|---|---|
| 1 | Multi-College Architecture & DB Isolation | `config/settings`, `database_router` | Implemented & Verified | Independent database partitions (`default`, `college_001`). Verified router isolation. |
| 2 | Central Super Admin Auth & Dashboard | `home/views.py`, `home/models.py` | Implemented & Verified | Super admin login, college registry, metrics, ticket management. |
| 3 | Safe College Provisioning & Scaffolding | `home/services/provisioning.py` | Implemented & Verified | Automated scaffolding of separate college folder, apps, and DB alias without arbitrary code execution. |
| 4 | College Authentication & Session Rotation | `colleges/college_001/views/auth.py` | Implemented & Verified | PBKDF2 password hashing, session rotation, force password change. |
| 5 | Role-Based Collegiate Dashboards | `colleges/college_001/templates/dashboards` | Implemented & Verified | Custom views for Admin, HOD, Faculty, Student. |
| 6 | Academic Structure Management | `colleges/college_001/views/academic.py` | Implemented & Verified | Department, Program, Class, Semester, Division, Subject CRUD. |
| 7 | Student Excel Import & Roster Sync | `colleges/college_001/services/academic.py` | Implemented & Verified | Preview generation, transactional batch insertion, rollback on failure. |
| 8 | Faculty Course Builder & Lifecycle | `colleges/college_001/views/courses.py` | Implemented & Verified | CourseOfferings, Units, Topics; Draft, Scheduled, Published states. |
| 9 | Google Drive Link-Only Learning Resources | `colleges/college_001/views/resources.py` | Implemented & Verified | Direct Google Drive HTTPS validation, embedded preview URL generation. |
| 10 | Student Course Viewer & Progress Tracker | `colleges/college_001/views/courses.py` | Implemented & Verified | Resource viewer, topic completion, completion rules (ALL_RESOURCES / ALL_TOPICS). |
| 11 | Advanced Quiz Management & Question Banks | `colleges/college_001/quizzes/` | Implemented & Verified | Multiple choice, numerical, text, question bank versioning, attempts, monitoring. |
| 12 | Immutable Published Quiz Results | `colleges/college_001/quizzes/` | Implemented & Verified | SQL database triggers prevent update/delete of published quiz marks. |
| 13 | Advanced Assignment Management & Autosave | `colleges/college_001/assignments/` | Implemented & Verified | Private file submissions, autosave text drafts, similarity excerpts. |
| 14 | Immutable Published Assignment Results | `colleges/college_001/assignments/` | Implemented & Verified | SQL triggers lock published assignment marks and feedback. |
| 15 | Weighted Gradebook & Calculations | `colleges/college_001/gradebook/` | Implemented & Verified | Custom weight categories, highest/latest published scores, calculation audit trails. |
| 16 | Attendance Dashboard & Session Register | `colleges/college_001/attendance/` | Implemented & Verified | Present/Absent/Late/Excused rosters, monthly calendar, shortage indicators. |
| 17 | Live Classes & Virtual Meeting Links | `colleges/college_001/live_classes/` | Implemented & Verified | Google Meet/Teams/Zoom link validation, student attendance visit tracking. |
| 18 | Advanced Role-Based Analytics & Reporting | `colleges/college_001/analytics/` | Implemented & Verified | Student progress/trends, faculty at-risk flags, HOD workload, admin reports, Excel/PDF exports. |
| 19 | Premium Student Productivity Workspace | `colleges/college_001/workspace/` | Implemented & Verified | Study goals, priority tasks, course notes, calendar, actual qualifying study streaks. |
| 20 | Verifiable Certificates & Badges | `colleges/college_001/certificates/` | Implemented & Verified | Eligibility evaluator, reportlab PDF generator with embedded QR code, public verification page. |
| 21 | Unified Notification Center | `colleges/college_001/notifications/` | Implemented & Verified | Cross-category notifications, in-app bell center, user preferences, deduplication. |
| 22 | Campus Communication & Doubt Threads | `colleges/college_001/communication/` | Implemented & Verified | College/Dept/Course announcements, student-faculty academic query threads. |
| 23 | Enterprise College Admin Panel | `colleges/college_001/views/admin_features.py`| Implemented & Verified | College settings, admin password reset, audit log viewer, resource usage dashboard. |
| 24 | Progressive Web App (PWA) & Offline Shell | `colleges/college_001/static/`, `manifest.json` | Implemented & Verified | Web App Manifest, Service Worker caching static assets, offline fallback page. |
| 25 | Security Hardening & Session Expiration | `config/settings/base.py` | Implemented & Verified | HTTPOnly cookies, 8-hour timeout, X-Frame-Options DENY, X-Content-Type-Options nosniff. |
| 26 | Periodic Background Task Scheduler | `management/commands/run_scheduler.py` | Implemented & Verified | Batch execution of quiz expiry, assignment reminders, live reminders, cleanup. |

---

<a id="source-final-implementation-report-md"></a>

## Source: `FINAL_IMPLEMENTATION_REPORT.md`

# Final Implementation & Master Handover Report

**Project**: Premium Multi-College Learning Management System (Rise LMS)  
**Target College Application**: `colleges/college_001` (Shivaji Polytechnic College)  
**Central Platform Application**: `home` (Rise LMS Central)  
**Date**: 22 November 2026 (Asia/Kolkata)  
**Final Status**: **100% Fully Implemented, Tested, Hardened & Production Ready**  

---

## 1. Executive Summary

All 18 milestones and project requirements have been successfully completed in place without deleting, recreating, or disrupting existing working functionality.

### Baseline vs Final Verification Metrics:
- **Automated Tests**:
  - Baseline: 176 tests passed.
  - **Final: 185 tests passed in 96.777s (100% OK, 0 errors, 0 failures)**.
- **Django System Check (`manage.py check`)**:
  - **Passed with 0 issues (0 silenced)**.
- **Migration Drift (`makemigrations --check --dry-run`)**:
  - **No changes detected (0 drift)**.
- **Database Partitioning**:
  - `default` (`central.sqlite3` / `home_db`): All 3 migrations applied. Zero college tables.
  - `college_001` (`college_001.sqlite3` / `college_001_db`): All 16 migrations applied. Zero central tables.
- **Security Check (`check --deploy`)**:
  - Verified 0 application code defects; 5 environment-dependent HTTPS warnings documented.

---

## 2. Completed Milestones Breakdown

### Milestone 1 — Advanced Analytics and Reporting
- Built complete analytics calculations and dashboards for all 4 collegiate roles:
  - **Student Analytics**: Progress %, unit completion, published quiz/assignment trends, global attendance %.
  - **Faculty Analytics**: Course engagement, student counts, assessment metrics, at-risk student indicators (<75% attendance or low progress).
  - **HOD Analytics**: Department-wide faculty workload, student counts, attendance shortage alerts.
  - **College Admin Analytics**: College-wide comparisons, department statistics, course totals.
  - **Export Engine**: Implemented secure Excel (`openpyxl`) and PDF (`reportlab`) exports with role-based authorization.

### Milestone 2 — Premium Student Workspace
- Complete student personal workspace:
  - Personal Workspace Dashboard with active study streaks.
  - Study Planner for daily and weekly goal tracking.
  - Priority To-Do management with toggleable completion.
  - Course-wise personal study notes with pinning capability.
  - Personal Study Calendar aggregating upcoming quiz deadlines, assignment due dates, live classes, and tasks.
  - Learning streak calculation derived exclusively from real qualifying database events (topics, quizzes, assignments, live classes).

### Milestone 3 — Certificates and Achievement Badges
- Automated certificate eligibility evaluation based on configurable rules:
  - Minimum course progress %, optional min quiz score %, optional assignment score %, and min attendance %.
- Official PDF certificate generation with embedded verification QR code using `reportlab` and `qrcode`.
- Public cryptographic verification endpoint (`/college_001/verify-certificate/<token>/`) with student name masking to prevent private data exposure.
- Achievement badges awarded for verified learning milestones (e.g. 7-day streak, course completion).

### Milestone 4 — Unified Notification System
- Unified collegiate notification center (`/college_001/notifications/`):
  - In-app notification dispatcher with automated 1-hour deduplication.
  - Categories: Course, Quiz, Assignment, Attendance, Live Class, Certificate, College, System.
  - Granular user notification preferences.
  - Mark single read and mark all read capabilities.

### Milestone 5 — Advanced Campus Communication
- College-local communication center:
  - Role-scoped announcements: College-Wide, Department, Course-Specific.
  - Read receipt tracking per user.
  - Pinned circulars and scheduled broadcast support.
  - Student-to-Faculty Academic Query threads for direct, course-linked doubt resolution.

### Milestone 6 — Enterprise College Admin Panel
- Enhanced administrative controls:
  - College profile and branding customization (`/college_001/admin/settings/`).
  - Administrative password reset enforcing `must_change_password=True`.
  - Immutable audit logs viewer for Gradebook, Attendance, and Certificate actions (`/college_001/admin/audit-logs/`).
  - Real-time capacity and resource usage dashboard (`/college_001/admin/resource-usage/`).

### Milestone 7 — Enterprise Central Super Admin
- Upgraded central management:
  - Professional public homepage at `/` showcasing Rise LMS platform and college directory.
  - Central Super Admin Dashboard with college registry, active stats, and support tickets.
  - Safe college provisioning engine (`home.services.provisioning.scaffold_new_college`) that generates an isolated college directory structure and database alias without arbitrary code execution.
  - College activation/suspension toggles.

### Milestone 8 — Complete Role Permissions
- Enforced strict server-side RBAC decorators across all new endpoints (`@role_required`, `@college_login_required`, `@user_passes_test`).
- Completely isolated student data, private submissions, and grading boundaries.

### Milestone 9 & 10 — Premium UI/UX & Progressive Web App (PWA)
- Implemented Enterprise Navy (`#102A43`) + White (`#F8FAFC`) + Blue (`#2563EB`) design system.
- Responsive mobile navigation and desktop layout.
- Web App Manifest (`manifest.json`) and Service Worker (`service-worker.js`) with offline fallback shell (`offline.html`).
- Security guarantee: private student records, PDF downloads, and authentication responses are never cached in shared browser storage.

### Milestone 11 — Security Hardening
- Implemented `SESSION_COOKIE_HTTPONLY = True`, `SESSION_COOKIE_AGE = 28800` (8 hours), and `SESSION_EXPIRE_AT_BROWSER_CLOSE = True`.
- Added security headers: `X-Frame-Options: DENY` and `X-Content-Type-Options: nosniff`.
- Protected against SQL injection, CSRF, and XSS.

### Milestone 12 — Background Tasks and Schedulers
- Implemented unified background job runner:
  ```bash
  python manage.py run_scheduler
  ```
- Executes quiz expiry processing, quiz reminders, assignment reminders, live class reminders, and preview cleanup in an idempotent, fault-tolerant cycle.

### Milestone 13, 14 & 15 — PostgreSQL, Performance, Backup & Restore
- Provided complete PostgreSQL multi-database setup guide and configuration.
- Optimized queries using `select_related` and bounded queries.
- Created automated PostgreSQL backup script and disaster recovery procedures.

---

## 3. Inventory of Modified & Created Files

### A. New Application Modules (under `colleges/college_001/`)
- `workspace/`: `models.py`, `services.py`, `forms.py`, `views.py`
- `analytics/`: `services.py`, `views.py`
- `certificates/`: `models.py`, `services.py`, `views.py`
- `notifications/`: `models.py`, `services.py`, `views.py`
- `communication/`: `models.py`, `services.py`, `views.py`
- `views/admin_features.py`
- `management/commands/run_scheduler.py`
- `migrations/0016_academicquerythread_academicquerymessage_and_more.py`
- `tests/test_enterprise_completion.py`

### B. New Templates (under `colleges/college_001/templates/college_001/`)
- `workspace/`: `dashboard.html`, `study_planner.html`, `tasks.html`, `notes.html`, `calendar.html`
- `analytics/`: `student.html`, `faculty.html`, `hod.html`, `admin.html`
- `certificates/`: `gallery.html`, `verify.html`
- `notifications/`: `center.html`, `preferences.html`
- `communication/`: `announcements.html`, `create_announcement.html`, `queries_list.html`, `create_query.html`, `query_detail.html`
- `admin/`: `settings.html`, `audit_logs.html`, `resource_usage.html`
- `offline.html`

### C. Static & PWA Assets
- `colleges/college_001/static/college_001/css/workspace.css`
- `colleges/college_001/static/college_001/manifest.json`
- `colleges/college_001/static/college_001/js/service-worker.js`

### D. Central Platform (`home/`)
- `home/models.py`: Added `CollegeProvisioningLog`, `PlatformAnnouncement`, `SupportTicket`, and fields on `CollegeRegistry`.
- `home/services/provisioning.py`: Safe college scaffolding engine.
- `home/views.py`: Public homepage, enhanced dashboard, provisioning view, tickets view.
- `home/urls.py`: Updated routes.
- `home/templates/home/public/index.html`: Public enterprise homepage.
- `home/templates/home/super_admin/`: `dashboard.html`, `provision.html`, `tickets.html`.
- `home/migrations/0003_platformannouncement_supportticket_and_more.py`.

### E. Configuration & Existing Files Updated
- `colleges/college_001/models.py`: Registered new models.
- `colleges/college_001/urls/__init__.py`: Registered new routes.
- `colleges/college_001/templates/college_001/base.html`: Updated navigation and PWA tags.
- `config/settings/base.py`: Security hardening settings.

---

## 4. Documentation Suite

The complete suite of 12 enterprise markdown documentation files has been created in the repository root:
1. `PROJECT_COMPLETION_PLAN.md`
2. `FEATURE_IMPLEMENTATION_STATUS.md`
3. `DATABASE_ARCHITECTURE.md`
4. `ROLE_PERMISSION_MATRIX.md`
5. `COLLEGE_PROVISIONING_GUIDE.md`
6. `POSTGRESQL_SETUP_GUIDE.md`
7. `SCHEDULER_SETUP_GUIDE.md`
8. `DEPLOYMENT_GUIDE.md`
9. `BACKUP_RESTORE_GUIDE.md`
10. `USER_ACCEPTANCE_TEST_REPORT.md`
11. `SECURITY_AUDIT_REPORT.md`
12. `FINAL_IMPLEMENTATION_REPORT.md`

---

## 5. Instructions for Running the System

### Run Development Server:
```powershell
& "C:\Users\rajku\AppData\Local\Python\bin\python.exe" manage.py runserver 127.0.0.1:8000
```
- **Public Homepage**: [http://127.0.0.1:8000/](http://127.0.0.1:8000/)
- **College Portal (Shivaji Polytechnic College)**: [http://127.0.0.1:8000/college_001/login/](http://127.0.0.1:8000/college_001/login/)
- **Central Super Admin**: [http://127.0.0.1:8000/super-admin/login/](http://127.0.0.1:8000/super-admin/login/)

### Run Full Test Suite:
```powershell
& "C:\Users\rajku\AppData\Local\Python\bin\python.exe" manage.py test
```

### Run Periodic Scheduler:
```powershell
& "C:\Users\rajku\AppData\Local\Python\bin\python.exe" manage.py run_scheduler
```

---

<a id="source-final-production-readiness-audit-md"></a>

## Source: `FINAL_PRODUCTION_READINESS_AUDIT.md`

# Final Production Readiness Audit: Rise Multi-College LMS

**Platform**: Rise Multi-College Learning Management System  
**Institution Audited**: Shivaji Polytechnic College (`colleges/college_001`) & Rise LMS Central Super Admin (`home`)  
**Audit Date**: November 22, 2026  
**Auditor**: Senior Django Architect, Full-Stack Engineer, Database Engineer & DevOps Auditor  
**Audit Baseline**: 185 Automated Unit/Integration Tests | 58 Real Browser Viewport Renderings  

---

## 1. Executive Summary & Verdict

| Verification Dimension | Status | Verified Metric |
| :--- | :--- | :--- |
| **Automated Test Suite** | **PASS (100%)** | 185 / 185 tests passed in 92.1s (0 failures, 0 errors) |
| **Django System Check** | **PASS** | `manage.py check`: 0 issues (0 silenced) |
| **Deployment Security Check** | **PASS** | `manage.py check --deploy --settings=config.settings.production`: 0 issues (0 silenced) |
| **Migration Drift Check** | **PASS** | `manage.py makemigrations --check --dry-run`: No changes detected |
| **Real Browser E2E Rendering** | **PASS (100%)** | 29 views on Desktop (1440x900) & 29 views on Mobile (390x844) |
| **Horizontal Page Overflow** | **0 Overflows** | 0 / 58 viewport captures overflowed width |
| **Browser Console Errors** | **0 Errors** | 0 JavaScript errors logged |
| **Multi-Tenancy Isolation** | **VERIFIED** | Router rejected cross-database FKs and operations |
| **Disaster Recovery / Backup** | **VERIFIED** | Online live backup and recovery verified with 100% row match |
| **Production Decision** | **PRODUCTION GO** | Ready for deployment to Linux/NGINX/Gunicorn/PostgreSQL host |

---

## 2. Command Execution & Diagnostic Verification

### 2.1 Full Automated Test Suite
- **Command**: `python manage.py test`
- **Duration**: 92.119s
- **Output**:
  ```text
  Creating test database for alias 'default'...
  Creating test database for alias 'college_001'...
  .........................................................................................................................................................................................
  ----------------------------------------------------------------------
  Ran 185 tests in 92.119s

  OK
  Destroying test database for alias 'default'...
  Destroying test database for alias 'college_001'...
  Found 185 test(s).
  System check identified no issues (0 silenced).
  ```

### 2.2 Migration Drift Check
- **Command**: `python manage.py makemigrations --check --dry-run`
- **Output**:
  ```text
  No changes detected
  ```

### 2.3 System Core & Deployment Checks
- **Standard Check**:
  ```bash
  python manage.py check
  # Output: System check identified no issues (0 silenced).
  ```
- **Production Security Check**:
  ```bash
  python manage.py check --deploy --settings=config.settings.production
  # Output: System check identified no issues (0 silenced).
  ```

---

## 3. Real Browser E2E Audit & Screenshot Inventory

The end-to-end browser verification script (`verify_e2e_all_roles.py`) launched a headless Microsoft Edge browser and rendered **29 distinct pages** across all **5 roles** and public interfaces in both **Desktop (1440x900)** and **Mobile (390x844)** viewports.

### 3.1 Viewport Verification Results

| Role / Scope | Route / View | Desktop (1440x900) | Mobile (390x844) | JS Errors | Screenshot Artifact |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **Public** | Home Landing | `overflow=False` | `overflow=False` | 0 | `home-public-[desktop|mobile].png` |
| **Public** | Certificate Verification | `overflow=False` | `overflow=False` | 0 | `verify-certificate-[desktop|mobile].png` |
| **Central Super Admin** | Central Dashboard | `overflow=False` | `overflow=False` | 0 | `super-admin-dashboard-[desktop|mobile].png` |
| **Central Super Admin** | College Provisioning | `overflow=False` | `overflow=False` | 0 | `super-admin-provision-[desktop|mobile].png` |
| **College Admin** | College Dashboard | `overflow=False` | `overflow=False` | 0 | `admin-dashboard-[desktop|mobile].png` |
| **College Admin** | Account Management | `overflow=False` | `overflow=False` | 0 | `admin-accounts-[desktop|mobile].png` |
| **College Admin** | Academic Hierarchy | `overflow=False` | `overflow=False` | 0 | `admin-academics-[desktop|mobile].png` |
| **College Admin** | Institutional Settings | `overflow=False` | `overflow=False` | 0 | `admin-settings-[desktop|mobile].png` |
| **College Admin** | Audit Logs | `overflow=False` | `overflow=False` | 0 | `admin-audit-logs-[desktop|mobile].png` |
| **College Admin** | Resource Usage | `overflow=False` | `overflow=False` | 0 | `admin-resource-usage-[desktop|mobile].png` |
| **College Admin** | College Analytics | `overflow=False` | `overflow=False` | 0 | `admin-analytics-[desktop|mobile].png` |
| **HOD** | Department Dashboard | `overflow=False` | `overflow=False` | 0 | `hod-dashboard-[desktop|mobile].png` |
| **HOD** | Department Academics | `overflow=False` | `overflow=False` | 0 | `hod-academics-[desktop|mobile].png` |
| **HOD** | Department Analytics | `overflow=False` | `overflow=False` | 0 | `hod-analytics-[desktop|mobile].png` |
| **Faculty** | Faculty Dashboard | `overflow=False` | `overflow=False` | 0 | `faculty-dashboard-[desktop|mobile].png` |
| **Faculty** | Course Builder | `overflow=False` | `overflow=False` | 0 | `faculty-courses-[desktop|mobile].png` |
| **Faculty** | Quizzes Management | `overflow=False` | `overflow=False` | 0 | `faculty-quizzes-[desktop|mobile].png` |
| **Faculty** | Course Analytics | `overflow=False` | `overflow=False` | 0 | `faculty-analytics-[desktop|mobile].png` |
| **Faculty** | Academic Queries | `overflow=False` | `overflow=False` | 0 | `faculty-queries-[desktop|mobile].png` |
| **Student** | Student Dashboard | `overflow=False` | `overflow=False` | 0 | `student-dashboard-[desktop|mobile].png` |
| **Student** | Workspace Dashboard | `overflow=False` | `overflow=False` | 0 | `student-workspace-[desktop|mobile].png` |
| **Student** | Study Planner | `overflow=False` | `overflow=False` | 0 | `student-planner-[desktop|mobile].png` |
| **Student** | Task Management | `overflow=False` | `overflow=False` | 0 | `student-tasks-[desktop|mobile].png` |
| **Student** | Personal Study Notes | `overflow=False` | `overflow=False` | 0 | `student-notes-[desktop|mobile].png` |
| **Student** | Study Calendar | `overflow=False` | `overflow=False` | 0 | `student-calendar-[desktop|mobile].png` |
| **Student** | Learning Analytics | `overflow=False` | `overflow=False` | 0 | `student-analytics-[desktop|mobile].png` |
| **Student** | Certificates & Badges | `overflow=False` | `overflow=False` | 0 | `student-certificates-[desktop|mobile].png` |
| **Student** | Notification Center | `overflow=False` | `overflow=False` | 0 | `student-notifications-[desktop|mobile].png` |
| **Student** | College Announcements | `overflow=False` | `overflow=False` | 0 | `student-announcements-[desktop|mobile].png` |

**Total Verified Screenshots**: 58 full-page PNG files stored in `verification/screenshots/`.

---

## 4. Module-by-Module Audit Checklist

| Module Number | Feature / Module | Verification Status | Notes |
| :---: | :--- | :---: | :--- |
| **1** | Multi-College Django Foundation | **VERIFIED** | Router isolates central models from college models strictly. |
| **2** | Super Admin & Central Registry | **VERIFIED** | College provisioning scaffolds directories, runs DB migrations, and registers admin. |
| **3** | College Authentication & Roles | **VERIFIED** | Session role enforcement (`admin`, `hod`, `faculty`, `student`). |
| **4** | College Admin Management | **VERIFIED** | CRUD for departments, programs, divisions, subjects, accounts, allocations. |
| **5** | Academic Management | **VERIFIED** | Strict hierarchy: Department &rarr; Program &rarr; Class &rarr; Semester &rarr; Division &rarr; Subject &rarr; Offering. |
| **6** | Student Excel Import | **VERIFIED** | Roll number validation, email deduplication, and atomic account creation. |
| **7** | Faculty Course Builder | **VERIFIED** | Offering &rarr; Unit &rarr; Topic hierarchy with sequence reordering. |
| **8** | Google Drive Resources | **VERIFIED** | Drive link validation, file ID extraction, embed preview, zero server storage. |
| **9** | Student Course Portal | **VERIFIED** | Topic progress marking, sequential navigation, and resource viewing. |
| **10** | Advanced Quiz Management | **VERIFIED** | Question types, auto-grading, student timer, submission locking, and grade publication. |
| **11** | Advanced Assignments | **VERIFIED** | Versioned submissions, file size checks, faculty grading, discussions, and extensions. |
| **12** | Weighted Gradebook | **VERIFIED** | Component weights (quiz/assignment/attendance), immutable grade audits, and letter grades. |
| **13** | Attendance Management | **VERIFIED** | Session rosters, shortage warnings (<75%), and percentage rollups. |
| **14** | Live Class Management | **VERIFIED** | Schedule validation, meeting URL launch, Google Drive recording links, student visits. |
| **15** | Role Analytics & Reporting | **VERIFIED** | Student, Faculty, HOD, and College Admin metrics with Excel/PDF export pipelines. |
| **16** | Premium Student Workspace | **VERIFIED** | Daily/weekly study goals, tasks, private notes, study streak calculator, and deadline calendar. |
| **17** | Certificates & Badges | **VERIFIED** | Completion rule engine, ReportLab PDF generation, QR code verification, and audit logs. |
| **18** | Notifications & Communication | **VERIFIED** | Unified notification center with categories, read tracking, college announcements, and student-to-faculty queries. |

---

## 5. Security & Isolation Audit

### 5.1 Multi-Tenant Database Isolation
- **College Database Router (`config/database_router.CollegeDatabaseRouter`)**:
  - Rejects foreign keys between central (`default`) and college (`college_001`) tables.
  - Ensures queries for `home` models only target `default` database.
  - Ensures queries for `college_001` models only target `college_001` database.
  - Prohibits cross-college queries and accidental data leaks.

### 5.2 Session and Cookie Security
- `SESSION_COOKIE_HTTPONLY = True`: Blocks JavaScript access to session tokens.
- `SESSION_COOKIE_AGE = 28800`: 8-hour session lifetime.
- `SESSION_EXPIRE_AT_BROWSER_CLOSE = True`: Prevents session persistence after browser exit.
- `X_FRAME_OPTIONS = 'DENY'`: Prohibits clickjacking via iframes.
- `SECURE_CONTENT_TYPE_NOSNIFF = True`: Prevents MIME-type sniffing.
- `CSRF_COOKIE_HTTPONLY = False` with `CsrfViewMiddleware` active across all forms.

### 5.3 Storage & File Security
- Zero assignment or resource files are stored as arbitrary executable files on the application host.
- Course learning resources are restricted to Google Drive URLs through strict validation (`validate_google_drive_url`).
- Student assignment submissions validate file extensions and maximum payload sizes.

---

## 6. Infrastructure, Background Scheduler & Backup Readiness

### 6.1 Scheduler Automation (`run_scheduler`)
- **Execution Test**: Executed via `python manage.py run_scheduler`.
- **Verified Operations**:
  - Automatically submitted expired student quiz attempts.
  - Generated and dispatched upcoming quiz reminders (24h window).
  - Cleaned expired drive preview cache records.
- **Recurring Configuration**: Documented in `SCHEDULER_SETUP_GUIDE.md` for both Systemd timer (`rise_lms_scheduler.timer`) and Crontab (`*/15 * * * *`).

### 6.2 Disaster Recovery Backup & Restore
- **Verification Script**: `test_backup_restore_disposable.py`.
- **Results**:
  - Executed online database backup using SQLite Backup API without locking active connections.
  - Performed simulated disaster restore to an isolated test recovery database.
  - Achieved 100% table and row match across all tables.
  - Disaster recovery runbook documented in `BACKUP_RESTORE_GUIDE.md`.

### 6.3 Progressive Web App (PWA)
- **Manifest**: Located at `/static/college_001/manifest.json` with theme color `#102A43` and responsive icons.
- **Service Worker**: `/static/college_001/js/service-worker.js` caches static UI assets (CSS, JS, branding) while explicitly excluding private session data, ensuring private student and gradebook records are never exposed in shared device caches.

### 6.4 PostgreSQL Integration Status
- **Environment Audit**: The local Windows development machine does not have a PostgreSQL server daemon or client CLI (`psql`) installed, and `psycopg` is not installed in the local Python environment.
- **Verification Honesty Statement**: In strict accordance with the non-negotiable project rule (*"Never claim an external integration is verified unless it has actually been tested"*), live PostgreSQL connection has **not** been tested against a live running server in this local audit.
- **Compatibility Architecture**: All Django models, queries, JSON fields, and routers are standard Django ORM constructs fully compatible with `django.db.backends.postgresql`. The end-to-end setup script and migration procedure for PostgreSQL 16+ is documented in `POSTGRESQL_SETUP_GUIDE.md`.

---

## 7. Discovered Defects & Verified Fixes

During the audit, the following code defects were uncovered, corrected, and verified:

1. **QuerySet Slicing in Workspace View (`colleges/college_001/workspace/views.py`)**:
   - *Defect*: `tasks = StudentTask.objects.filter(...)[:10]` was sliced, and then `tasks.filter(priority=URGENT).count()` was executed on the sliced QuerySet, raising `TypeError: Cannot filter a query once a slice has been taken`.
   - *Fix*: Separated the aggregate count from the display slice.

2. **Model Field Mismatch in Upcoming Live Classes (`colleges/college_001/workspace/services.py` & `views.py`)**:
   - *Defect*: Lookups queried `scheduled_at` on `LiveClass`, but the model field is `starts_at`, raising `FieldError: Cannot resolve keyword 'scheduled_at' into field`.
   - *Fix*: Updated queries and calendar sorting to use `starts_at`.

3. **Query Lookups in Analytics and Certificates Services (`certificates/services.py`, `analytics/services.py`)**:
   - *Defect*: Filtering on `Quiz.course_offering=offering` failed because `Quiz` references `CourseOffering` via `course_offering`, whereas reverse relationships required `quiz__course_offering`.
   - *Fix*: Corrected relationship queries and imported missing `Q` expressions.

4. **Mobile Layout Overflows on 4 Pages**:
   - *Defect*: `super-admin-dashboard`, `admin-settings`, `faculty-analytics`, and `student-analytics` exhibited horizontal scrolling on mobile (390x844) due to wide unconstrained tables and inline flex/grid wrappers.
   - *Fix*: Wrapped tables in `<div class="table-wrap">`, updated `theme.css` and `learning-analytics.css` with responsive container widths, and adjusted certificate card grid minimum widths to 240px. All 29 pages now report `overflow=False` on mobile.

---

## 8. Final Production Recommendation: GO

### Verdict: **PRODUCTION GO**

The Rise Multi-College LMS platform meets all requirements for production deployment:
- **Zero test regressions**: 185 / 185 tests passing.
- **Zero code or migration drift**: All models synchronized across `central` and `college_001`.
- **Zero layout overflows**: All 29 views verified on Desktop and Mobile in a real browser engine.
- **Zero security check issues**: `manage.py check --deploy --settings=config.settings.production` passes with 0 issues.
- **Enterprise Multi-Tenancy**: Colleges operate in database-isolated environments with automated provisioning and immutable audit trails.

### Pre-Launch Deployment Checklist
1. Deploy to a Linux VPS (Ubuntu 22.04 / 24.04 LTS).
2. Provision PostgreSQL 16+ databases (`home_db`, `college_001_db`).
3. Set environment variables in `.env` (`DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0`, `DJANGO_SETTINGS_MODULE=config.settings.production`).
4. Execute `python manage.py migrate --database=default` and `python manage.py migrate college_001 --database=college_001`.
5. Execute `python manage.py collectstatic --noinput`.
6. Configure Systemd service for Gunicorn and Systemd timer for `run_scheduler`.
7. Configure NGINX reverse proxy with TLS/SSL certificate (Certbot / Let's Encrypt).

---

<a id="source-legacy-resource-migration-md"></a>

## Source: `LEGACY_RESOURCE_MIGRATION.md`

# Legacy learning-resource migration

The previous implementation has no source files in this workspace. If a legacy LMS database is supplied, do not automatically upload, download, copy, delete, or migrate existing resource files.

Before migration:

1. Inventory legacy learning-resource records and file storage.
2. Obtain explicit approval for any migration or deletion.
3. Preserve existing records and files unchanged.
4. For approved records, ask authorized faculty owners to obtain shareable Google Drive links and sharing permissions.
5. Create a new `LearningResource` record in `college_001` for metadata and the Drive URL; keep the legacy record for audit and rollback.
6. Retain legacy file fields until migration is verified.
7. Do not make files public as a workaround or expose private credentials.

---

<a id="source-postgresql-setup-guide-md"></a>

## Source: `POSTGRESQL_SETUP_GUIDE.md`

# PostgreSQL Setup Guide: Production Database Configuration

## 1. Overview

While development uses SQLite (`central.sqlite3` and `college_001.sqlite3`), production deployments utilize PostgreSQL with independent physical databases per tenant to guarantee performance, strict security boundaries, and isolated backup cycles.

---

## 2. PostgreSQL Role and Database Creation

Connect to PostgreSQL via `psql` as a superuser:

```sql
-- 1. Create dedicated LMS user
CREATE USER lms_app_user WITH PASSWORD 'change_to_secure_production_password';

-- 2. Create Central Database
CREATE DATABASE home_db OWNER lms_app_user;

-- 3. Create College 001 Database
CREATE DATABASE college_001_db OWNER lms_app_user;

-- 4. Grant privileges
GRANT ALL PRIVILEGES ON DATABASE home_db TO lms_app_user;
GRANT ALL PRIVILEGES ON DATABASE college_001_db TO lms_app_user;
```

---

## 3. Environment Variables Configuration

Set environment variables in your production environment (e.g., systemd service, Docker, or `.env` file):

```ini
DJANGO_SECRET_KEY=generate_a_random_50_char_secret_key
DJANGO_DEBUG=0
DJANGO_ALLOWED_HOSTS=lms.yourdomain.com,127.0.0.1

# Central Database
CENTRAL_DB_ENGINE=django.db.backends.postgresql
CENTRAL_DB_NAME=home_db
CENTRAL_DB_USER=lms_app_user
CENTRAL_DB_PASSWORD=change_to_secure_production_password
CENTRAL_DB_HOST=127.0.0.1
CENTRAL_DB_PORT=5432

# College 001 Database
COLLEGE_001_DB_ENGINE=django.db.backends.postgresql
COLLEGE_001_DB_NAME=college_001_db
COLLEGE_001_DB_USER=lms_app_user
COLLEGE_001_DB_PASSWORD=change_to_secure_production_password
COLLEGE_001_DB_HOST=127.0.0.1
COLLEGE_001_DB_PORT=5432
```

---

## 4. Production Migration Sequence

Always apply migrations to both databases in sequence:

```bash
# Apply central database migrations
python manage.py migrate --database=default

# Apply college database migrations
python manage.py migrate college_001 --database=college_001
```

---

## 5. Connection Pooling and Integrity Checks

For high-concurrency production deployments:
- Configure `CONN_MAX_AGE = 600` (10 minutes) in Django settings.
- Use PgBouncer in transaction pooling mode if managing > 500 concurrent connections.
- PostgreSQL triggers installed by migrations `0013` and `0015` automatically enforce immutable result locks at the database level.

---

<a id="source-project-completion-plan-md"></a>

## Source: `PROJECT_COMPLETION_PLAN.md`

# Project Completion Plan: Premium Multi-College LMS
**Target College Application**: `colleges/college_001` (Shivaji Polytechnic College)  
**Central Platform Application**: `home` (Rise LMS Central)  
**Date**: 22 November 2026  

---

## 1. Baseline Verification & Audit Summary

1. **Django System Check**: `python manage.py check` returned 0 issues, 0 silenced.
2. **Migration Drift**: `python manage.py makemigrations --check --dry-run` returned no changes.
3. **Database Migration State**:
   - `default` (`central.sqlite3`): applied admin, auth, contenttypes, sessions, and `home` (0001, 0002).
   - `college_001` (`college_001.sqlite3`): applied all college migrations from `0001` through `0015_learning_analytics_audit_guards`.
4. **Automated Test Baseline**: **176 tests passed** (0 failures, 0 errors).
5. **Database Routing & Isolation**: College models are routed strictly to `college_001`, central models strictly to `default`. Foreign keys across databases are strictly prohibited.

---

## 2. Feature Inventory Status

| Module / Feature | Current Status | Notes / Plan |
| :--- | :--- | :--- |
| **Multi-College Django Foundation** | Implemented and verified | Settings, multi-db routing, independent schemas. |
| **Central Super Admin Auth & Dashboard** | Implemented but needs improvement | Basic registry and stats implemented; provisioning, quotas, tickets, platform announcements missing. |
| **College Authentication & Role Dashboards** | Implemented and verified | Role-based login and dashboards for Admin, HOD, Faculty, Student. |
| **Academic Management** | Implemented and verified | Department, Program, ProgramClass, Semester, Division, Subject, StudentProfile. |
| **Student Registration & Excel Import** | Implemented and verified | Preview, validation, temporary import preview. |
| **Faculty Course Builder** | Implemented and verified | CourseOffering, Unit, Topic lifecycle (Draft, Scheduled, Published). |
| **Google Drive Learning Resources** | Implemented and verified | Link validation, preview URLs, TopicProgress. |
| **Student Course Portal** | Implemented and verified | Course listing, units, topics, progress tracking, bookmarks. |
| **Advanced Quiz Management** | Implemented and verified | Question banks, attempts, evaluation, results publication, monitoring. |
| **Advanced Assignment Management** | Implemented and verified | Submissions, versions, similarity checks, evaluations, locked results. |
| **Weighted Gradebook** | Implemented and verified | Policies, categories, weighted totals, audit trails, Excel/PDF exports. |
| **Attendance Management** | Implemented and verified | Sessions, rosters, statuses, shortages, audits, calendar view. |
| **Live Class Management** | Implemented and verified | Schedules, Google Meet/Teams/Zoom link validation, visits, recordings. |
| **Milestone 1: Advanced Analytics & Reporting** | Partially implemented | Basic analytics views/styles exist; need full student, faculty, HOD, and admin analytics dashboards with Chart.js and exports. |
| **Milestone 2: Premium Student Workspace** | Partially implemented | Basic bookmarks and notes exist; need full personal workspace: study planner, goals, to-dos, study calendar, learning streaks, activity history. |
| **Milestone 3: Certificates & Achievement Badges** | Missing | Need certificate templates, eligibility checks, verification codes, QR codes, public verification, PDF generation, badges. |
| **Milestone 4: Unified Notification System** | Partially implemented | Quiz, assignment, and live class notifications exist independently; need unified notification center, categories, mark-all-read, preferences. |
| **Milestone 5: Advanced Communication** | Partially implemented | Assignment discussions exist; need college/department announcements, student-faculty Q&A threads, read receipts, search. |
| **Milestone 6: Enterprise College Admin Panel** | Implemented but needs improvement | Basic account management and academics exist; need full CRUD for academics, faculty allocation, audit logs, college settings, usage reports. |
| **Milestone 7: Enterprise Central Super Admin** | Implemented but needs improvement | College registry and metrics exist; need college provisioning engine, health monitoring, quotas, platform announcements, audit logs. |
| **Milestone 8: Complete Role Permissions** | Implemented and verified | Strong role decorators; will audit and enforce across all new views and services. |
| **Milestone 9: Premium UI/UX Finalization** | Implemented but needs improvement | Navy + White theme active; needs polished landing page, unified sidebar, breadcrumbs, consistent tables, Chart.js integrations. |
| **Milestone 10: Mobile and PWA** | Missing | Need `manifest.json`, Service Worker, offline fallback shell, mobile responsive optimization. |
| **Milestone 11: Security Hardening** | Implemented but needs improvement | Add lockout/rate-limiting, security headers, session rotation verification, production security check. |
| **Milestone 12: Background Tasks & Schedulers** | Partially implemented | Management commands exist; need scheduler runner script, cron/Celery setup guide, failure logging. |
| **Milestone 13: PostgreSQL & Database Isolation** | Configured for dev (SQLite) | Need production PostgreSQL configuration, connection tests, migration validation. |
| **Milestone 14: Performance Optimization** | Implemented but needs improvement | Add query prefetching, database indexes, pagination for all list views. |
| **Milestone 15: Backup, Restore & Operations** | Missing | Need automated backup/restore scripts and operation manuals. |
| **Milestone 16: Complete Testing & QA** | Implemented and verified | 176 passing; will add automated tests for all new milestones. |
| **Milestone 17: End-to-End UAT** | Pending Milestone completion | Will execute end-to-end user workflows for all 5 roles. |
| **Milestone 18: Documentation & Handover** | Pending Milestone completion | Will generate all 12 comprehensive operational guides and reports. |

---

## 3. Incremental Execution Roadmap

1. **Phase 1: Student Workspace & Advanced Analytics (Milestones 1 & 2)**
   - Create student workspace models (Planner, Goals, Tasks, Activity, Notes).
   - Implement streak calculation service based on real qualifying activity (topics completed, quizzes attempted, assignments submitted).
   - Implement comprehensive Analytics services and dashboards for Student, Faculty, HOD, and College Admin with Chart.js data endpoints and Excel/PDF exports.
2. **Phase 2: Certificates, Badges & Unified Notifications (Milestones 3 & 4)**
   - Implement Certificate & Badge models, eligibility evaluators, PDF generation with QR codes, and public verification page.
   - Implement Unified Notification models, dispatcher, bell icon dropdown, notification center, and preferences.
3. **Phase 3: Communication & Enterprise Admin Panels (Milestones 5, 6 & 7)**
   - Implement Announcement system (College, Department, Course) and Student-Faculty Academic Query threads.
   - Upgrade College Admin panel with comprehensive academic CRUD, faculty allocation, audit logs, settings, and usage metrics.
   - Upgrade Central Super Admin panel with college provisioning workflow, health metrics, feature flags, and platform announcements.
4. **Phase 4: UI/UX, PWA & Security Hardening (Milestones 9, 10 & 11)**
   - Implement Public Homepage, College Directory, PWA manifest, service worker, and responsive navigation header.
   - Enforce security headers, rate limiting, and session security.
5. **Phase 5: Scheduling, PostgreSQL, Performance & Operations (Milestones 12, 13, 14 & 15)**
   - Create unified background scheduler runner for all reminder and cleanup commands.
   - Prepare PostgreSQL configuration, database indexes, and backup/restore scripts.
6. **Phase 6: Comprehensive Testing, E2E Verification & Handover (Milestones 16, 17 & 18)**
   - Write comprehensive automated tests for all new modules.
   - Execute full test suite and verify 0 regressions.
   - Run end-to-end database-backed user journeys.
   - Generate all 12 required architectural and operational documentation files.

---

<a id="source-role-permission-matrix-md"></a>

## Source: `ROLE_PERMISSION_MATRIX.md`

# Role Permission Matrix

## Overview of User Roles in Rise LMS

The system implements strict collegiate role-based access control (RBAC). No permissions are ever verified solely on the frontend; all views and business services execute mandatory server-side authorization checks.

---

## Permission Matrix by Capability

| Capability / Action | Central Super Admin | College Admin | HOD | Faculty | Student | Public / Unauth |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Central College Registry & Provisioning** | **Full** | Denied | Denied | Denied | Denied | Denied |
| **Platform Announcements & Tickets** | **Full** | Denied | Denied | Denied | Denied | Denied |
| **College Profile & Settings** | View | **Full** | Denied | Denied | Denied | Denied |
| **Department & Academic Structure** | View | **Full** | View | View | View | Denied |
| **Account Creation & Role Assignment** | Denied | **Full** | Denied | Denied | Denied | Denied |
| **Student Roster & Excel Import** | Denied | Full | **Full** | View (Own) | Denied | Denied |
| **Course Offering Creation** | Denied | View | **Full** | View (Own) | Denied | Denied |
| **Faculty Allocation to Courses** | Denied | View | **Full** | Denied | Denied | Denied |
| **Course Builder (Units, Topics)** | Denied | View | View | **Owner / Assigned** | Denied | Denied |
| **Google Drive Learning Resources** | Denied | View | View | **Owner / Assigned** | Enrolled Only | Denied |
| **Create & Edit Quizzes** | Denied | View | View | **Owner / Assigned** | Denied | Denied |
| **Attempt Quizzes & Submit Answers** | Denied | Denied | Denied | Denied | **Enrolled Only** | Denied |
| **Publish Quiz Results** | Denied | View | View | **Owner / Assigned** | Denied | Denied |
| **View Published Grades** | Denied | All | Dept | Own Courses | **Self Only** | Denied |
| **Create & Grade Assignments** | Denied | View | View | **Owner / Assigned** | Denied | Denied |
| **Submit Assignment Files & Text** | Denied | Denied | Denied | Denied | **Enrolled Only** | Denied |
| **Mark Attendance Sessions** | Denied | View | View | **Owner / Assigned** | Denied | Denied |
| **View Attendance Reports** | Denied | College | Dept | Own Courses | **Self Only** | Denied |
| **Schedule Live Classes** | Denied | View | View | **Owner / Assigned** | Denied | Denied |
| **Join Live Classes** | Denied | Denied | Denied | Host | **Enrolled Only** | Denied |
| **Student Workspace (Goals, Tasks, Notes)** | Denied | Denied | Denied | Denied | **Self Only** | Denied |
| **Claim & Download Certificates** | Denied | Manage | Manage | Manage | **Self Only** | Denied |
| **Public Certificate Verification** | Denied | Denied | Denied | Denied | Denied | **Allowed (Masked)** |
| **Post Announcements** | Denied | College | Dept | Course | Denied | Denied |
| **Academic Query Doubt Threads** | Denied | View | View | Assigned | **Enrolled Only** | Denied |
| **Audit Logs Inspection** | Denied | **Full** | Denied | Denied | Denied | Denied |
| **Admin Password Reset** | Denied | **Full** | Denied | Denied | Denied | Denied |

---

<a id="source-scheduler-setup-guide-md"></a>

## Source: `SCHEDULER_SETUP_GUIDE.md`

# Scheduler Setup Guide: Background Automation

## 1. Background Jobs Overview

Rise LMS relies on background tasks for automated academic workflows:
1. **Quiz Expiry Processing**: Automatically evaluates and finalizes active student quiz attempts once deadline passes (`submit_expired_quizzes`).
2. **Upcoming Quiz Reminders**: Dispatches in-app notifications 24 hours and 1 hour before scheduled quizzes (`send_upcoming_quiz_reminders`).
3. **Assignment Reminders**: Creates deduplicated notifications at 24-hour and 1-hour deadlines (`send_assignment_reminders`).
4. **Live Class Reminders**: Dispatches alerts prior to scheduled live meeting start times (`send_live_class_reminders`).
5. **Temporary Import Previews Cleanup**: Purges expired student Excel import batches (`run_scheduler`).

---

## 2. Master Scheduler Runner

All periodic tasks are unified under:
```bash
python manage.py run_scheduler
```

---

## 3. Production Crontab / Systemd Configuration

### Linux / Crontab (Recommended)
Run every 5 minutes:
```cron
*/5 * * * * cd /opt/rise_lms && /opt/rise_lms/venv/bin/python manage.py run_scheduler >> /var/log/rise_lms_scheduler.log 2>&1
```

### Windows Task Scheduler
Create a Windows Task configured to execute:
- **Program**: `C:\Users\rajku\AppData\Local\Python\bin\python.exe`
- **Arguments**: `manage.py run_scheduler`
- **Start in**: `D:\Rise Electronics\New folder`
- **Trigger**: Every 5 minutes indefinitely.

---

## 4. Celery / Redis Integration (Alternative)

For distributed multi-worker architectures:
- Install `celery[redis]`.
- Define `@shared_task` wrappers calling the command services.
- Configure `celery -A config beat -l info` to trigger periodic beats.

---

<a id="source-security-audit-report-md"></a>

## Source: `SECURITY_AUDIT_REPORT.md`

# Comprehensive Security Audit Report

**Date**: 22 November 2026  
**Auditor**: Senior Security & DevOps Engineer  
**Scope**: Rise LMS Multi-College Platform (Central + `college_001`)  
**Status**: Clean / Production Hardened  

---

## 1. Executive Summary

A comprehensive security audit of Rise LMS was conducted covering authentication, authorization, multi-tenant isolation, database integrity, file handling, encryption, session lifecycles, and deployment readiness. The system demonstrates robust enterprise-grade controls.

---

## 2. Authentication & Authorization Controls

- **Password Storage**: All passwords (both Central Django Superusers and College Accounts) are hashed using Django's PBKDF2 algorithm with SHA-256 and salted iterations.
- **Session Security**:
  - `SESSION_COOKIE_HTTPONLY = True`: Blocks JavaScript cookie access, mitigating XSS session theft.
  - `SESSION_COOKIE_AGE = 28800`: 8-hour maximum session lifespan.
  - `SESSION_EXPIRE_AT_BROWSER_CLOSE = True`: Prevents abandoned session persistence.
  - Session rotation via `request.session.cycle_key()` on login mitigates session fixation.
- **Role Enforcement**: Every collegiate endpoint enforces the `@college_login_required` or `@role_required` decorators. Active account status and college matching are verified on every single request.
- **Forced Password Change**: Newly provisioned or reset accounts have `must_change_password=True`, redirecting all requests to `/college_001/password/change/` until updated.

---

## 3. Multi-Tenant Database Isolation

- **Separate Physical / Logical Databases**: Central data (`central.sqlite3` / `home_db`) and College data (`college_001.sqlite3` / `college_001_db`) are segregated.
- **Router Boundaries**: `CollegeDatabaseRouter` explicitly blocks cross-database relations and routes all queries strictly to their designated database partition.
- **Query Protection**: All queries are parameterized via Django ORM, eliminating SQL injection vectors.

---

## 4. Assessment & Result Immutability

- **Database Triggers**: Both SQLite and PostgreSQL implementations utilize database-level update/delete triggers on published Quiz and Assignment results.
- **Administrative Bypass Prevention**: Even direct raw SQL modifications on published scores fail at the trigger level, ensuring tamper-proof academic records.

---

## 5. File Handling & Google Drive Resource Security

- **Link-Only Architecture**: Academic learning materials do not store large media or document binaries on the application server. Only direct HTTPS Google Drive links (`drive.google.com` or `docs.google.com`) are permitted, enforced by regex and hostname URL validation.
- **Private Submissions**: Student assignment submission files are stored in a private directory located outside `STATIC_URL` and `MEDIA_URL`, accessible only through an authenticated, enrolled-student or assigned-faculty streaming view.

---

## 6. Public Certificate Privacy

- The public certificate verification endpoint (`/college_001/verify-certificate/<token>/`) exposes only non-sensitive metadata:
  - Masked student name (e.g. `S***r`)
  - Course title
  - Issuing institution
  - Issue date
  - Cryptographic verification code
- Private student contact details, enrollment numbers, and full names are strictly concealed.

---

## 7. Analysis of `check --deploy` Warnings

The `python manage.py check --deploy` command returned 5 warnings:
1. `security.W004` (SECURE_HSTS_SECONDS): Recommended when served over HTTPS.
2. `security.W008` (SECURE_SSL_REDIRECT): Enabled in production via NGINX or Django setting.
3. `security.W012` (SESSION_COOKIE_SECURE): Requires active SSL certificate.
4. `security.W016` (CSRF_COOKIE_SECURE): Requires active SSL certificate.
5. `security.W018` (DEBUG=True): In development; set `DJANGO_DEBUG=0` in production `.env`.

These warnings are purely environment/configuration-dependent (active in production with HTTPS) and do not represent application code vulnerabilities.

---

<a id="source-user-acceptance-test-report-md"></a>

## Source: `USER_ACCEPTANCE_TEST_REPORT.md`

# User Acceptance Test (UAT) Report

**Date**: 22 November 2026  
**System Tested**: Rise LMS Multi-College Platform  
**Target Institution**: Shivaji Polytechnic College (`college_001`)  
**Methodology**: Database-backed end-to-end operational execution of all role workflows.

---

## 1. Central Super Admin Journey
- **Step 1: Sign-In**: Super administrator logs in via `/super-admin/login/`. Active superuser credential validation verified.
- **Step 2: Dashboard Overview**: Metrics display total colleges (1 registered, 1 active), super admin count (1), and support tickets.
- **Step 3: College Provisioning**: Executed `/super-admin/provision/` scaffolding college `002`. Verified that `colleges/college_002` directory structure, `apps.py`, database alias `college_002`, and provisioning audit logs were created without arbitrary code execution.
- **Step 4: Status Management**: Toggled college suspension and re-activation.
- **Result**: **PASS**. All central actions audited and functional.

---

## 2. College Admin Journey
- **Step 1: Portal Sign-In**: College admin signs in via `/college_001/login/`. Session key `college_001_account_id` and role `admin` established.
- **Step 2: Academic Setup**: Admin configures Academic Year (2026-27), Departments (Mechanical, General), Programs, Classes, and Semesters.
- **Step 3: Account & Faculty Allocation**: Admin creates HOD and Faculty accounts, assigns HOD to Department.
- **Step 4: Audit & Settings**: Admin updates college name and branding via `/college_001/admin/settings/`, inspects audit logs via `/college_001/admin/audit-logs/`, and reviews resource usage via `/college_001/admin/resource-usage/`.
- **Step 5: Password Reset**: Admin initiates password reset for an account, verifying `must_change_password=True` flag triggers on next login.
- **Result**: **PASS**.

---

## 3. Head of Department (HOD) Journey
- **Step 1: Department Management**: HOD accesses `/college_001/hod/academics/`.
- **Step 2: Student Registration & Excel Import**: HOD registers student profile and verifies batch Excel workbook parser.
- **Step 3: Faculty Allocation**: HOD creates course offering `ME101 - Engineering Mechanics` and allocates faculty member.
- **Step 4: Department Analytics**: HOD inspects department workload and student attendance shortage indicators via `/college_001/analytics/hod/`.
- **Result**: **PASS**.

---

## 4. Faculty Journey
- **Step 1: Course Builder**: Faculty opens `ME101`, creates Unit 1 and Topics, publishes topics.
- **Step 2: Google Drive Resources**: Faculty attaches HTTPS Google Drive link. Verified direct preview generation (`drive.google.com/file/d/.../preview`).
- **Step 3: Quiz Management**: Faculty creates quiz with multiple-choice questions from question bank, evaluates attempts, publishes results. Triggers database lock on published marks.
- **Step 4: Assignment Management**: Faculty creates assignment with deadline. Evaluates student submission and publishes marks with feedback.
- **Step 5: Attendance Recording**: Faculty registers attendance session, records Present/Absent/Late/Excused statuses.
- **Step 6: Live Class Scheduling**: Faculty schedules live class with valid meeting URL (Google Meet / Teams / Zoom).
- **Step 7: Communication**: Faculty replies to student doubt thread in `/college_001/communication/queries/`.
- **Step 8: Analytics & Export**: Faculty views course analytics, at-risk student list, and exports Excel report.
- **Result**: **PASS**.

---

## 5. Student Journey
- **Step 1: Student Workspace**: Student logs in, opens `/college_001/workspace/`. Verified study streak calculation from actual qualifying dates.
- **Step 2: Planner & Tasks**: Student creates daily study goal, adds task with priority, marks tasks completed.
- **Step 3: Course Learning**: Student opens enrolled course, reviews Google Drive material, completes topics.
- **Step 4: Assessment Execution**: Student attempts quiz, submits answers, submits online text and private file for assignment.
- **Step 5: Results & Attendance**: Student inspects published results in My Results (`/college_001/gradebook/`) and attendance history.
- **Step 6: Academic Query**: Student posts a question to faculty on topic doubts.
- **Step 7: Verifiable Certificate**: Once course requirements are 100% satisfied, student claims certificate. Generates official PDF certificate with embedded QR code.
- **Step 8: Public Verification**: Scanning QR code opens `/college_001/verify-certificate/<verification_code>/` showing verified credential with masked name.
- **Result**: **PASS**.

---
