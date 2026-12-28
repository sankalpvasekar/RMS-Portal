# Multi-Tenant LMS Role Architecture & Access Control Specification

## 1. System Architecture Overview
The platform is built as a multi-tenant Django Learning Management System (LMS) with two distinct tiers of administration:
1. **Platform Level**: Central Super Administrator managing cross-college tenant provisioning, global registries, and support tickets.
2. **Tenant Level**: Scoped college portals featuring College Administrators, Heads of Department, Faculty Instructors, and Enrolled Students.

Access control is strictly enforced via session-based authentication decorators (`@college_login_required`, `@role_required`, and Django `is_superuser` checks).

---

## 2. Job Roles, Responsibilities & Access Control Matrix

### A. Central Super Admin (`super_admin` / Django Superuser)
- **Responsibility**: Global platform administration across all tenants. Can provision new colleges, manage college registries, create and edit college administrator accounts, review support tickets, and enter/exit any college portal for oversight.
- **Dashboard Route**: `/super-admin/dashboard/`
- **Key URL Endpoints**:
  - Super Admin Login: `/super-admin/login/`
  - Central Dashboard: `/super-admin/dashboard/`
  - College Provisioning: `/super-admin/provision/`
  - College Admin Management: `/super-admin/colleges/<int:pk>/admins/create/`
  - Enter/Exit College Portal: `/super-admin/colleges/<int:pk>/enter/`, `/super-admin/exit-college/`
  - Platform Support Tickets: `/super-admin/tickets/`

### B. College Administrator (`admin` / `CollegeAccount.Role.ADMIN`)
- **Responsibility**: Institution-wide tenant governance, provisioning academic years/semesters, managing staff and student accounts, setting up departments, programs, classes, divisions, and subjects, viewing audit logs and resource usage, and configuring college profile settings.
- **Dashboard Route**: `/college_001/dashboard/`
- **Key URL Endpoints**:
  - College Admin Login: `/college_001/login/`
  - Academic Setup & Roster: `/college_001/admin/academics/`
  - Account Management: `/college_001/admin/accounts/`
  - College Profile Settings: `/college_001/admin/settings/`
  - Audit Logs & Resource Usage: `/college_001/admin/audit-logs/`, `/college_001/admin/resource-usage/`
  - Admin Analytics: `/college_001/analytics/admin/`

### C. Head of Department (`hod` / `CollegeAccount.Role.HOD`)
- **Responsibility**: Department-level academic leadership. Manages department divisions, creates and deletes department subjects, allocates faculty teachers to course offerings, uploads student enrollment rosters via Excel, opens/closes department semester terms, and inspects department workload and attendance.
- **Dashboard Route**: `/college_001/dashboard/`
- **Key URL Endpoints**:
  - HOD Academics & Curriculum: `/college_001/hod/academics/`
  - Department Analytics: `/college_001/analytics/hod/`
  - Course Builder Inspection: `/college_001/faculty/courses/<offering_id>/builder/`

### D. Faculty Instructor (`faculty` / `CollegeAccount.Role.FACULTY`)
- **Responsibility**: Course delivery, curriculum section/topic authoring, publishing learning resources (PDFs, videos, links), publishing and grading assignments and quizzes, recording attendance sessions, and resolving student academic queries.
- **Dashboard Route**: `/college_001/dashboard/`
- **Key URL Endpoints**:
  - Faculty Courses & Builder: `/college_001/faculty/courses/`, `/college_001/faculty/courses/<offering_id>/builder/`
  - Attendance Registers: `/college_001/attendance/`, `/college_001/attendance/courses/<offering_id>/new/`
  - Assignments & Grading: `/college_001/assignments/`, `/college_001/faculty/assignments/new/`
  - Quizzes & Question Bank: `/college_001/faculty/quizzes/`, `/college_001/faculty/questions/`
  - Faculty Analytics: `/college_001/analytics/faculty/`

### E. Enrolled Student (`student` / `CollegeAccount.Role.STUDENT`)
- **Responsibility**: Learner portal. Engaging with enrolled active semester subjects, studying published learning sections and materials, attempting quizzes, submitting assignments, tracking personal attendance and gradebook records, managing personal study planner goals, and claiming course completion certificates.
- **Dashboard Route**: `/college_001/dashboard/` (Scoped automatically to active academic batch, department, and active semester)
- **Key URL Endpoints**:
  - Enrolled Courses & Material Viewer: `/college_001/student/courses/`, `/college_001/student/courses/<offering_id>/`
  - Quizzes & Assessments: `/college_001/student/courses/<offering_id>/quizzes/`
  - Assignments: `/college_001/assignments/`
  - Gradebook & Attendance: `/college_001/gradebook/`, `/college_001/attendance/`
  - Student Workspace & Study Planner: `/college_001/workspace/`, `/college_001/workspace/planner/`
  - Certificates & Badges: `/college_001/student/certificates/`
  - Personal Analytics: `/college_001/analytics/student/`

---

## 3. Permission Summary Matrix

| Capability / Feature | Super Admin (`super_admin`) | College Admin (`admin`) | Head of Department (`hod`) | Faculty Instructor (`faculty`) | Enrolled Student (`student`) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Provision & Manage Colleges** | Full | Denied | Denied | Denied | Denied |
| **Manage College Admin Accounts** | Full | Scoped | Denied | Denied | Denied |
| **Manage College Staff & Students** | Platform-Wide | Full (College) | Scoped Department | Denied | Denied |
| **Manage Academic Years & Semesters**| Platform-Wide | Full (College) | Term Status Only | Denied | Denied |
| **Create / Delete Subjects** | Platform-Wide | Full (College) | Scoped Department | Denied | Denied |
| **Allocate Faculty Teachers** | Platform-Wide | Full (College) | Scoped Department | Denied | Denied |
| **Author Course Content & Materials**| Platform-Wide | Full | Full (Inspection) | Scoped Assigned | Read-Only (Enrolled) |
| **Record & Manage Attendance** | Platform-Wide | Full | Full (Inspection) | Scoped Assigned | Read-Only |
| **Create & Grade Quizzes / Assignments**| Platform-Wide| Full | Full (Inspection) | Scoped Assigned | Submit / Attempt |
| **View Analytics & Reports** | Platform-Wide | Institution-Wide | Department-Wide | Course-Wide | Personal Progress |
