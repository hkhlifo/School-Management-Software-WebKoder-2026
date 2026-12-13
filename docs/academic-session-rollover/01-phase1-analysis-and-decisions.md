# Academic Session Rollover & Student Lifecycle Architecture
## Phase 1: Analysis and Decisions

**Author:** Principal School Systems Architect  
**Project:** Multi-Tenant School Management Platform (SaaS)  
**Status:** Under Review (Phase 1 Complete — Awaiting Approval)  
**Target Milestone:** Academic Session Rollover Engine (2026-27 → 2027-28+)  

---

## 1. Feature Restatement

The **Academic Session Rollover Engine** is the institutional transition mechanism that executes the chronological progression of an entire school from one academic year ($T$) to the next ($T+1$).

When an authorized administrator creates or prepares a new academic session:
1. **Structural Continuity ($R1$):** Core operational scaffolding—permanent classes, section topologies, subject registries, grading scales, and fee templates—is cloned into the new session as editable draft offerings so administrators never rebuild baseline configuration from scratch.
2. **Deterministic Cohort Progression ($R2$):** Active, eligible students are automatically advanced along an ordered, non-linear class sequence (Class $N \to N+1$), preserving historical records without mutation.
3. **Institutional Exit ($R3$, $R4$):** Terminal cohort students reaching the school's configurable exit boundary (e.g., Class 10, Class 12, or Class 8) transition to `PASSED_OUT` (Alumni) status, terminating active academic enrollment while archiving academic transcripts, fee histories, and disciplinary records.
4. **Historical Immutability ($R5$):** Prior session data (class placements, attendance, marks, term report cards, fee transactions, timetable slots) remains frozen, read-only, and auditable. Promotion produces new per-session enrollment instances rather than mutating historical records.

---

## 2. Core Architectural Decision: Student Placement & Temporal Modeling

### The Core Architectural Dilemma
Should a student's class and section placement be stored directly on `student_profiles`, or in a separate per-session `student_enrollments` association record?

```mermaid
classDiagram
    direction LR
    class StudentProfile {
        +VARCHAR id PK
        +VARCHAR admission_number UK
        +VARCHAR current_academic_year_id FK
        +BOOLEAN is_graduated
        +TIMESTAMP graduated_at
    }

    class StudentEnrollment {
        +VARCHAR id PK
        +VARCHAR student_id FK
        +VARCHAR academic_year_id FK
        +VARCHAR class_id FK
        +VARCHAR section_id FK
        +VARCHAR roll_number
        +VARCHAR status
    }

    class AcademicYear {
        +VARCHAR id PK
        +VARCHAR name
        +VARCHAR status
    }

    StudentProfile "1" --> "many" StudentEnrollment : historical timeline
    StudentEnrollment "many" --> "1" AcademicYear : temporal boundary
```

### Recommendation: Separation of Master Identity from Temporal Enrollments
We enforce **Model B: Decoupled Per-Session Enrollments** (`student_enrollments`).
* `student_profiles`: Represents the permanent student identity (admission number, personal identity, date of birth, emergency contacts, parent links, graduation state).
* `student_enrollments`: Represents the temporal academic contract `(student_id, academic_year_id, class_id, section_id, stream_id, roll_number, status)`.

### Technical Justification Against Requirement R5
1. **Zero-Loss Auditing:** School regulations require five to ten years of historical audit trails. When an inspector audits attendance for a student during Term 2 of 2025-26, the query `SELECT * FROM attendance_records WHERE academic_year_id = 'ay-2025-26'` must correlate with the exact class and section the student occupied during that session.
2. **Preventing Broken Foreign Key Cascades:** In `sms_db`, foreign keys on `attendance_records`, `exam_marks`, and `fee_payments` reference both `student_id` and `class_id`/`section_id`. If `student_profiles.class_id` is overwritten on promotion:
   * Querying past report cards produces "temporal schizophrenia" (e.g., generating an 8th-grade marksheet using 9th-grade fee groups or section teachers).
   * Grade point average (GPA) recalculations for alumni collapse because the student no longer has an active class.
3. **Database Invariant:** A strict compound unique constraint `UNIQUE (student_id, academic_year_id)` ensures a student can hold exactly one primary enrollment per session, while allowing an unbounded chronological history across multiple years.

### Pitfalls of the Overwriting Model (Anti-Pattern)
* **Disaster on Day 1 of Next Session:** While administrators run the promotion routine in May, classes are still finalizing supplementary exams, attendance shortages, or pending fee collections for the closing session. Overwriting class pointers instantly invalidates current report cards and ongoing audits.
* **Loss of Repeating History:** If a student repeats Class 9, overwriting destroys evidence that the student spent two distinct academic years in Class 9 with distinct report cards and roll numbers.

---

## 3. Data Classification Matrix

| Entity | Classification | Technical Justification |
| :--- | :--- | :--- |
| **Permanent Classes (`classes`)** | **MASTER RECORD** | Permanent curricular entities (`cls-class1`, `cls-class10`). Unaffected by rollover; remain constant across sessions. |
| **Academic Offerings (`academic_class_offerings`)** | **CARRY OVER** | Copied into new session with `status = 'ACTIVE'` to represent available classes for the new academic calendar. |
| **Sections (`sections`)** | **CARRY OVER** | Cloned and mapped to new session offerings with capacity and room number defaults, allowing admin overrides. |
| **Streams (`streams`)** | **CARRY OVER** | Academic tracks (Science, Commerce, Arts) carry over as structural options for senior classes. |
| **Subjects (`subjects`)** | **CARRY OVER** | Master subject catalog carried over; syllabus mappings copied as default curriculum for new session. |
| **Class-Subject Mappings** | **CARRY OVER** | Preserved from prior year so timetable generators and exam planners have baseline course configurations. |
| **Class Teachers** | **START FRESH** | Teacher room/class assignments change yearly due to staff turnover, workload balancing, and reassignments. |
| **Teacher-Subject Allocations** | **START FRESH** | Pedagogical workload reallocated each session; copying stale assignments causes silent unauthorized gradebook edits. |
| **Grade Scales & Rules** | **CARRY OVER** | Evaluative frameworks carry forward by pointing to published, immutable `grade_scale_versions`. |
| **Fee Structures (Categories/Slabs)** | **CARRY OVER (DRAFT)** | Tuition slabs cloned as inactive drafts for admin adjustment before fee generation; prevented from auto-charging. |
| **Student Enrollments** | **CARRY OVER (PROMOTED)** | Generated via deterministic batch promotion engine with status `ACTIVE` in new session. |
| **Parent-Student Links** | **MASTER RECORD** | Familial relationships are immutable biological/legal bonds independent of academic session. |
| **Timetable & Slots** | **START FRESH** | Weekly bell schedules and teacher period matrices are blank until rebuilt against new staffing. |
| **Academic Calendar & Holidays** | **START FRESH** | Public holidays, term dates, and examination windows shift yearly and must be entered per session. |
| **Attendance Records** | **FROZEN HISTORY** | Strictly bound to prior session's `academic_year_id`; permanently read-only once closed. |
| **Exams & Marksheets** | **FROZEN HISTORY** | Prior assessment series, question papers, and marks remain locked in historical archives. |
| **Fee Invoices & Payments** | **FROZEN HISTORY** | Legal accounting ledgers remain permanently bound to prior session; balances carry forward via ledger transfers. |
| **Student Disciplinary Logs** | **FROZEN HISTORY** | Incident history remains on student profile; session-specific conduct flags reset in new session. |

---

## 4. Architectural Decision Inventory

### D1: Rollover Execution Lifecycle Trigger
* **Recommendation:** **Three-Stage Staged Execution:** `Draft Session Creation` $\to$ `Dry-Run Rollover Preview` $\to$ `Async Batch Commit` $\to$ `Activation`.
* **Alternatives:**
  1. *Immediate Run at Session Creation:* Rejected. Admin cannot review edge cases, capacity overflows, or retainees prior to record creation.
  2. *Automatic Run at Session Activation:* Rejected. High risk; session switches live immediately without verification window.
* **Trade-off:** Requires a dedicated staging/preview table or simulation state, but guarantees zero-risk dry runs and atomic reconciliation before committing.
* **Decision Needed from User:** **YES** — Confirm acceptance of the 3-stage preview $\to$ commit $\to$ activate workflow.

---

### D2: Section Mapping & Section Balancing
* **Recommendation:** **Direct Section Preservation by Default with Capacity Safeguards.**
  * Student in `Class 5 - Section A` promotes directly to `Class 6 - Section A`.
  * If target class has fewer sections (e.g., 5 sections in Class 5 collapsing into 3 sections in Class 6), excess students queue into an `UNALLOCATED_SECTION` holding pool for manual assignment.
* **Alternatives:**
  1. *Random Balancing:* Rejected. Disrupts student cohorts and parental expectations without administrative intent.
  2. *Leave Section Blank:* Rejected. Leaves students in limbo; blocks attendance taking on Day 1.
* **Trade-off:** Direct mapping is predictable; unallocated exceptions are flagged in the preview for admin resolution.
* **Decision Needed from User:** **YES** — Confirm default policy: retain section letters (5-A $\to$ 6-A) vs reset to unallocated.

---

### D3: Roll Number Strategy
* **Recommendation:** **Reset to `NULL` / Configurable Auto-Generation Post-Rollover.**
  * Roll numbers are wiped during rollover (`roll_number = NULL`).
  * Admin initiates "Generate Roll Numbers" using a selected sorting heuristic (e.g., Alphabetical by First Name, Admission Number Order, Gender-segregated Alphabetical).
* **Alternatives:**
  1. *Copy Previous Roll Number:* Rejected. With dropouts, pass-outs, and retainees, gaps immediately corrupt attendance registries.
  2. *Force Automatic Alphabetical Re-indexing:* Rejected. Some state boards mandate admission-number ordering or gender-based roll numbers.
* **Trade-off:** Roll numbers must be generated after student rosters stabilize, prior to attendance initiation.
* **Decision Needed from User:** **YES** — Confirm whether roll numbers should be wiped for batch re-generation or preserved where possible.

---

### D4: Non-Promotable Student Statuses
* **Recommendation:** **Explicit Exclusion Filter.**
  * Students marked with lifecycle status `TRANSFERRED`, `DROPPED`, `SUSPENDED`, `EXPELLED`, or `DECEASED` in session $T$ are **excluded** from rollover.
  * Their record remains frozen in session $T$. No new enrollment row is created in session $T+1$.
* **Trade-off:** Prevents ghost enrollments and inflated capitation figures.

---

### D5: Detained / Repeating Students (Hold-Back in Preview)
* **Recommendation:** **Pre-Commit Override in Preview Interface.**
  * Rollover preview lists all students with default action `PROMOTE (Class N+1)`.
  * Admin can toggle individual student action to `RETAIN (Repeat Class N)` or `DETRACT (Class N-1)` with required audit remarks (e.g., "Academic failure in Term 3", "Parental request").
  * On commit, retained students receive an enrollment in session $T+1$ at their current class level (`status = 'REPEATING'`).
* **Trade-off:** Fulfills automatic promotion default while giving administrators precise pedagogical discretion.

---

### D6: Outstanding Fee Balances
* **Recommendation:** **Independent Ledger Arrears Migration (`Fee Opening Balance`).**
  * Rollover does not block academic promotion due to unpaid fees (protecting child right to education regulations).
  * System calculates net arrears in session $T$ (`total_invoiced - total_paid`) and creates an opening balance ledger entry in session $T+1$ linked to `student_id`.
  * Student profile is flagged with `has_unpaid_arrears = TRUE` for administrative bursary alerts.
* **Alternatives:**
  1. *Block Promotion until Fees Cleared:* Rejected. Highly disruptive and violates education norms in multiple jurisdictions.
  2. *Ignore Old Balances:* Rejected. Causes fiscal loss and breaks accounting continuity.
* **Trade-off:** Separates academic progression from financial accounting while ensuring financial claims persist across sessions.
* **Decision Needed from User:** **YES** — Confirm arrears carry-forward as opening balance vs report flag only.

---

### D7: Pass-Out (Alumni) Cohort Lifecycle
* **Recommendation:** **Status Transition to `PASSED_OUT` with Dual-Context Parent Handling.**
  * Student record updated: `is_graduated = TRUE`, `graduated_at = session.end_date`.
  * No new enrollment record created in session $T+1$.
  * Student portal login downgraded to **Read-Only Alumni Portal** (transcript downloads, certificate requests, alumni directory).
  * **Parent Accounts:**
    * If parent has **other enrolled children**: Parent login retains active portal access with the graduated child moving to "Alumni" tab.
    * If graduated student was the **only child**: Parent account transitions to read-only alumni mode.
* **Certificates:** Instant eligibility for Transfer Certificate (TC), School Leaving Certificate (SLC), and Consolidated Marksheet generation.

---

### D8: New Admissions & Mid-Year Transfers
* **Recommendation:** **Session-Tagged Intake Pipeline.**
  * Incoming admissions (e.g., new Nursery or Class 1 cohorts) are accepted via the Admissions Module directly into session $T+1$ with `status = 'ENROLLED_PENDING_SESSION'`.
  * Rollover does not touch these pre-enrolled records; they automatically activate when session $T+1$ becomes `ACTIVE`.
  * Mid-year transfers entering session $T$ after rollover has been previewed trigger a warning dialog to reconcile session $T+1$ enrollment.

---

### D9: Teacher Assignments
* **Recommendation:** **START FRESH.**
  * Teacher allocations, class-teacher assignments, and period loads are left blank for session $T+1$.
  * An optional "Copy Previous Staff Assignments as Draft" utility is provided as a secondary tool in the Staff Scheduling module, not coupled to student rollover.

---

### D10: Ordered Class Ladder vs Number Parsing
* **Recommendation:** **Explicit Sequence Index (`classes.order_index`).**
  * The system never parses numeric characters from class names (`Class 1` $\to$ `Class 2` or `Nursery` $\to$ `LKG`).
  * Progression follows strictly by ordering:
    $$\text{Target Class} = \text{argmin}_{c \in \text{classes}} (c.\text{order\_index} > \text{current}.\text{order\_index})$$
  * Final class is defined dynamically:
    $$\text{Final Class} = \text{argmax}_{c \in \text{classes}} (c.\text{order\_index})$$ or via a tenant configuration key `academic.final_class_id`.

---

### D11: Skipped Years & Greenfield Genesis
* **Recommendation:**
  * **Genesis Session ($T_0$):** If no prior session exists, rollover is disabled; system displays "Initial Cohort Setup" allowing direct bulk student imports.
  * **Discontinuous Sessions:** If an administrator creates session 2028-29 when the active session is 2026-27, rollover requires explicit confirmation of source session (`source_year_id`), validating against accidental multi-year skips.

---

## 5. Exhaustive Edge-Case Inventory

| Scenario | Risk | Mitigation & Intended Behavior |
| :--- | :--- | :--- |
| **1. Admin clicks Rollover twice** | Duplicate enrollments; race condition | Database-level distributed lock (`pg_try_advisory_xact_lock`) + Idempotency Token per rollover run. Immediate HTTP 409 if run in progress. |
| **2. Partial crash mid-run (e.g., DB disconnect at student 800/1500)** | Inconsistent database; half school promoted | All operations run within an ACID database transaction or chunked saga with deterministic savepoints. If unhandled error occurs, full transaction rolls back; status marked `FAILED` with retry capability. |
| **3. Two administrators trigger rollover simultaneously** | Conflicting writes; double promotion | Row-level locking on `academic_years` record (`FOR UPDATE NOWAIT`). First transaction proceeds; second fails with clear concurrency error message. |
| **4. Student has profile but no active enrollment in source session** | Student dropped from promotion | Flagged in Preview under "Unenrolled Students". Admin prompted to assign starting class before proceeding. |
| **5. Class has no "Next" class in ladder but is not marked Final** | Deadlock / Null pointer exception | System pre-flight validation verifies complete unbroken sequence from `order_index` 1 to $N$. Fails pre-flight if orphan classes exist. |
| **6. Student already has enrollment in target session (e.g., early admission)** | Duplicate key error on `(student_id, academic_year_id)` | Rollover engine detects existing record; marks student as `ALREADY_ENROLLED` and skips insertion without aborting batch. |
| **7. Class or Section deleted during rollover drafting** | Foreign key violation | Offerings and sections locked against modification during active rollover operation. |
| **8. Session created out of chronological order** | Promoting backwards or skipping sessions | System validates `target_year.start_date > source_year.end_date` and requires explicit confirmation if gap $> 60$ days. |
| **9. High-volume student cohort (5,000+ students)** | Gateway timeout / Worker memory crash | Asynchronous execution via FastAPI background worker with progress streaming via SSE/WebSocket, processed in database chunks of 250 records. |
| **10. User closes browser mid-execution** | Unknown client state | Job runs server-side to completion. When user reconnects, UI queries rollover job status and renders final completion report. |
| **11. Final class altered mid-preview** | Wrong cohort graduated | Pre-flight validation computes cohort against final class setting at moment of execution; locks setting while job is queued. |
| **12. Zero teachers configured in target session** | System lockup | Class rollover succeeds independently of teacher assignments. Warning banner displays on dashboard prompting staffing allocation. |

---

## 6. Blocking Questions vs Architectural Assumptions

### Blocking Questions (User Input Required)
1. **Rollover Execution Timing:** Confirm the staged workflow (`Draft Session` $\to$ `Preview & Exceptions` $\to$ `Execute Rollover` $\to$ `Activate Session`).
2. **Section Assignment Policy:** Should students retain section designations (5-A $\to$ 6-A) automatically, or should all promoted students be placed into an unassigned pool for fresh section sorting?
3. **Roll Number Handling:** Should roll numbers be cleared on promotion for automated re-sequencing, or retained as-is?
4. **Outstanding Fee Arrears:** Confirm that unpaid fee balances carry over as an opening ledger balance rather than blocking promotion.

### Operating Assumptions (Proceeding with these unless overridden)
* **Assumption A1:** Default school ladder in `sms_db` currently comprises Nursery $\to$ LKG $\to$ UKG $\to$ Class 1 through Class 10 (`order_index` 1 to 13).
* **Assumption A2:** Final class setting will be persisted in `school_settings` or `schools` table with key `final_class_id`, defaulting to `cls-class10`.
* **Assumption A3:** Historical sessions remain accessible via session picker dropdown on all operational screens for read-only audit.
* **Assumption A4:** Background rollover tasks will report progress percentage and error summaries to the frontend via polling/status endpoint.
