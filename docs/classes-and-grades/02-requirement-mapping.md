# Requirement Traceability & Gap Analysis: Classes & Grades Module

**Date:** 2026-11-03  
**Status:** Complete  
**Reference Document:** `classes-and-grades-spec.md`  

---

## 1. Prioritization Scheme

- **P0 (Critical / Foundation):** Security, tenant isolation, database referential integrity, historical data protection, zero data loss migration.
- **P1 (Core Academic Domain):** Permanent Classes, Class Offerings, Streams, Sections, capacity enforcement, archival logic.
- **P2 (Grading & Integration):** Grade Scales, versioning, rule definitions, deterministic boundary resolution, examination integration.
- **P3 (UI & Observability):** Frontend screens, filtering, search, audit logging, cache invalidation, edge-case UI states.

---

## 2. Comprehensive Requirement Mapping Table

| Requirement ID | Priority | Specification Summary | Existing Implementation | Identified Gap | Proposed Architectural Change | Dependencies | Target Acceptance Test |
|---|---|---|---|---|---|---|---|
| **REQ-CT-01** | P1 | Support Class Types (Nursery, Primary, Secondary, Higher Secondary) | `class_types` table exists with 5 seeded categories (`NUR`, `PRI`, `MID`, `SEC`, `HIG`). | No API or UI to view or manage Class Types. | Implement CRUD API and model in FastAPI. | `class_types` table | AT-01, AT-04 |
| **REQ-CT-02** | P0 | Every Class references a valid Class Type | `classes.class_type_id` FK exists. | Inactive or cross-tenant Class Types not validated at service layer. | Add service-layer validation ensuring Class Type exists and is active. | `class_types` | AT-01 |
| **REQ-CT-03** | P0 | Class Type ownership explicit (school-owned or shared) | `class_types` has no `school_id` (system-wide reference). | Ambiguous tenant boundary (OI-01). | Support shared system reference types with optional `school_id` for school-specific overrides. | None | AT-04 |
| **REQ-CT-04** | P1 | Class Type codes unique within ownership scope | `code` is unique in Postgres. | Code uniqueness not scoped by school if school-owned types added. | Add composite unique constraint `(COALESCE(school_id, 'GLOBAL'), code)`. | `class_types` | AT-01 |
| **REQ-CT-05** | P0 | Referenced Class Type cannot be hard-deleted | FK constraint `classes.class_type_id` is `RESTRICT`. | No service check before deletion; returns raw DB error if attempted. | Enforce service-layer dependency check and safe archival. | `classes` | AT-15 |
| **REQ-CT-06** | P0 | Scoped view/management within authorized tenant | No endpoint exists. | Missing authorization and scoping. | Protect `/academic-structure/class-types` with RBAC. | Tenant Context | AT-29 |
| **REQ-CL-01** | P1 | Class represents permanent grade definition | `classes` table exists with 13 rows. | `classes` has `academic_year_id` column, conflating definition with delivery. | Decouple Class from academic year; make `academic_year_id` obsolete on `classes`. | Migration | AT-01 |
| **REQ-CL-02** | P0 | Class belongs to exactly one school and one Class Type | `classes.class_type_id` exists; **`school_id` is missing**. | Severe tenant isolation gap. Any query by class ID lacks tenant scope. | Add `school_id` column, FK to `schools.id`, and backfill with `'sch-main'`. | `schools` | AT-01, AT-03 |
| **REQ-CL-03** | P1 | Class names unique within school (normalized) | No unique constraint on `classes.name`. | Duplicate class names allowed in DB. | Add unique index on `(school_id, LOWER(TRIM(name)))`. | `classes` | AT-02, AT-03 |
| **REQ-CL-04** | P2 | Configurable integer order index | `classes.order_index` exists (default 0). | Unordered API retrieval. | Order list responses by `order_index ASC`. | `classes` | AT-01, AT-35 |
| **REQ-CL-05** | P1 | Stream requirement configuration (`has_streams`) | `classes.has_streams` boolean column exists. | No business logic validates Section streams against this flag. | Enforce that stream-required classes mandate streams on sections. | `sections`, `streams` | AT-09, AT-10 |
| **REQ-CL-06** | P0 | Deactivate or archive after dependency check | `is_active` boolean exists; no archive lifecycle. | Deleting class can break enrollments/attendance or throw unhandled DB errors. | Implement `archive_class()` checking 8 dependent modules. | Audit, Dependencies | AT-15 |
| **REQ-CL-07** | P1 | Class definition not duplicated for new Academic Year | Classes were previously recreated per year. | Structural duplication across years. | Permanent Classes reused across years via `academic_class_offerings`. | `academic_class_offerings` | AT-05 |
| **REQ-CL-08** | P0 | Only authorized Admin can mutate Classes | No endpoints exist. | No RBAC guards. | Restrict Class mutations to `ADMIN` role. Read-only for `PRINCIPAL`. | RBAC middleware | AT-25, AT-29 |
| **REQ-CL-09** | P1 | Class names normalized for comparison | Case-sensitive lookup. | "Class 10" and "class 10" could co-exist. | Case-insensitive trim and unique database functional index. | Postgres Index | AT-02, AT-31 |
| **REQ-OFF-01** | P1 | Connects permanent Class to Academic Year within same school | Does not exist. | Missing table and domain entity. | Create `academic_class_offerings` table with `school_id`, `class_id`, `academic_year_id`. | `classes`, `academic_years` | AT-05 |
| **REQ-OFF-02** | P0 | Prevent duplicate offerings for same (class, year) | Does not exist. | Uncontrolled duplicate yearly offerings. | Unique constraint `(school_id, class_id, academic_year_id)`. | PostgreSQL DB | AT-06 |
| **REQ-OFF-03** | P1 | Sections belong to an Academic Class Offering | `sections.class_id` and `academic_year_id` exist. | Sections not parented by Offering. | Add `class_offering_id` to `sections`; backfill from existing rows. | Migration | AT-05, AT-10 |
| **REQ-OFF-04** | P1 | Operational records resolve Offering & Section | Records link to `class_id` + `academic_year_id`. | Indirect resolution without explicit offering validation. | Add helper service to resolve active Offering for enrollments. | `student_enrollments` | AT-36 |
| **REQ-OFF-05** | P1 | Historical Offerings remain available for reporting | Not modeled. | Risk of losing yearly context upon year closure. | Historical offerings queryable by year ID with read-only state. | API Filters | AT-37, AT-38 |
| **REQ-OFF-06** | P0 | Cannot reference Academic Year from another school | Not enforced. | Cross-tenant foreign key linkage possible. | Validate `academic_year.school_id == offering.school_id` at service & composite FK level. | Tenancy Check | AT-07 |
| **REQ-OFF-07** | P1 | Explicit lifecycle status consistent with Academic Years | Not modeled. | No lifecycle status on offerings. | Add `status` enum (`PLANNED`, `ACTIVE`, `CLOSED`, `ARCHIVED`). | Academic Year service | AT-05 |
| **REQ-OFF-08** | P2 | Retain operational configuration snapshots where needed | Not modeled. | Configuration changes could alter historical records. | Store snapshot metadata if operational rules change. | Audit/JSON | AT-37 |
| **REQ-ST-01** | P1 | School Admin manages school's Streams | `streams` table exists (0 rows). | Missing `school_id` and management API. | Add `school_id` to `streams`; create `/academic-structure/streams` CRUD. | `schools` | AT-08 |
| **REQ-ST-02** | P1 | Name and school-scoped code | `name` and `code` exist on `streams`. | Code is not scoped by `school_id`. | Add unique constraint `(school_id, code)`. | PostgreSQL DB | AT-08 |
| **REQ-ST-03** | P1 | Selectable only for valid Offering permitting streams | Not enforced. | Any stream could be linked to any class. | Validate `class.has_streams == True` before associating stream. | `classes` | AT-09, AT-10 |
| **REQ-ST-04** | P1 | Section under stream-required Offering requires Stream | Not enforced. | Stream-required classes can have unstreamed sections. | Validate `stream_id IS NOT NULL` if `has_streams == True`. | Section Service | AT-09 |
| **REQ-ST-05** | P1 | Section under non-stream Offering cannot have Stream | Not enforced. | Non-stream classes can accidentally have streams. | Reject non-null `stream_id` if `has_streams == False`. | Section Service | AT-09 |
| **REQ-ST-06** | P0 | Referenced Stream cannot be hard-deleted | No checks implemented. | Hard delete could corrupt section and enrollment data. | Prevent hard delete if referenced by sections/enrollments; archive instead. | Section Service | AT-14 |
| **REQ-ST-07** | P1 | Disabling stream requirement rejected if stream sections exist | Not enforced. | Toggling `has_streams` to false orphans existing streamed sections. | Guard update of `classes.has_streams`: block if active streamed sections exist. | Class Service | AT-14 |
| **REQ-ST-08** | P0 | Stream IDs validated against authenticated school | Not enforced. | School A could attach School B's stream to its section. | Validate `stream.school_id == authenticated_school_id`. | Tenant Check | AT-11 |
| **REQ-SEC-01** | P1 | Section belongs to exactly one Academic Class Offering | `sections.class_id` exists directly. | Section not linked to offering. | Add `class_offering_id` foreign key. | Migration | AT-10 |
| **REQ-SEC-02** | P1 | Section has name and school-scoped code | `name` and `code` exist. | Missing `school_id`; code uniqueness not enforced. | Add `school_id`; enforce unique code within school/offering. | Section Model | AT-10, AT-12 |
| **REQ-SEC-03** | P1 | Section may have Stream only when permitted | `stream_id` column exists. | No validation against parent class stream configuration. | Enforce matching stream requirements at service layer. | Class Service | AT-09, AT-10 |
| **REQ-SEC-04** | P0 | Positive capacity value (> 0) | `capacity` column exists (default 40). | No DB check constraint; 0 or negative capacity possible. | Add `CHECK (capacity > 0)`. | PostgreSQL Check | AT-13 |
| **REQ-SEC-05** | P2 | Section stores room number or classroom reference | `room_number` VARCHAR(32) exists. | Unvalidated free-text. | Preserve free-text field with standard length validation (<= 32 chars). | None | AT-10 |
| **REQ-SEC-06** | P1 | Name/code uniqueness within Offering and Stream scope | No unique constraint exists. | Duplicate section names/codes allowed within same class/stream. | Implement NULL-safe unique constraint/indexes for sections. | PostgreSQL Index | AT-12 |
| **REQ-SEC-07** | P1 | Prevent duplicate non-stream sections with NULL stream | Postgres unique ignores NULLs. | Duplicate sections with NULL `stream_id` allowed. | Partial unique index `WHERE stream_id IS NULL`. | PostgreSQL Index | AT-12 |
| **REQ-SEC-08** | P0 | New enrollments cannot exceed capacity | Not enforced in DB or service. | Oversubscription possible through race conditions. | Add transactional capacity verification with `FOR UPDATE` lock. | Enrollment Service | AT-32 |
| **REQ-SEC-09** | P1 | Reducing capacity below enrollment preserves enrollments | Not handled. | Could lead to unintended student drops or validation crashes. | Allow capacity reduction with warning; never drop existing students. | Section Service | EC-14 |
| **REQ-SEC-10** | P0 | Sections with dependencies archived, not deleted | Cascade delete could drop attendance/marks. | Risk of catastrophic historical data deletion. | Prevent hard delete if attendance, timetable, or marks exist; set `status = ARCHIVED`. | Audit Service | AT-16 |
| **REQ-SEC-11** | P0 | Section archival preserves attendance, marks, fees, timetable | Not tested. | Orphaned foreign keys or silent loss. | Foreign keys use `RESTRICT` or `SET NULL` on non-identifying links. | DB Constraints | AT-16, AT-37 |
| **REQ-GS-01** | P2 | Dedicated Grade Scale Management interface | No UI exists. | Admins cannot configure grade scales. | Build `/academics/grade-scales` UI with rules preview. | Next.js UI | AT-18 |
| **REQ-GS-02** | P2 | Grade Scale has name and explicit applicability scope | `grade_scales` table exists (0 rows). | Missing `school_id`, versioning, and applicability definition. | Add `school_id`, `class_type_id`, and metadata to `grade_scales`. | `class_types` | AT-18 |
| **REQ-GS-03** | P2 | Contains one or more Grade Scale Rules | Rules were flat columns in `grade_scales`. | Unversioned, flat, inflexible. | Extract rules to `grade_scale_rules` child entity under `grade_scale_versions`. | Versioning | AT-18 |
| **REQ-GS-04** | P2 | Rule defines mark bounds, grade label, grade point, remark | `mark_from`, `mark_to`, `grade_point`, `remark` exist in legacy table. | Float storage, no versions. | Relocate fields to `grade_scale_rules` with strict validation. | `grade_scale_rules` | AT-18, AT-21 |
| **REQ-GS-05** | P0 | Numeric DB types, not binary float | `double precision` used in existing table. | Floating point rounding errors (e.g. 89.99999999). | Use `NUMERIC(6,2)` for marks and `NUMERIC(5,2)` for grade points. | PostgreSQL Schema | AT-18, AT-19 |
| **REQ-GS-06** | P1 | Lower bound cannot exceed upper bound | Not enforced in DB. | Inverted ranges permitted. | Add `CHECK (mark_from <= mark_to)` and `CHECK (mark_from >= 0 AND mark_to <= 100)`. | PostgreSQL Check | AT-19 |
| **REQ-GS-07** | P0 | Rules within version cannot overlap | Not enforced. | Overlapping rules produce ambiguous grades. | Enforce non-overlapping validation in service + exclusion constraint where feasible. | Service & DB | AT-20, AT-33 |
| **REQ-GS-08** | P1 | Deterministic boundary behavior: `[from, to)` & `[from, to]` | Ambiguous inclusive boundary. | Marks on boundaries match two rules. | Implement half-open interval comparison `mark_from <= mark < mark_to`, top interval inclusive. | Grade Service | AT-21 |
| **REQ-GS-09** | P0 | Changing published/used scale creates new version | Not versioned. | Changing scale alters published historical report cards! | Immutable published versions; modifications create new draft version. | Version Service | AT-23 |
| **REQ-GS-10** | P0 | Historical results retain Grade Scale version | `exams` has no version link. | Historical exam integrity broken on grading policy change. | Exams & exam marks reference `grade_scale_version_id`. | Examination Module | AT-23, AT-39 |
| **REQ-GS-11** | P0 | Used version cannot be edited or deleted | Not guarded. | Deleting version causes foreign key cascade or orphan grades. | Prohibit modifications to published versions with `is_used` status. | Version Service | AT-24 |
| **REQ-GS-12** | P1 | Examination service resolves grade using version | No service exists. | Grading logic scattered or absent. | Implement internal contract `resolve_grade(school_id, version_id, mark)`. | Exam Service | AT-39 |
| **REQ-GS-13** | P0 | Grade Scale cannot cross tenant boundaries | `school_id` missing in legacy table. | Tenant A could use Tenant B's grade scale. | Add `school_id` to `grade_scales` with strict tenant filtering. | Tenancy Check | AT-29 |
| **REQ-GS-14** | P2 | Draft, active, retired version states | Not modeled. | No version lifecycle. | Add `version_status_enum` (`DRAFT`, `ACTIVE`, `RETIRED`). | Version Service | AT-22 |
| **REQ-SECURITY-01** | P0 | All module endpoints require authentication | Only partially enforced. | Unauthorized access risk. | All endpoints depend on `get_current_user_id()`. | Auth Middleware | AT-25 |
| **REQ-SECURITY-02** | P0 | Tenant context resolved from identity, not payload | ContextVar in middleware exists. | Request payload could tamper with school ID. | Always enforce `school_id = get_current_school_id()`; ignore body `school_id`. | Tenant Middleware | AT-29 |
| **REQ-SECURITY-03** | P0 | Every read and mutation enforces school ownership | `classes` lacked `school_id`. | Cross-tenant leaks. | Add `school_id` filter to every SQLAlchemy query. | DB Queries | AT-29 |
| **REQ-SECURITY-04** | P0 | Admin cannot access/mutate another school's records | Not guarded on classes/sections. | ID guessing attacks possible. | Concealed 404 / 403 on mismatched `school_id`. | Service Layer | AT-29 |
| **REQ-SECURITY-05** | P0 | Principal, Teacher, Student, Parent mutations rejected | Not enforced. | Privilege escalation. | Require `user_role == 'admin'` for mutations; 403 otherwise. | RBAC Guard | AT-25 |
| **REQ-SECURITY-06** | P0 | Student access limited to own enrollment | Not enforced. | Student viewing peers' academic structure. | Filter queries by student's active enrollment section. | Scoped Services | AT-27 |
| **REQ-SECURITY-07** | P0 | Parent access limited to linked students | Not enforced. | Parent viewing other children's sections. | Filter queries by `parent_child_links`. | Scoped Services | AT-28 |
| **REQ-SECURITY-08** | P0 | Teacher access limited to assigned classes/sections | Not enforced. | Teacher modifying unassigned classes. | Filter queries by `teacher_assignments`. | Scoped Services | AT-26 |
| **REQ-SECURITY-09** | P0 | Super Admin separated from school Admin | Super Admin was granted global access. | Breach of school tenant isolation. | Require explicit tenant selection/impersonation context for Super Admin. | RBAC Guard | AT-30 |
| **REQ-SECURITY-10** | P0 | Stack traces, SQL, secrets never returned to client | Standard FastAPI error handlers. | Internal exceptions leak stack traces. | Centralized exception handler returning structured error envelope. | Exception Filter | EC-18 |
| **REQ-API-01** | P1 | REST routes and response envelopes | Envelopes exist in academics router. | Inconsistent schemas across new modules. | Standardize Pydantic envelopes (`success`, `data`, `message`, `error`). | Schemas | All APIs |
| **REQ-API-02** | P1 | Resource creation returns 201 Created | Existing APIs used 200/201 mixed. | Semantic HTTP inconsistencies. | Use `status.HTTP_201_CREATED` on all POST creation endpoints. | FastAPI Routes | AT-01, AT-05 |
| **REQ-API-03** | P1 | Validation errors return 422 with field details | FastAPI default returns 422. | Formatting matches standard. | Return field-level `code`, `message`, `details`. | Exception Filter | AT-13 |
| **REQ-API-04** | P0 | Missing resources return 404 without leaking cross-tenant existence | Some queries threw 500 or leaked existence. | Information disclosure across schools. | Tenant-filtered lookup: return 404 if not found in caller's school. | Service Layer | AT-29 |
| **REQ-API-05** | P0 | Unauthorized operations return 403 | Partially enforced. | Ambiguous error codes. | Strict 403 `PERMISSION_DENIED` on forbidden role mutations. | RBAC Guard | AT-25 |
| **REQ-API-06** | P2 | List endpoints support pagination and stable ordering | No pagination on classes. | Risk of high memory consumption on large schools. | Support `page` (default 1) and `page_size` (default 20, max 100), ordered by ID/index. | Repositories | AT-35 |
| **REQ-UX-01** | P3 | UI handles loading, empty, error, permission states | Only basic loading in existing UI. | Incomplete UI error handling. | Implement all 6 states in React components. | Next.js Components | UI Tests |
| **REQ-UX-02** | P3 | Archival and publication require confirmation dialogs | Basic browser confirmation. | Accidental archival or unversioned changes. | Modal dialog with impact explanation before destructive action. | UI Modals | UI Tests |
| **REQ-UX-03** | P3 | Client validation aids UX; server is authoritative | Client forms lacked validation. | Unnecessary round-trips for basic errors. | Synchronous zod/HTML5 validation matching backend rules. | UI Forms | UI Tests |
| **REQ-PERF-01** | P1 | Avoid N+1 query patterns | Relationships lazy-loaded by default. | Slow page loads and `MissingGreenlet` async errors. | Use `selectinload` or joined queries for offerings, sections, streams. | SQLAlchemy | AT-35 |
| **REQ-PERF-02** | P1 | Frequently filtered columns have indexes | Missing indexes on `school_id`, `class_type_id`. | Full table scans on multi-tenant queries. | Add composite indexes: `(school_id, status)`, `(school_id, class_type_id)`. | PostgreSQL Index | AT-35 |
| **REQ-PERF-03** | P2 | Cached data is tenant-scoped and invalidated | In-memory cache not tenant-scoped. | Cache pollution across schools. | Tenant-scoped keys: `academics:{school_id}:structure:{version}`. | Cache Service | AT-34 |
| **REQ-AUDIT-01** | P1 | Create, update, archive, publish operations auditable | Audit table exists (910 rows). | Classes and Grade Scales not emitting audit events. | Integrate `AuditService.log_event()` for all mutations. | Audit Service | Audit Tests |
| **REQ-AUDIT-02** | P1 | Audit events identify actor, tenant, action, before/after | Audit service records metadata. | Partial payload logging. | Record detailed before/after diffs in JSON audit payload. | Audit Service | Audit Tests |

---

## 3. Backlog Prioritization & Implementation Sequence

### Phase 3 & 4 (Architecture Validation & Database Migration) - Priority P0
1. Validate database ER models for `class_types`, `classes`, `academic_class_offerings`, `streams`, `sections`, `grade_scales`, `grade_scale_versions`, `grade_scale_rules`.
2. Formulate reversible migration script (`002_upgrade_classes_and_grades.py`):
   - Add `school_id` to `classes`, `sections`, `streams`, `grade_scales`.
   - Create `academic_class_offerings` table.
   - Backfill offerings for all existing `(class_id, academic_year_id)` pairs.
   - Add `class_offering_id` to `sections` and backfill.
   - Create `grade_scale_versions` and `grade_scale_rules` tables with `NUMERIC(6,2)` precision.
   - Add safe constraints and indexes.
   - Run verification script to guarantee 0 lost attendance, enrollment, or assignment records.

### Phase 5 (Backend Implementation) - Priority P0 & P1
1. **Pydantic Schemas:** Complete request/response schemas with field validation and Swagger docs.
2. **Domain Services:**
   - `ClassTypeService`
   - `ClassService` (with name normalization, ordering, stream requirement validation)
   - `ClassOfferingService` (with duplicate prevention, cross-tenant year prevention)
   - `StreamService` (with school-scoped codes and deletion safeguards)
   - `SectionService` (with NULL-safe uniqueness, capacity validation, stream compatibility)
   - `GradeScaleService` (with draft creation, rule range overlap checks, deterministic intervals, publication, immutability)
3. **API Controllers:** Mount `/api/v1/academic-structure/*` routes with strict tenant isolation and RBAC.

### Phase 6 (Frontend Implementation) - Priority P2 & P3
1. **Next.js Routing & Rewrites:** Configure API proxy routes in `next.config.mjs`.
2. **Classes & Offerings View:** Dedicated management interface with Class drill-down, Offering configuration, and Section lists.
3. **Streams Management Tab:** Stream creation, assignment, and usage metrics.
4. **Grade Scales & Versioning View:** Dedicated grading rule editor with real-time interval gap/overlap visualizer and publication workflow.

### Phase 7 & 8 (Integration & Verification) - Priority P0 & P1
1. Verify cross-panel read/write authorization for Admin, Principal, Teacher, Student, Parent.
2. Execute all 40 Acceptance Tests against PostgreSQL `sms_db`.
