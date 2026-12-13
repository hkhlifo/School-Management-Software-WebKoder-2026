# Pre-SES manual QA runbook

**Coverage through 09 Communication Dashboard.** Use this guide to test the current ERP release candidate from school onboarding through the teacher, student and guardian workflows. Check off each case after running it and record its outcome using the template at the end.

## 1. Prepare the test run

1. Use a disposable local or staging environment with synthetic records. Record the application revision or build label, base URL, browser, date and timezone. Confirm the frontend and API belong to the same release candidate.
2. Create two schools through the Super Admin flow, such as `QA-SCHOOL-A` and `QA-SCHOOL-B`. Give them distinct branding and create a different admin for each. Use separate browser profiles or private windows for conflicting sessions.
3. In School A, prepare one active academic year, a term, two sections, two subjects, two teachers, one principal and at least five students. Assign Teacher A to the first section and Teacher B to the second. Give one guardian two linked children, give another guardian a restricted or no-fee-access link, and keep an unrelated student and guardian for scope checks. Put visibly different test records in School B.
4. Use separate synthetic fee ledgers for paid, unpaid overdue, future due, and overdue without a usable contact. Keep an additional ledger open for cash collection. Prepare a small supported attachment and mixed valid/invalid import files if those flows are in scope.
5. Run in this order. Super Admin onboarding → School Admin setup → Principal allocations → Teacher work → Student and Parent verification → notification and finance regression. Run suspension, reset, rollover and archive checks after the main workflow, using dedicated fixtures when they would change later results.

ERP local entry points are `http://localhost:3000/super-admin/login` for the owner and `http://localhost:3000/login?school=QA-SCHOOL-A` for school accounts when the local stack uses the default frontend port. Use the issued school link if your port or base URL differs.

## 2. Super Admin and school onboarding

| ID | What to do | Expected result |
| --- | --- | --- |
| SA-01 | Open the owner login in a fresh window. Try an incorrect password once, then a valid account. Reload the dashboard. | The failed attempt shows feedback, and the successful login opens the platform dashboard. Reload preserves the valid session. |
| SA-02 | If the compatibility frontend is running on port 3001, open its home and login routes. Open the older ERP Tenants, Plans and Audit URLs. | The compatibility frontend lands in the canonical ERP Super Admin experience. Older ERP links open the corresponding view. |
| SA-03 | In Schools, onboard School A with a new code, branding and initial admin. Complete onboarding once and find the school in the directory. Repeat with School B. | Each school appears once with its own code and status. The credential handover includes the intended school login link. Pause recording during credential display. |
| SA-04 | Repeat onboarding with a school code already used in this run. Search by name and code, open details and refresh. | The duplicate is rejected with feedback. Search and details show the matching school and persisted values. |
| SA-05 | First visit School B's login. Then open School A's handover link in the same browser profile. Sign in as School A's admin and complete the forced password change. | The explicit school code selects School A and its branding. The temporary password triggers rotation, and the normal login succeeds with the new password. |
| SA-06 | Open Plans & Billing. Save a test plan where available, then record a test subscription invoice or renewal for a disposable school and reload. | The saved plan and invoice are visible in the ERP platform. A successful renewal updates that school's expiry, and billing totals follow ERP invoice records. |
| SA-07 | Use a spare school for suspend and reactivate. Try its school login in both states, then reset its admin credentials and retry. | Suspended school access is blocked. Reactivation restores access when the account is active. The reset invalidates old credentials and requires another password change. |
| SA-08 | Open Audit and filter for the onboarding, renewal, status change and reset actions completed in this run. Switch to a dark OS preference if supported. Sign out and reload the protected page. | Supported actions appear against the correct school. The platform remains light and legible. Sign-out returns to login and blocks protected data after reload. |
| SA-09 | On a disposable school, use Manage → Archive school, check login and renewal, then use the Archived filter → Manage → Restore school. Archive again. In an isolated aged fixture, test a wrong code, wrong owner password, unavailable backup and financial retention before testing an eligible purge. | Archive blocks access and renewal. Restore keeps the existing records. Each new archive starts a 30-day recovery window. Failed checks preserve the school. An eligible purge produces a verified private backup and a platform audit entry. |
| SA-10 | If the standalone bridge is explicitly configured in this environment, provision a separate test school through that integration and open the resulting ERP school login. Compare the two stores through their available views. | ERP shows the linked school, tenant, baseline academics and admin. Standalone payments stay in the standalone ledger. Report partial commits or state divergence using `Blocked` if the bridge fixture is unavailable. See the [bridge and platform notes](super-admin-panel-reconciliation.md). |

## 3. School Admin

| ID | What to do | Expected result |
| --- | --- | --- |
| AD-01 | Sign in through the school link, inspect dashboard counts and recent activity, then reload. In a separate session sign into School B and compare. | School branding, counts, active session and activity correspond to the selected school. School B cannot see School A's directory records. |
| AD-02 | In Academics, create an academic year and term, then try overlapping dates. Activate a valid session and inspect the dashboard again. | Valid records persist, invalid date ranges are rejected, and the selected active context reaches downstream screens. |
| AD-03 | In Academics → Classes, create or select classes, offerings and sections. Set a capacity and test a spare student against a full section. | The class and section appear in placement selectors. Capacity violations show feedback and do not create an enrollment. |
| AD-04 | In Academics → Grade Scales, configure bands, inspect boundary marks and publish a version. Try changing a published scale through the available edit controls. | Valid boundaries are saved, invalid overlaps are rejected, and an existing published version remains stable for historical grades. |
| AD-05 | In Students, admit a synthetic student with a guardian relationship and contact data. Reopen details, search and filter by section, and export a filtered CSV. | The student has one school-specific admission number and the expected placement and guardian details. Export matches the filtered test records. |
| AD-06 | Run the Student bulk import with a supported file containing valid and invalid rows. Correct rejected rows and retry. Use a spare student to change sections and view placement history. | Invalid rows are identified, successful records are accounted for once, and the section change is reflected without losing placement history. |
| AD-07 | Preview academic rollover on a separate fixture containing a normal promotion, a retained student and a final-year student. Compare the preview before executing on disposable data. | Preview does not change enrollment. Execution places supported students in the intended destination and preserves previous-session history. |
| AD-08 | From a synthetic student record, open the available certificate controls for a transfer certificate, bonafide certificate or fee estimate. Preview and open the generated file. | The file is readable and shows the selected student, school, date and certificate type. Cancel works before issuance. |
| AD-09 | In Teachers & Handover, add a teacher, filter the list, run the supported bulk import and export, then exercise reset or handover using a spare teacher. | Teacher employment, account status and credentials follow the selected action. A rejected import or blocked handover shows actionable feedback. |
| AD-10 | On the overview, use Principal Portal Access to provision the principal. Sign in as that principal and change the temporary password. | The principal opens the correct portal and school. The old temporary password stops working after successful rotation. |
| AD-11 | In Fees Config, set up a category and fee head, create a fee structure, apply it to a class or cohort and check installment dates and balances in Fee Schedules. | The intended cohort receives the expected ledger entries. Unselected students have no new charges, and dates and totals reconcile. |
| AD-12 | From the school dashboard, open a protected admin page in a signed-out window and then sign out of the active school session. | The protected page prompts sign-in and reload after sign-out does not expose school data. Use `FIN`, `N02` and `D09` cases below for the remaining admin screens. |

## 4. Principal

| ID | What to do | Expected result |
| --- | --- | --- |
| PR-01 | Sign in as the provisioned principal. Check Overview and Directory. Filter students and faculty and inspect one record from the active session. | Counts and directory entries match the school and active context. Directory actions respect the principal's role. |
| PR-02 | In Allocations, assign Teacher A as class teacher and as subject teacher for an eligible subject. Assign Teacher B to the second section. Try an invalid or conflicting allocation using a spare fixture. | Valid assignments persist and drive the teacher roster. Conflicts and qualification rules show feedback. |
| PR-03 | In Subjects, create or select a subject, map it to the correct class or offering, and inspect its curriculum data. | The class shows the intended subject and the allocated teacher can select it in the relevant screens. |
| PR-04 | In Timetable, create or select a bell schedule, assign timings and schedule a class slot. Try a teacher or section overlap at the same time. | Valid slots persist and appear in the relevant portals. Overlapping slots are rejected with a conflict message. |
| PR-05 | In Leaves, create or review a test staff leave through the available controls. Approve or reject a pending item and reload. | The decision, date range and status persist. Rejected or conflicting changes have clear feedback. Keep staff leaves distinct from student leave requests. |
| PR-06 | After Teacher Attendance and Marks cases, open Attendance and Performance. Change class, date or term filters. | Student counts, attendance totals, chronic absence indicators and marks trends match the prepared records where data exists. Empty groups show an empty state. |
| PR-07 | Try opening the principal portal from a teacher-only session, then sign out as principal. | A teacher-only session cannot open principal screens. Principal sign-out clears access on reload. |

## 5. Teacher

| ID | What to do | Expected result |
| --- | --- | --- |
| TE-01 | Sign in as Teacher A. Check Overview, My Roster and My Schedule. Switch available sections and check that Teacher B's unassigned section stays outside your scope. | The roster and timetable match the principal's allocations. Protected pages remain scoped after reload. |
| TE-02 | In Attendance, save a draft covering Present, Absent, Late and Excused. Correct one absence to Present and reload before finalization. | The saved register shows the correction. A draft does not create the finalized-absence alert. |
| TE-03 | Finalize once as the class teacher. In two windows, try a stale draft save or finalize on the same register. Reload and try editing. | The persisted register is read-only. A stale or repeated action cannot rewrite the finalized result or create another alert. |
| TE-04 | In Attendance, inspect the available monthly and student-level summaries after finalization. | Counts and any low-attendance indicator match the saved register and selected period. Verify the cross-panel alert in `N05`. |
| TE-05 | In Assessments & Marks, pick an assigned class, subject and term. Enter marks within range, try a value above the maximum, save and reopen. | Valid scores persist and grading follows the configured scale. An out-of-range score is rejected. |
| TE-06 | Open the class-teacher broadsheet or remarks controls where available. Save a synthetic remark and compare with a teacher who lacks that class role. | The class teacher can review the correct class and record the remark. The other teacher cannot modify that class. |
| TE-07 | In Assignments & Syllabus, record one syllabus or lesson update and publish an assignment with a supported attachment and due date. Use a spare assignment to test the available removal or edit control. | The update and assignment appear for the assigned section only. The file opens, and a permitted change appears on reload. |
| TE-08 | Sign out and revisit Attendance or My Roster. | The session clears. Protected records do not reappear on refresh. |

## 6. Student

| ID | What to do | Expected result |
| --- | --- | --- |
| ST-01 | Sign in as one admitted student and check profile, overview and timetable. Repeat in a separate browser with another student. | Each account sees its own class, schedule, and overview figures. No other student's data appears after switching accounts. |
| ST-02 | In Assignments, find the teacher's assignment, filter it, open its attachment and use the available submission control. Reload. | The assigned student can see the task, open its file and see their own saved submission state. A different section does not receive the task. |
| ST-03 | Open Attendance for the finalized date and change the month. Submit a test leave, try overlapping dates and cancel a pending request where available. | Attendance reflects the register. A valid leave persists, overlaps show feedback, and the cancelled request changes state. |
| ST-04 | In Syllabus, select the subject, check the teacher's update and change a confidence or progress value where available. | The correct curriculum appears and the student's saved value persists in that account. |
| ST-05 | In Results, select the term and view or print the report card. Compare a partially graded case with a completed case. | Marks, grades and totals match teacher entries. Incomplete evaluation does not show a misleading final rank. |
| ST-06 | Open Fees, review balances and an existing receipt, then check the online checkout affordance. | The ledger and receipt belong to the student. This release reports online checkout as unavailable while provider integration is pending. |
| ST-07 | Open Queries and submit a synthetic question using the available controls. Reload the conversation, sign out and revisit. | The question saves under the student and correct teacher or subject. A signed-out visitor cannot read the conversation. |

## 7. Parent or guardian

| ID | What to do | Expected result |
| --- | --- | --- |
| PA-01 | Sign in as the guardian linked to two children. Compare the family overview with each child's view. Switch children and reload an open detail page. | Children, totals and detail data follow the selected ward. An unrelated student never appears in the selector. |
| PA-02 | Compare Timetable, Homework and Syllabus for both children, including the assignment created in `TE-07`. | Class and subject data change with the ward. A guardian can review homework and attachments while assignment submission stays with the student. |
| PA-03 | Open Attendance for each child. File a test leave, try an overlapping request and cancel a pending request. | Requests and status are attached to the correct child. The matching student view shows shared leave history where supported. |
| PA-04 | In Results, change term and child, then preview or print the report card. Review and acknowledge a teacher remark where the control is available. | Report data belongs to the selected child and term. A supported acknowledgement persists on reload. |
| PA-05 | In Communications, create a teacher inquiry or PTM request using the allocated teacher list. Reload and close a test inquiry. | Only available allocated teachers are selectable. The request and resulting status persist under the selected child. |
| PA-06 | In Fee Invoices, check a ward balance, open the correct receipt and compare family totals where available. Sign in as a guardian without fee access and compare. | Balances and receipt links match the correct child. Restricted access hides or denies the protected fee records. Online checkout follows `FIN-07`. |
| PA-07 | Compare pickup access for an authorized and restricted guardian wherever the pickup pass is shown. If a profile correction control is exposed, submit a synthetic correction and check its acknowledgement. | Pickup authorization follows the relationship. An available correction flow reports a request. Pause recording while a pickup QR is displayed. |
| PA-08 | Revoke one test ward's access using the supported admin or fixture path. Reload in the parent session and try to select that ward. Sign out. | The revoked ward and associated protected data are inaccessible. The other valid ward remains available. |

## 8. Notifications before SES

Run the browser cases with the synthetic records above. Cases mentioning a simulation worker require the dedicated local setup from the [04B worker guide](notifications/04b-worker-scheduler-implementation-report.md).

| ID | Module | What to do | Expected result |
| --- | --- | --- | --- |
| N02-01 | 02D admission verification | Compare newly admitted guardians with usable, missing, invalid and already verified test email records. Open Admin → Email Verification and the related Parent overview. | Admin counts reflect the fixtures. The parent banner reflects the authenticated guardian's current email status. |
| N02-02 | 02D verification links | Open a valid link from the existing synthetic test transport. Preview it without confirming, then click Confirm email and reload Parent. Try expired, invalid and reused fixtures separately. | Preview leaves state unchanged. Confirmation updates the right guardian once. Invalid, expired and reused fixtures get appropriate feedback. |
| N02-03 | 02D bulk verification | Review the dry run, explicitly queue a batch and check recent job counts. Refresh or continue the job where available. Repeat with a fixture that includes an existing invitation. | Dry run creates no job. Queue and continue preserve counts and cursor. Verified, restricted and already-pending recipients are handled without duplicate invitation work. |
| N04-01 | 04A outbox and 04B scheduler | Create an eligible invitation and a due reminder in the fixture. Observe school-scoped activity before and after a simulation tick. Recheck after the next tick. | New work starts pending and moves to its recorded outcome. Due work is rediscovered once, and results are identified as simulation. Ambiguous work appears held when that fixture is present. |
| N04-02 | 04B eligibility and recovery | With operator assistance, use the existing synthetic suppression, quota, deferred, lease or held fixtures and observe the corresponding worker and dashboard result. | Suppressed or deferred work stays in its expected state. Resumed eligible work is deduplicated. Recovery scenarios requiring process control are listed in section 11. |
| N05-01 | 05A and 05B absence alerts | After `TE-02`, check Parent Attendance before finalizing. After `TE-03`, wait for the simulation worker and open the affected ward again. | Exactly one alert appears for the remaining finalized absence. The corrected absence, other statuses and duplicate finalization produce no additional alert. |
| N05-02 | 05B guardian eligibility | Compare eligible, unrelated, opted-out and restricted guardians. Revoke the attendance permission of an eligible guardian through the supported fixture path and reload. | The alert stays visible only to eligible linked accounts. The revoked guardian loses visibility. |

## 9. Finance, reminders and payment confirmations

| ID | Module | What to do | Expected result |
| --- | --- | --- | --- |
| FIN-01 | 06A single reminder | In Fee Schedules or Fee Structures, simulate a reminder for an overdue ledger with a usable contact. Repeat for the same ledger on the same school-local day. Try a ledger missing a contact. | The first reminder is recorded as simulated, the repeat does not add a record, and the missing contact yields feedback. |
| FIN-02 | 06A overdue batch | From Fee Schedules, run the overdue reminder batch. Compare overdue unpaid, paid and future-due fixtures and review reminder history. | Recorded and skipped counts match the data. Paid and future ledger fixtures are excluded from the batch. |
| FIN-03 | 06B automatic reminder | With the separate automatic reminder flag enabled in the disposable worker, use the configured school day and timezone. Include one ledger already handled manually. Observe one scan and a subsequent tick. | Only eligible overdue ledgers get simulated records, and the manual overlap or a repeated scan does not create a duplicate. A school with the reminder setting off is excluded. |
| FIN-04 | 07A admin collection | In Fee Schedules, open an unpaid test ledger, record a valid partial payment and check balance, history and receipt. Try a separate out-of-range or over-balance amount. | A valid amount posts one payment and receipt with the exact remaining balance. The invalid amount leaves the ledger unchanged and shows feedback. |
| FIN-05 | 07A POS cash and drawer | In Fees → POS, open a test cashier shift, record one cash payment with denominations and change, check totals, then close and reconcile the shift. | Receipt amount, change and recorded cash reconcile with the ledger and drawer totals. Closed or invalid drawer actions cannot create a successful cash posting. |
| FIN-06 | 07B parent payment confirmation | Process the payment event in the simulation worker, then open Parent → Fee Invoices as an eligible guardian. Compare the amount and receipt link with the admin receipt. Repeat the worker tick. | One confirmation per committed receipt is visible to the eligible guardian. The link opens the same receipt, and repeat processing does not duplicate the confirmation. |
| FIN-07 | 07A checkout availability | In Student Fees and Parent Fee Invoices, inspect checkout and family payment availability in the current release. Review receipts from staff payments. | Checkout reports unavailable with the provider unconfigured. Existing legitimate receipts remain viewable to eligible accounts. |
| FIN-08 | 07B guardian access and preferences | With distinct test guardians, compare a permitted payer with an unrelated or opted-out guardian, and test a school with confirmations disabled. Revoke fee access after a successful delivery and reload. | Confirmation visibility follows school settings, preferences and current fee access. Unauthorized guardians cannot open the receipt. |

## 10. Firebase Push and Communication Dashboard

| ID | Module | What to do | Expected result |
| --- | --- | --- | --- |
| P08-01 | 08 simulation | In the isolated environment with migration 020 applied, ask the fixture operator to enroll a synthetic device through the test parent API. With push simulation enabled, generate a new eligible absence and payment confirmation and inspect the Communications queue. | Each opted-in device produces one push simulation event per eligible notification. Without simulation enabled, the existing in-app flow still works and produces no push event. |
| P08-02 | 08 consent and revocation | Through the test API, compare explicit consent, repeat enrollment, a second account trying the same synthetic token, and owner revocation before the worker runs. Use a dedicated fixture for each case. | Repeat enrollment is idempotent for the same owner. Another account cannot take ownership. Revoked devices and newly ineligible guardians are cancelled before simulated processing. |
| P08-03 | 08 browser and device limit | Check that the current browser UI still displays the in-app alerts from `N05-01` and `FIN-06`. | The current release supports backend simulation. Record Firebase browser permission prompts, live device delivery and token rotation as `Deferred` until the browser SDK and provider are integrated. |
| D09-01 | 09 navigation and filters | As School A admin, open Communications from the sidebar on desktop and mobile. Check counts, refresh, and filter by event and status. Select a combination with no matches and then clear filters. | The page is reachable on both layouts, workflow filters match the latest selection, and the empty state is clear. School-wide counts and delivery attempts are independent of workflow filters. |
| D09-02 | 09 delivery meaning | Compare a processed in-app workflow, a fee scan and a push simulation with email delivery attempts available in the fixture. Compare attempt number, status and source. | Workflow processing stays in Recent workflows. Delivery history keeps its stored source, including Simulation or Legacy if present. A processed workflow is not evidence of live delivery. |
| D09-03 | 09 access and freshness | Refresh after a new synthetic event, open the links to Email Verification and Fees, then compare the page in School B's admin session and a signed-out session. | The view updates without sending anything. Links land in the admin screens. Each school sees its own data and protected information stays behind sign-in. |

## 11. Operator and deferred checks

Use [the final verification checklist](final-verification-checklist.md) as the detailed source for operational QA. Mark a case `Blocked` when a configured fixture or operator is needed, or `Deferred` when its feature is still pending.

| ID | Check with the operator | Evidence to collect |
| --- | --- | --- |
| OP-01 | 02A, 02B, 02C and 02E database roles, migration history, two-school scope, restricted grants and pooled connections. | Sanitized school A/B outcomes, approved role or migration evidence, and confirmation that an unrelated tenant cannot see records. [02E staging runbook](notifications/02e-staging-cutover.md) |
| OP-02 | Ingress, TLS, login throttling, Turnstile, session expiry, logout and verification URL redaction through the staged proxy. | Visible success or rejection messages and sanitized header or log evidence. Use only the dedicated test configuration. [02E staging runbook](notifications/02e-staging-cutover.md) |
| OP-03 | 04B recovery across an isolated broker restart or interrupted worker, and 06B monthly scan continuation. | Before and after queue counts, a held case and a resumed case, with evidence that there was no duplicate. Have the fixture operator execute process-control steps. [04B guide](notifications/04b-worker-scheduler-implementation-report.md) · [06B report](notifications/component-06b-automatic-fee-reminders-report.md) |
| OP-04 | 07A staged cashier concurrency, representative database grants and payment reconciliation. | Exact totals before and after. Mainline POS and staff collection are testable now. Cash retry after a lost response and real online capture or callbacks are deferred until those integrations are available. [07A report](notifications/component-07a-payment-workflow-reliability-report.md) |
| OP-05 | 08 PostgreSQL migration and school isolation, then 09 dashboard list limits, stable ordering and staging-sized history. | Sanitized database and API results from two schools. Confirm the dashboard returns operational fields only and apply the final QA's query-volume checks. [Final verification checklist](final-verification-checklist.md) |
| OP-06 | Provider-only scenarios. Real SES sends, delivery callbacks and reconciliation belong to Component 03. Live Firebase delivery requires browser SDK, credentials and staged device checks. | Record these as deferred for this run. A simulated or validation-only response is not proof of delivery. [Notification tracker](notifications/implementation-tracker.md) |

## 12. Record and share results

1. Make one short clip per panel or connected flow. If several cases share a clip, note a timestamp for each one.
2. Start with the case ID, test school, role and starting screen. Show the action, the visible result and a reload where persistence is part of the case. For a cross-panel flow, show both sides or share paired clip timestamps.
3. Pause or crop recordings while temporary credentials, password fields, verification URLs, pickup QR codes or tokens are visible. Use only synthetic records and send sanitized clips or screenshots. Avoid sharing cookie headers, raw app logs, real contact details or payment data.
4. Use `Pass`, `Fail`, `Blocked` or `Deferred`. Include expected and actual behavior for failures. Record an error message if visible. A screenshot and written steps are sufficient when video is unavailable.

| Case | School and role | Expected | Actual | Result | Clip and timestamp |
| --- | --- | --- | --- | --- | --- |
| TE-03 | QA-SCHOOL-A, class teacher | Finalized register stays read-only | | | `Teacher.mp4 03:12` |
| FIN-06 | QA-SCHOOL-A, guardian | One confirmation opens the matching receipt | | | `Finance-to-Parent.mp4 02:40` |
| D09-01 | QA-SCHOOL-A, admin | Filters and refresh reflect queue state | | | `Communications.mp4 01:15` |

When reporting a failure, include the case ID, the action just before the issue, whether it reproduces after refresh, the browser and the build label. Share the failing case even if an earlier step prevents later checks.
