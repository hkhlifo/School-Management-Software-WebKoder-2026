# School Management System inventory

Page routes are derived from the current Next.js source. API operations come from the FastAPI OpenAPI documents generated offline. This inventory records registration and implementation areas. See the audit report for verification status.

## frontend

- **Auth** — `/login`, `/verify-email`
- **Dashboard** — `/academics/classes`, `/academics/grade-scales`, `/academics`, `/email-verification`, `/fees/heads`, `/fees`, `/fees/pos`, `/fees/schedules`, `/fees/structures`, `/`, `/students`, `/teachers`
- **Parent** — `/parent/assignments`, `/parent/attendance`, `/parent/communications`, `/parent/fees`, `/parent`, `/parent/results`, `/parent/syllabus`, `/parent/timetable`
- **Principal** — `/principal/allocations`, `/principal/attendance`, `/principal/directory`, `/principal/leaves`, `/principal`, `/principal/performance`, `/principal/subjects`, `/principal/timetable`
- **Student** — `/student/assignments`, `/student/attendance`, `/student/fees`, `/student`, `/student/queries`, `/student/results`, `/student/syllabus`, `/student/timetable`
- **Super-admin** — `/super-admin/login`, `/super-admin`
- **Teacher** — `/teacher/assignments`, `/teacher/attendance`, `/teacher/marks`, `/teacher`, `/teacher/students`, `/teacher/timetable`

## super_admin/frontend

- **Entry points** — `/login`, `/`

The legacy frontend redirects these entry points to ERP. ERP also redirects `/super-admin/tenants`, `/super-admin/plans`, and `/super-admin/audit` to the consolidated console. The static scan found no unresolved literal navigation destinations after the sidebar correction. Dynamic destinations and the effective upstream URLs require an environment with the services running.

## ERP API

Both backends expose `/docs`, `/redoc` and `/openapi.json` in development.

321 documented operations across 38 groups.

### Academic Structure

| Route | Operation |
| --- | --- |
| `GET /api/v1/academic-structure/class-types` | List Class Types |
| `POST /api/v1/academic-structure/class-types` | Create Class Type |
| `GET /api/v1/academic-structure/class-types/{type_id}` | Get Class Type |
| `GET /api/v1/academic-structure/classes` | List Classes |
| `POST /api/v1/academic-structure/classes` | Create Class |
| `DELETE /api/v1/academic-structure/classes/{class_id}` | Delete Or Archive Class |
| `GET /api/v1/academic-structure/classes/{class_id}` | Get Class |
| `PATCH /api/v1/academic-structure/classes/{class_id}` | Update Class |
| `POST /api/v1/academic-structure/grade-resolution` | Resolve Grade |
| `POST /api/v1/academic-structure/grade-scale-versions/{version_id}/publish` | Publish Grade Scale Version |
| `GET /api/v1/academic-structure/grade-scales` | List Grade Scales |
| `POST /api/v1/academic-structure/grade-scales` | Create Grade Scale |
| `GET /api/v1/academic-structure/grade-scales/{scale_id}` | Get Grade Scale |
| `POST /api/v1/academic-structure/grade-scales/{scale_id}/versions` | Create Draft Version |
| `GET /api/v1/academic-structure/offerings` | List Offerings |
| `POST /api/v1/academic-structure/offerings` | Create Offering |
| `POST /api/v1/academic-structure/offerings/{offering_id}/archive` | Archive Offering |
| `GET /api/v1/academic-structure/sections` | List Sections |
| `POST /api/v1/academic-structure/sections` | Create Section |
| `DELETE /api/v1/academic-structure/sections/{section_id}` | Delete Or Archive Section |
| `PATCH /api/v1/academic-structure/sections/{section_id}` | Update Section |
| `PUT /api/v1/academic-structure/sections/{section_id}` | Update Section |
| `GET /api/v1/academic-structure/streams` | List Streams |
| `POST /api/v1/academic-structure/streams` | Create Stream |
| `DELETE /api/v1/academic-structure/streams/{stream_id}` | Delete Or Archive Stream |

### Admin Academic Years & Terms

| Route | Operation |
| --- | --- |
| `GET /api/v1/admin/academic-years` | List Academic Years |
| `POST /api/v1/admin/academic-years` | Create Academic Year |
| `DELETE /api/v1/admin/academic-years/{year_id}` | Delete Academic Year |
| `GET /api/v1/admin/academic-years/{year_id}` | Get Academic Year |
| `PATCH /api/v1/admin/academic-years/{year_id}` | Update Academic Year |
| `POST /api/v1/admin/academic-years/{year_id}/activate` | Activate Academic Year |
| `POST /api/v1/admin/academic-years/{year_id}/archive` | Archive Academic Year |
| `POST /api/v1/admin/academic-years/{year_id}/close` | Close Academic Year |
| `GET /api/v1/admin/academic-years/{year_id}/impact-preview` | Get Impact Preview |
| `POST /api/v1/admin/academic-years/{year_id}/reopen` | Reopen Academic Year |
| `POST /api/v1/admin/academic-years/{year_id}/restore` | Restore Academic Year |
| `GET /api/v1/admin/academic-years/{year_id}/terms` | List Terms |
| `POST /api/v1/admin/academic-years/{year_id}/terms` | Create Term |
| `GET /api/v1/admin/academic-years/{year_id}/terms/{term_id}` | Get Term |
| `PATCH /api/v1/admin/academic-years/{year_id}/terms/{term_id}` | Update Term |
| `POST /api/v1/admin/academic-years/{year_id}/terms/{term_id}/activate` | Activate Term |
| `POST /api/v1/admin/academic-years/{year_id}/terms/{term_id}/archive` | Archive Term |
| `POST /api/v1/admin/academic-years/{year_id}/terms/{term_id}/close` | Close Term |
| `POST /api/v1/admin/academic-years/{year_id}/terms/{term_id}/restore` | Restore Term |
| `GET /api/v1/admin/academic/academic-years` | List Academic Years |
| `POST /api/v1/admin/academic/academic-years` | Create Academic Year |
| `DELETE /api/v1/admin/academic/academic-years/{year_id}` | Delete Academic Year |
| `GET /api/v1/admin/academic/academic-years/{year_id}` | Get Academic Year |
| `PATCH /api/v1/admin/academic/academic-years/{year_id}` | Update Academic Year |
| `POST /api/v1/admin/academic/academic-years/{year_id}/activate` | Activate Academic Year |
| `POST /api/v1/admin/academic/academic-years/{year_id}/archive` | Archive Academic Year |
| `POST /api/v1/admin/academic/academic-years/{year_id}/close` | Close Academic Year |
| `GET /api/v1/admin/academic/academic-years/{year_id}/impact-preview` | Get Impact Preview |
| `POST /api/v1/admin/academic/academic-years/{year_id}/reopen` | Reopen Academic Year |
| `POST /api/v1/admin/academic/academic-years/{year_id}/restore` | Restore Academic Year |
| `GET /api/v1/admin/academic/academic-years/{year_id}/terms` | List Terms |
| `POST /api/v1/admin/academic/academic-years/{year_id}/terms` | Create Term |
| `GET /api/v1/admin/academic/academic-years/{year_id}/terms/{term_id}` | Get Term |
| `PATCH /api/v1/admin/academic/academic-years/{year_id}/terms/{term_id}` | Update Term |
| `POST /api/v1/admin/academic/academic-years/{year_id}/terms/{term_id}/activate` | Activate Term |
| `POST /api/v1/admin/academic/academic-years/{year_id}/terms/{term_id}/archive` | Archive Term |
| `POST /api/v1/admin/academic/academic-years/{year_id}/terms/{term_id}/close` | Close Term |
| `POST /api/v1/admin/academic/academic-years/{year_id}/terms/{term_id}/restore` | Restore Term |

### Admin Audit Logs

| Route | Operation |
| --- | --- |
| `GET /api/v1/admin/audit-logs` | List Audit Logs |

### Admin Authentication

| Route | Operation |
| --- | --- |
| `POST /api/v1/admin/auth/change-password` | Admin Change Password |
| `POST /api/v1/admin/auth/login` | Admin Login |
| `POST /api/v1/admin/auth/logout` | Admin Logout |
| `GET /api/v1/admin/auth/me` | Admin Get Current User |

### Admin Certificates

| Route | Operation |
| --- | --- |
| `GET /api/v1/admin/students/{student_id}/certificate-preview` | Preview Student Certificate |
| `POST /api/v1/admin/students/{student_id}/issue-certificate` | Issue Student Certificate |

### Admin Dashboard

| Route | Operation |
| --- | --- |
| `GET /api/v1/admin/dashboard/stats` | Get Dashboard Stats |

### Admin Principal Provisioning

| Route | Operation |
| --- | --- |
| `POST /api/v1/admin/principal/provision` | Provision Principal |
| `POST /api/v1/admin/principal/reset-password` | Reset Principal Password |
| `GET /api/v1/admin/principal/status` | Get Principal Status |

### Admin Subjects & Class Mapping

| Route | Operation |
| --- | --- |
| `GET /api/v1/admin/classes/{class_id}/subjects` | Get Class Subjects Mapping |
| `PUT /api/v1/admin/classes/{class_id}/subjects` | Bulk Update Class Subjects |
| `DELETE /api/v1/admin/sections/{section_id}/subjects` | Block Section Subject Mutation |
| `GET /api/v1/admin/sections/{section_id}/subjects` | Get Section Inherited Subjects |
| `POST /api/v1/admin/sections/{section_id}/subjects` | Block Section Subject Mutation |
| `PUT /api/v1/admin/sections/{section_id}/subjects` | Block Section Subject Mutation |
| `GET /api/v1/admin/subjects` | List Global Subjects |
| `POST /api/v1/admin/subjects` | Create Global Subject |
| `DELETE /api/v1/admin/subjects/{subject_id}` | Delete Global Subject |
| `GET /api/v1/admin/subjects/{subject_id}` | Get Global Subject |
| `PUT /api/v1/admin/subjects/{subject_id}` | Update Global Subject |

### Counter Cash POS & Cashier Wallets

| Route | Operation |
| --- | --- |
| `POST /api/v1/fees/pos/collect` | Collect Counter Cash |
| `GET /api/v1/fees/pos/session/active` | Get Active Drawer Session |
| `POST /api/v1/fees/pos/session/open` | Open Drawer Session |
| `POST /api/v1/fees/pos/session/{session_id}/close-handover` | Close Drawer And Handover |
| `GET /api/v1/fees/pos/sessions` | List Drawer Sessions |

### Dashboard Preferences

| Route | Operation |
| --- | --- |
| `GET /api/v1/dashboard/preferences/layout` | Get Dashboard Preferences |
| `PUT /api/v1/dashboard/preferences/layout` | Update Dashboard Preferences |

### Email Verification

| Route | Operation |
| --- | --- |
| `POST /api/v1/email-verification/bulk/confirm` | Bulk Email Verification Confirm |
| `POST /api/v1/email-verification/bulk/dry-run` | Bulk Email Verification Dry Run |
| `GET /api/v1/email-verification/bulk/jobs` | List Bulk Verification Jobs |
| `POST /api/v1/email-verification/challenges` | Create Email Verification Challenge |
| `GET /api/v1/email-verification/confirm` | Preview Email Verification |
| `POST /api/v1/email-verification/confirm` | Confirm Email Verification |
| `POST /api/v1/email-verification/preview` | Preview Email Verification From Body |

### Fee Catalog & Heads

| Route | Operation |
| --- | --- |
| `GET /api/v1/fee-categories` | List Fee Categories |
| `POST /api/v1/fee-categories` | Create Fee Category |
| `DELETE /api/v1/fee-categories/{category_id}` | Delete Fee Category |
| `GET /api/v1/fee-heads` | List Fee Heads |
| `POST /api/v1/fee-heads` | Create Fee Head |
| `DELETE /api/v1/fee-heads/{head_id}` | Delete Fee Head |
| `PUT /api/v1/fee-heads/{head_id}` | Update Fee Head |
| `PATCH /api/v1/fee-heads/{head_id}/status` | Toggle Fee Head Status |

### Fee Ledgers & SMS Reminder Engine

| Route | Operation |
| --- | --- |
| `GET /api/v1/fee-ledgers` | List Fee Ledgers |
| `POST /api/v1/fee-ledgers` | Create Or Initialize Ledger |
| `POST /api/v1/fee-ledgers/{ledger_id}/payments` | Record Ledger Payment |
| `POST /api/v1/fee-ledgers/{ledger_id}/send-reminder` | Send Single Ledger Reminder |
| `GET /api/v1/fee-reminders/logs` | List Reminder Logs |
| `POST /api/v1/fee-reminders/run-cron` | Trigger Fee Reminders Cron |

### Fee Structures & Cohort Allocations

| Route | Operation |
| --- | --- |
| `GET /api/v1/fee-structures` | List Fee Structures |
| `POST /api/v1/fee-structures` | Create Fee Structure |
| `DELETE /api/v1/fee-structures/{structure_id}` | Delete Fee Structure |
| `GET /api/v1/fee-structures/{structure_id}` | Get Fee Structure |
| `PUT /api/v1/fee-structures/{structure_id}` | Update Fee Structure |
| `POST /api/v1/fee-structures/{structure_id}/bulk-assign` | Bulk Assign Fee Structure |
| `POST /api/v1/fee-structures/{structure_id}/lock` | Lock Fee Structure |
| `POST /api/v1/fee-structures/{structure_id}/unlock` | Unlock Fee Structure |

### Multi-Portal Authentication

| Route | Operation |
| --- | --- |
| `POST /api/v1/auth/login` | Unified Login |
| `POST /api/v1/auth/logout` | Unified Logout |

### Parent Portal API

| Route | Operation |
| --- | --- |
| `GET /api/v1/parent/assignments` | Get Parent Ward Assignments |
| `POST /api/v1/parent/attendance/leave` | Request Parent Ward Leave |
| `DELETE /api/v1/parent/attendance/leave/{leave_id}` | Delete Parent Ward Leave Alias |
| `PATCH /api/v1/parent/attendance/leave/{leave_id}/cancel` | Cancel Parent Ward Leave |
| `GET /api/v1/parent/attendance/overview` | Get Parent Ward Attendance Overview |
| `POST /api/v1/parent/auth/change-password` | Parent Change Password |
| `POST /api/v1/parent/auth/login` | Parent Login |
| `GET /api/v1/parent/child/{student_id}/telemetry` | Get Child Telemetry |
| `GET /api/v1/parent/children` | Get Parent Children |
| `GET /api/v1/parent/communications` | Get Parent Communications |
| `POST /api/v1/parent/communications` | Create Parent Communication |
| `PATCH /api/v1/parent/communications/{inquiry_id}/close` | Close Parent Communication |
| `GET /api/v1/parent/context` | Get Parent Context |
| `GET /api/v1/parent/dashboard/telemetry` | Get Parent Dashboard Telemetry |
| `POST /api/v1/parent/fees/installments/{installment_id}/create-order` | Create Parent Payment Order |
| `POST /api/v1/parent/fees/installments/{installment_id}/pay` | Pay Parent Fee Installment |
| `GET /api/v1/parent/fees/ledger` | Get Parent Fee Ledger |
| `POST /api/v1/parent/fees/pay-batch` | Pay Parent Batch Fee Installments |
| `GET /api/v1/parent/fees/receipts/{receipt_id}` | Get Parent Fee Receipt Detail |
| `POST /api/v1/parent/leave-note` | Submit Leave Note |
| `POST /api/v1/parent/profile/correction-request` | Submit Profile Correction Request |
| `GET /api/v1/parent/profile/email-verification` | Parent Email Verification Status |
| `GET /api/v1/parent/remarks` | Get Parent Ward Remarks |
| `POST /api/v1/parent/remarks/{remark_id}/acknowledge` | Acknowledge Parent Ward Remark |
| `GET /api/v1/parent/results/overview` | Get Parent Ward Results Overview |
| `GET /api/v1/parent/results/report-card` | Get Parent Ward Printable Report Card |
| `GET /api/v1/parent/syllabus` | Get Parent Ward Syllabus |
| `GET /api/v1/parent/timetable` | Get Parent Ward Timetable |

### Principal Allocations

| Route | Operation |
| --- | --- |
| `POST /api/v1/principal/allocations/class-teacher` | Assign Class Teacher |
| `DELETE /api/v1/principal/allocations/class-teacher/{section_id}` | Delete Class Teacher Assignment |
| `GET /api/v1/principal/allocations/sections` | Get Sections Allocation Matrix |
| `PUT /api/v1/principal/allocations/sections/{section_id}/class-teacher` | Update Section Class Teacher |
| `GET /api/v1/principal/allocations/sections/{section_id}/subjects` | Get Section Subjects |
| `PUT /api/v1/principal/allocations/sections/{section_id}/subjects` | Update Section Subjects |
| `GET /api/v1/principal/allocations/teachers-list` | Get Teachers List |

### Principal Analytics & Attendance

| Route | Operation |
| --- | --- |
| `GET /api/v1/principal/analytics/classes` | Get Classes Performance Summary |
| `GET /api/v1/principal/analytics/classes/{class_id}/compare-sections` | Compare Sections Performance |
| `GET /api/v1/principal/attendance/overview` | Get Attendance Overview |

### Principal Authentication

| Route | Operation |
| --- | --- |
| `POST /api/v1/principal/auth/change-password` | Change Principal Password |

### Principal Bell Schedules

| Route | Operation |
| --- | --- |
| `GET /api/v1/principal/bell-schedules` | List Bell Schedules |
| `POST /api/v1/principal/bell-schedules` | Create Bell Schedule |
| `GET /api/v1/principal/bell-schedules/allocations/matrix` | Get Class Schedule Allocations |
| `PUT /api/v1/principal/bell-schedules/allocations/matrix` | Bulk Update Class Schedule Allocations |
| `DELETE /api/v1/principal/bell-schedules/{template_id}` | Delete Bell Schedule |
| `GET /api/v1/principal/bell-schedules/{template_id}` | Get Bell Schedule Detail |
| `PUT /api/v1/principal/bell-schedules/{template_id}` | Update Bell Schedule |

### Principal Dashboard

| Route | Operation |
| --- | --- |
| `GET /api/v1/principal/dashboard/stats` | Get Principal Dashboard Stats |

### Principal Directory

| Route | Operation |
| --- | --- |
| `GET /api/v1/principal/directory/classes-sections` | Get Classes Sections List |
| `GET /api/v1/principal/directory/students` | Get Students Directory |
| `GET /api/v1/principal/directory/students/{student_id}/report-card` | Get Student Report Card |
| `GET /api/v1/principal/directory/teachers` | Get Teachers Directory |

### Principal Staff Leave Management

| Route | Operation |
| --- | --- |
| `POST /api/v1/principal/leaves/balances` | Set Staff Leave Balance |
| `GET /api/v1/principal/leaves/requests` | Get All Leave Requests |
| `POST /api/v1/principal/leaves/requests/{request_id}/review` | Review Leave Request |

### Principal Subjects & Class Mapping

| Route | Operation |
| --- | --- |
| `GET /api/v1/principal/classes` | Get Classes Summary |
| `GET /api/v1/principal/classes/{class_id}/subjects` | Get Class Subjects |
| `PUT /api/v1/principal/classes/{class_id}/subjects` | Update Class Subjects |
| `DELETE /api/v1/principal/sections/{section_id}/subjects` | Block Section Subject Delete |
| `GET /api/v1/principal/sections/{section_id}/subjects` | Get Section Inherited Subjects |
| `POST /api/v1/principal/sections/{section_id}/subjects` | Block Section Subject Create |
| `PUT /api/v1/principal/sections/{section_id}/subjects/direct` | Block Section Subject Direct Update |
| `GET /api/v1/principal/subjects` | Get Global Subjects |
| `POST /api/v1/principal/subjects` | Create Principal Subject |
| `GET /api/v1/principal/subjects/global` | Get Global Subjects |
| `DELETE /api/v1/principal/subjects/{subject_id}` | Delete Principal Subject |

### Principal Timetable

| Route | Operation |
| --- | --- |
| `GET /api/v1/principal/timetable/available-teachers` | Get Available Teachers |
| `GET /api/v1/principal/timetable/section/{section_id}` | Get Section Timetable |
| `PUT /api/v1/principal/timetable/section/{section_id}/slot` | Update Timetable Slot |
| `GET /api/v1/principal/timetable/teacher/{teacher_id}` | Get Teacher Timetable |

### Public School Branding

| Route | Operation |
| --- | --- |
| `GET /api/v1/public/schools/{code_or_slug}` | Get Public School By Code Or Slug |

### Service health

| Route | Operation |
| --- | --- |
| `GET /health` | Health Check |

### Shared Academic Context

| Route | Operation |
| --- | --- |
| `GET /api/v1/academic-context/current` | Get Current Academic Context |
| `GET /api/v1/academic-context/years` | Get Accessible Years |
| `GET /api/v1/academic-context/years/{year_id}/terms` | Get Year Terms |

### Student Management

| Route | Operation |
| --- | --- |
| `GET /api/v1/students` | List Students |
| `POST /api/v1/students` | Direct Admit Student |
| `GET /api/v1/students/age-eligibility` | Check Age Eligibility |
| `POST /api/v1/students/age-overrides` | Request Age Override |
| `POST /api/v1/students/age-overrides/{override_id}/decision` | Decide Age Override |
| `POST /api/v1/students/auth/login` | Student Guardian Login |
| `POST /api/v1/students/auth/otp/challenge` | Issue Otp Challenge |
| `POST /api/v1/students/auth/otp/verify` | Verify Otp |
| `POST /api/v1/students/bulk-import` | Bulk Import Students |
| `POST /api/v1/students/classes/{class_id}/sections/{section_id}/resequence-rolls` | Resequence Rolls |
| `GET /api/v1/students/duplicate-check` | Check Duplicates |
| `POST /api/v1/students/rollover/execute` | Rollover Execute |
| `POST /api/v1/students/rollover/preview` | Rollover Preview |
| `DELETE /api/v1/students/{student_id}` | Delete Student |
| `GET /api/v1/students/{student_id}` | Get Student |
| `PUT /api/v1/students/{student_id}` | Update Student |
| `POST /api/v1/students/{student_id}/lifecycle-transition` | Transition Lifecycle |
| `POST /api/v1/students/{student_id}/placement-change` | Change Placement |

### Student Portal API

| Route | Operation |
| --- | --- |
| `GET /api/v1/student/assignments` | Get Student Assignments |
| `POST /api/v1/student/assignments/{assignment_id}/attachment` | Upload Student Assignment Attachment |
| `POST /api/v1/student/assignments/{assignment_id}/submit` | Submit Student Assignment |
| `GET /api/v1/student/attendance/leaves` | Get Student Leaves |
| `POST /api/v1/student/attendance/leaves` | Apply Student Leave |
| `DELETE /api/v1/student/attendance/leaves/{leave_id}` | Cancel Student Leave |
| `GET /api/v1/student/attendance/matrix` | Get Student Attendance Matrix |
| `GET /api/v1/student/attendance/overview` | Get Student Attendance Overview |
| `GET /api/v1/student/attendance/telemetry` | Get Student Attendance Telemetry Compat |
| `POST /api/v1/student/auth/change-password` | Student Change Password |
| `POST /api/v1/student/auth/login` | Student Login |
| `POST /api/v1/student/auth/logout` | Student Logout |
| `GET /api/v1/student/context` | Get Student Context |
| `GET /api/v1/student/dashboard/stats` | Get Student Dashboard Stats |
| `POST /api/v1/student/fees/installments/{installment_id}/create-order` | Create Payment Order |
| `POST /api/v1/student/fees/installments/{installment_id}/pay` | Pay Fee Installment |
| `GET /api/v1/student/fees/ledger` | Get Student Fee Ledger |
| `GET /api/v1/student/fees/receipts/{receipt_id}` | Get Fee Receipt Detail |
| `GET /api/v1/student/homework` | Get Student Homework List |
| `POST /api/v1/student/homework/submit` | Submit Student Homework |
| `GET /api/v1/student/profile` | Get Student Profile Data |
| `GET /api/v1/student/profile/digital-id` | Get Student Digital Id |
| `GET /api/v1/student/queries` | Get Student Academic Queries |
| `POST /api/v1/student/queries` | Create Academic Query |
| `PATCH /api/v1/student/queries/{query_id}/close` | Close Academic Query |
| `GET /api/v1/student/results/overview` | Get Student Results Overview |
| `GET /api/v1/student/results/report-card` | Get Student Printable Report Card |
| `GET /api/v1/student/syllabus` | Get Student Syllabus |
| `PUT /api/v1/student/syllabus/logs/{log_id}/revision` | Update Student Syllabus Revision |
| `GET /api/v1/student/timetable` | Get Student Timetable |
| `GET /api/v1/student/timetable/today` | Get Student Timetable Today |

### Super Admin Audit

| Route | Operation |
| --- | --- |
| `GET /api/v1/super-admin/audit-logs` | List Platform Audit Logs |

### Super Admin Auth

| Route | Operation |
| --- | --- |
| `POST /api/v1/super-admin/auth/login` | Super Admin Login |
| `POST /api/v1/super-admin/auth/logout` | Super Admin Logout |
| `GET /api/v1/super-admin/auth/me` | Super Admin Me |

### Super Admin Plans

| Route | Operation |
| --- | --- |
| `GET /api/v1/super-admin/plans` | List Subscription Plans |
| `POST /api/v1/super-admin/plans` | Create Subscription Plan |
| `PATCH /api/v1/super-admin/plans/{plan_id}` | Update Subscription Plan |

### Super Admin Telemetry

| Route | Operation |
| --- | --- |
| `GET /api/v1/super-admin/dashboard/telemetry` | Get Platform Telemetry |

### Super Admin Tenants

| Route | Operation |
| --- | --- |
| `GET /api/v1/super-admin/tenants` | List Tenants |
| `POST /api/v1/super-admin/tenants/onboard` | Onboard Tenant |
| `DELETE /api/v1/super-admin/tenants/{tenant_id}` | Delete Tenant |
| `GET /api/v1/super-admin/tenants/{tenant_id}` | Get Tenant Detail |
| `POST /api/v1/super-admin/tenants/{tenant_id}/invoices` | Record Tenant Invoice |
| `POST /api/v1/super-admin/tenants/{tenant_id}/reset-admin-password` | Reset School Admin Password |
| `PATCH /api/v1/super-admin/tenants/{tenant_id}/status` | Update Tenant Status |

### Teacher Enrollment & Lifecycle Management

| Route | Operation |
| --- | --- |
| `GET /api/v1/teacher-directory/reference-data` | Get Reference Data |
| `GET /api/v1/teacher-directory/reference-data/districts/{state_code}` | Get Districts By State |
| `GET /api/v1/teacher-employments` | List Teacher Employments |
| `POST /api/v1/teacher-employments` | Create Teacher Employment |
| `DELETE /api/v1/teacher-employments/{employment_id}` | Delete Teacher Employment |
| `GET /api/v1/teacher-employments/{employment_id}` | Get Teacher Profile |
| `PATCH /api/v1/teacher-employments/{employment_id}` | Patch Teacher Profile |
| `POST /api/v1/teacher-employments/{employment_id}/credential-reset` | Reset Teacher Credential |
| `POST /api/v1/teacher-employments/{employment_id}/handover` | Initiate Handover |
| `POST /api/v1/teacher-employments/{employment_id}/qualifications` | Add Qualification |
| `POST /api/v1/teacher-employments/{employment_id}/transitions` | Transition Employment Status |
| `POST /api/v1/teacher-handover-cases/{case_id}/complete` | Complete Handover |
| `POST /api/v1/teacher-handover-cases/{case_id}/items/{item_id}/resolve` | Resolve Handover Item |
| `POST /api/v1/teacher-import-jobs` | Upload Import Dry Run |
| `POST /api/v1/teacher-import-jobs/{job_id}/commit` | Commit Import Job |
| `POST /api/v1/teacher-qualifications/{qualification_id}/verification` | Verify Qualification |

### Teacher Portal API

| Route | Operation |
| --- | --- |
| `GET /api/v1/teacher/assignments` | Get Teacher Assignments |
| `POST /api/v1/teacher/assignments` | Create Teacher Assignment |
| `DELETE /api/v1/teacher/assignments/{assignment_id}` | Delete Teacher Assignment |
| `GET /api/v1/teacher/attendance/analytics` | Get Section Attendance Analytics |
| `POST /api/v1/teacher/attendance/bulk` | Save Bulk Attendance |
| `GET /api/v1/teacher/attendance/monthly-register` | Get Monthly Attendance Register |
| `GET /api/v1/teacher/attendance/sections` | Get Teacher Attendance Sections |
| `GET /api/v1/teacher/attendance/sheet` | Get Daily Attendance Sheet |
| `POST /api/v1/teacher/attendance/submit` | Submit Daily Attendance |
| `POST /api/v1/teacher/auth/change-password` | Teacher Change Password |
| `POST /api/v1/teacher/auth/login` | Teacher Login |
| `GET /api/v1/teacher/context` | Get Teacher Context |
| `GET /api/v1/teacher/dashboard/assigned-classes` | Get Assigned Classes |
| `GET /api/v1/teacher/dashboard/attendance-duty` | Get Attendance Duty |
| `GET /api/v1/teacher/dashboard/birthdays` | Get Classroom Birthdays |
| `GET /api/v1/teacher/dashboard/medical-alerts` | Get Medical Alerts |
| `GET /api/v1/teacher/dashboard/notices` | Get Teacher Notices |
| `GET /api/v1/teacher/dashboard/schedule-today` | Get Dashboard Schedule Today |
| `GET /api/v1/teacher/dashboard/stats` | Get Teacher Dashboard Stats |
| `GET /api/v1/teacher/dashboard/summary` | Get Teacher Dashboard Summary |
| `POST /api/v1/teacher/homework` | Create Homework |
| `GET /api/v1/teacher/leaves` | Get Teacher Leaves |
| `POST /api/v1/teacher/leaves/apply` | Apply Teacher Leave |
| `POST /api/v1/teacher/marks/bulk` | Save Bulk Marks |
| `GET /api/v1/teacher/marks/consolidated-broadsheet` | Get Consolidated Section Broadsheet |
| `PUT /api/v1/teacher/marks/consolidated-broadsheet/remarks` | Save Homeroom Remarks |
| `GET /api/v1/teacher/marks/metadata` | Get Teacher Marks Metadata |
| `GET /api/v1/teacher/marks/sheet` | Get Teacher Marks Sheet |
| `POST /api/v1/teacher/marks/submit` | Submit Teacher Marks |
| `GET /api/v1/teacher/roster/section/{section_id}` | Get Section Roster |
| `GET /api/v1/teacher/schedule/today` | Get Dashboard Schedule Today |
| `GET /api/v1/teacher/students` | Get Teacher Students |
| `GET /api/v1/teacher/students/sections` | Get Teacher Sections |
| `GET /api/v1/teacher/students/{student_id}/report-card` | Get Teacher Student Report Card |
| `GET /api/v1/teacher/syllabus/logs` | Get Syllabus Logs |
| `POST /api/v1/teacher/syllabus/logs` | Create Syllabus Log |
| `PUT /api/v1/teacher/syllabus/logs/{log_id}` | Update Syllabus Log |
| `GET /api/v1/teacher/timetable` | Get Teacher Timetable |
| `GET /api/v1/teacher/timetable/` | Get Teacher Timetable |

### Tenant-Isolated Object Storage

| Route | Operation |
| --- | --- |
| `DELETE /api/v1/storage/delete` | Delete Tenant File |
| `GET /api/v1/storage/download` | Download Tenant File |
| `GET /api/v1/storage/presign` | Get Presigned Download Url |
| `GET /api/v1/storage/quota` | Get Storage Quota Status |
| `POST /api/v1/storage/upload` | Upload Tenant File |

## Standalone API

13 documented operations across 4 groups.

### Service health

| Route | Operation |
| --- | --- |
| `GET /health` | Health Check |

### Super-Admin Auth

| Route | Operation |
| --- | --- |
| `POST /api/v1/super-admin/auth/login` | Login Super Admin |
| `POST /api/v1/super-admin/auth/logout` | Logout Super Admin |
| `GET /api/v1/super-admin/auth/me` | Get Super Admin Me |

### Super-Admin Payments & Balance Sheet

| Route | Operation |
| --- | --- |
| `GET /api/v1/super-admin/balance-sheet/summary` | Get Balance Sheet Summary |
| `PUT /api/v1/super-admin/schools/{school_id}/fee-agreement` | Update Fee Agreement |
| `GET /api/v1/super-admin/schools/{school_id}/payments` | Get School Payments |
| `POST /api/v1/super-admin/schools/{school_id}/payments` | Record School Payment |

### Super-Admin Schools

| Route | Operation |
| --- | --- |
| `GET /api/v1/super-admin/schools` | List Schools |
| `POST /api/v1/super-admin/schools` | Onboard School |
| `DELETE /api/v1/super-admin/schools/{school_id}` | Delete School |
| `POST /api/v1/super-admin/schools/{school_id}/rescue-credentials` | Rescue School Credentials |
| `PATCH /api/v1/super-admin/schools/{school_id}/status` | Update School Status |
