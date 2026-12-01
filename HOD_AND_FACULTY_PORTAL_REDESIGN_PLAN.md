# HOD and Faculty Portal Redesign Architecture Plan

## 1. Executive Summary

The objective is to align HOD and Faculty portals with the clean modern hierarchy established on Admin Academic Workspace:
`Batch -> Department -> Class or Division -> Semester -> Operations`

### Core Principles
- **Admin**: Full authority across all departments and academic years. Only Admin can delete enrolled student rosters and delete curriculum subjects.
- **HOD**: Scoped strictly to their own department. Follows identical frontend hierarchy. Can assign teachers to subjects and upload student rosters, but cannot delete students or pause academic years.
- **Faculty**: Scoped strictly to their assigned subjects. Inside each subject, faculty can add sections, upload PDFs, attach Google Drive links, and view enrolled students.

## 2. Role-Based Permissions Matrix

- **Scope of View**:
  - Admin: All 6 Departments
  - HOD: Own Department Only
  - Faculty: Assigned Subjects Only
- **Academic Year Pause and Open**:
  - Admin: Full Control
  - HOD: Read-Only
  - Faculty: Read-Only
- **Subject Creation and Deletion**:
  - Admin: Can Create and Delete (with safe cascade)
  - HOD: Read-Only view of subjects
  - Faculty: Read-Only view of assigned subjects
- **Teacher Assignment**:
  - Admin: College-wide
  - HOD: For department subjects
  - Faculty: No assignment power
- **Student Roster Upload**:
  - Admin: Yes
  - HOD: Yes (for department classes)
  - Faculty: Yes (for assigned course)
- **Student Roster Deletion**:
  - Admin: **Exclusive Authority**
  - HOD: **No deletion allowed (View only)**
  - Faculty: **No deletion allowed (View only)**
- **Section and Course Materials Management**:
  - Admin: Full access
  - HOD: Department monitor
  - Faculty: **Primary Owner (Create sections, upload PDFs, add Drive links)**

## 3. UI Redesign Details

### A. Admin Step 4 Card Refactor (Interactive Tabs)
Instead of 4 tall stacked cards containing crowded forms:
- Card 1: Enrolled Student Roster (shows enrolled count, upload dropzone, and Admin delete controls)
- Card 2: Curriculum Subjects (shows subject count, create subject form, and delete button)
- Card 3: Teacher Allocations (shows assigned count, quick assign dropdown)
- Card 4: Course Materials and Sections (direct link to Course Builder)

### B. HOD Department Portal
- Header displays Department Name and HOD Profile.
- Visual hierarchy:
  - Level 1: Batch Selection (2025-2029, 2024-2028, etc.)
  - Level 2: Class or Division with student count
  - Level 3: Department Semesters (Sem 3-8 for engineering branches, Sem 1-2 for FY)
  - Level 4: Department Operations:
    - Tab 1: Student Roster (Upload workbook, view list, delete button hidden)
    - Tab 2: Subject Directory (View subjects and credits)
    - Tab 3: Faculty Allocation (Assign teachers to department subjects)
    - Tab 4: Materials Monitor (Inspect course materials)

### C. Faculty Teaching Workspace
- Displays clear cards for assigned courses grouped by Ongoing Term vs Past Terms.
- Each course clearly indicates:
  - Batch / Academic Year
  - Department
  - Semester
  - Subject Title and Code
- Direct access into Course Builder to:
  - Add and reorder sections (units and topics)
  - Upload PDF files and lecture notes
  - Paste Google Drive links
  - View enrolled students

## 4. Implementation Steps

1. Step 1: Admin Step 4 Card Tab Navigation in academics.html
2. Step 2: Redesign HOD Portal view and template
3. Step 3: Redesign Faculty Portal view and template
4. Step 4: Verification across Admin, HOD, and Faculty roles
