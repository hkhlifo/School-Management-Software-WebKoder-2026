from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple
from fastapi import HTTPException, status
from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.student_lifecycle import StudentEnrollment

from app.models.academic import (
    AcademicClassOffering,
    AcademicLifecycleStatus,
    AcademicYear,
    Class,
    ClassType,
    GradeScale,
    GradeScaleRule,
    GradeScaleVersion,
    GradeScaleVersionStatus,
    Section,
    Stream,
)
from app.schemas.academic_structure import (
    ClassCreate,
    ClassTypeCreate,
    ClassTypeUpdate,
    ClassUpdate,
    GradeScaleCreate,
    GradeScaleRuleCreate,
    GradeScaleUpdate,
    GradeScaleVersionCreate,
    GradeScaleVersionUpdate,
    SectionCreate,
    SectionUpdate,
    StreamCreate,
    StreamUpdate,
)
from app.services.audit import AuditService


class ClassTypeService:
    @staticmethod
    async def list_types(session: AsyncSession) -> List[ClassType]:
        stmt = select(ClassType).order_by(ClassType.created_at.asc())
        result = await session.execute(stmt)
        return list(result.scalars().all())

    @staticmethod
    async def get_type(session: AsyncSession, type_id: str) -> ClassType:
        stmt = select(ClassType).where(ClassType.id == type_id)
        result = await session.execute(stmt)
        item = result.scalar_one_or_none()
        if not item:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class Type not found.")
        return item

    @staticmethod
    async def create_type(session: AsyncSession, data: ClassTypeCreate) -> ClassType:
        # Check duplicate code
        stmt = select(ClassType).where(func.lower(ClassType.code) == data.code.strip().lower())
        existing = (await session.execute(stmt)).scalar_one_or_none()
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Class Type with code '{data.code}' already exists.",
            )

        new_type = ClassType(
            name=data.name.strip(),
            code=data.code.strip().upper(),
            category=data.category.strip().upper(),
        )
        session.add(new_type)
        await session.flush()
        return new_type


class ClassService:
    @staticmethod
    async def list_classes(
        session: AsyncSession,
        school_id: str,
        class_type_id: Optional[str] = None,
        status_filter: Optional[str] = None,
        search: Optional[str] = None,
    ) -> List[Class]:
        stmt = (
            select(Class)
            .options(selectinload(Class.class_type))
            .where(Class.school_id == school_id)
        )
        if class_type_id:
            stmt = stmt.where(Class.class_type_id == class_type_id)
        if status_filter:
            stmt = stmt.where(Class.status == status_filter)
        if search:
            stmt = stmt.where(Class.name.ilike(f"%{search.strip()}%"))

        stmt = stmt.order_by(Class.order_index.asc(), Class.name.asc())
        result = await session.execute(stmt)
        return list(result.scalars().all())

    @staticmethod
    async def get_class(session: AsyncSession, class_id: str, school_id: str) -> Class:
        stmt = (
            select(Class)
            .options(selectinload(Class.class_type))
            .where(Class.id == class_id, Class.school_id == school_id)
        )
        result = await session.execute(stmt)
        cls = result.scalar_one_or_none()
        if not cls:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class not found.")
        return cls

    @staticmethod
    async def create_class(
        session: AsyncSession,
        school_id: str,
        data: ClassCreate,
        actor_id: Optional[str] = None,
    ) -> Class:
        norm_name = data.name.strip()
        # 1. Verify Class Type exists
        type_stmt = select(ClassType).where(ClassType.id == data.class_type_id)
        ctype = (await session.execute(type_stmt)).scalar_one_or_none()
        if not ctype:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid Class Type ID: '{data.class_type_id}'.",
            )

        # 2. Check normalized name uniqueness in school
        dup_stmt = select(Class).where(
            Class.school_id == school_id,
            func.lower(func.trim(Class.name)) == norm_name.lower(),
        )
        if (await session.execute(dup_stmt)).scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Class with name '{norm_name}' already exists in this school.",
            )

        new_class = Class(
            school_id=school_id,
            class_type_id=data.class_type_id,
            name=norm_name,
            order_index=data.order_index,
            has_streams=data.has_streams,
            status="ACTIVE",
            is_active=True,
            version=1,
        )
        session.add(new_class)
        await session.flush()

        # Auto-provision offering for current active academic year if exists
        active_year = (await session.execute(
            select(AcademicYear).where(AcademicYear.school_id == school_id, AcademicYear.is_active == True)
        )).scalar_one_or_none()
        if active_year:
            offering_id = f"off-{new_class.id}-{active_year.id}"
            offering = AcademicClassOffering(
                id=offering_id,
                school_id=school_id,
                class_id=new_class.id,
                academic_year_id=active_year.id,
                status="ACTIVE",
            )
            session.add(offering)

        await AuditService.log_event(
            session=session,
            school_id=school_id,
            actor_id=actor_id,
            action="class.created",
            target_entity="classes",
            target_id=new_class.id,
            after_state={"name": norm_name, "class_type_id": data.class_type_id, "has_streams": data.has_streams},
        )
        return new_class

    @staticmethod
    async def update_class(
        session: AsyncSession,
        class_id: str,
        school_id: str,
        data: ClassUpdate,
        actor_id: Optional[str] = None,
    ) -> Class:
        cls = await ClassService.get_class(session, class_id, school_id)

        if data.expected_version is not None and cls.version != data.expected_version:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Class was modified by another operation. Please refresh.",
            )

        if data.name is not None:
            norm_name = data.name.strip()
            dup_stmt = select(Class).where(
                Class.school_id == school_id,
                Class.id != class_id,
                func.lower(func.trim(Class.name)) == norm_name.lower(),
            )
            if (await session.execute(dup_stmt)).scalar_one_or_none():
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Class with name '{norm_name}' already exists.",
                )
            cls.name = norm_name

        if data.class_type_id is not None:
            type_stmt = select(ClassType).where(ClassType.id == data.class_type_id)
            if not (await session.execute(type_stmt)).scalar_one_or_none():
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid Class Type.")
            cls.class_type_id = data.class_type_id

        if data.order_index is not None:
            cls.order_index = data.order_index

        if data.has_streams is not None and data.has_streams != cls.has_streams:
            # If turning OFF streams, check if any section has stream_id set
            if not data.has_streams:
                sec_stmt = select(func.count(Section.id)).where(
                    Section.class_id == class_id,
                    Section.stream_id.isnot(None),
                    Section.status == "ACTIVE",
                )
                streamed_count = (await session.execute(sec_stmt)).scalar() or 0
                if streamed_count > 0:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"Cannot disable streams: {streamed_count} active section(s) under this class currently use streams.",
                    )
            cls.has_streams = data.has_streams

        if data.status is not None:
            cls.status = data.status
            cls.is_active = data.status == "ACTIVE"

        cls.version += 1
        await session.flush()
        return cls

    @staticmethod
    async def archive_or_delete_class(
        session: AsyncSession,
        class_id: str,
        school_id: str,
        actor_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        cls = await ClassService.get_class(session, class_id, school_id)

        # Check dependent records (verify table exists and use each table's actual tenant column)
        existing_tables = set(
            (
                await session.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
                )
            ).scalars().all()
        )
        deps = {}
        for tbl, col, tenant_col in [
            ("student_attendance_records", "class_id", "school_id"),
            ("attendance_sessions", "class_id", "school_id"),
            ("student_enrollments", "class_id", "school_id"),
            ("student_placement_history", "class_id", "school_id"),
            ("fee_structures", "class_id", "tenant_id"),
            ("subjects", "class_id", "school_id"),
        ]:
            if tbl not in existing_tables:
                continue
            cnt = (
                await session.execute(
                    text(f"SELECT COUNT(*) FROM {tbl} WHERE {col} = :cid AND {tenant_col} = :school_id"),
                    {"cid": class_id, "school_id": school_id},
                )
            ).scalar() or 0
            deps[tbl] = cnt

        total_deps = sum(deps.values())
        if total_deps > 0:
            # Archive instead of hard delete
            cls.status = "ARCHIVED"
            cls.is_active = False
            cls.version += 1
            await session.flush()
            await AuditService.log_event(
                session=session,
                school_id=school_id,
                actor_id=actor_id,
                action="class.archived",
                target_entity="classes",
                target_id=class_id,
                reason="Dependencies exist; archived to preserve historical records.",
            )
            return {"action": "archived", "class_id": class_id, "dependencies": deps}

        # Safe hard delete if zero dependencies
        for cleanup_tbl in (
            "class_subjects",
            "class_bell_schedules",
            "age_override_requests",
            "age_eligibility_rules",
            "sections",
            "academic_class_offerings",
        ):
            if cleanup_tbl in existing_tables:
                await session.execute(
                    text(f"DELETE FROM {cleanup_tbl} WHERE class_id = :cid AND school_id = :school_id"),
                    {"cid": class_id, "school_id": school_id},
                )
        await session.delete(cls)
        await session.flush()
        return {"action": "deleted", "class_id": class_id}


class AcademicClassOfferingService:
    @staticmethod
    async def list_offerings(
        session: AsyncSession,
        school_id: str,
        academic_year_id: Optional[str] = None,
        class_id: Optional[str] = None,
        status_filter: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        stmt = (
            select(
                AcademicClassOffering,
                Class.name.label("class_name"),
                AcademicYear.name.label("academic_year_name"),
                func.count(Section.id).label("sections_count"),
            )
            .join(Class, AcademicClassOffering.class_id == Class.id)
            .join(AcademicYear, AcademicClassOffering.academic_year_id == AcademicYear.id)
            .outerjoin(Section, AcademicClassOffering.id == Section.class_offering_id)
            .where(AcademicClassOffering.school_id == school_id)
            .group_by(AcademicClassOffering.id, Class.name, Class.order_index, AcademicYear.name)
            .order_by(Class.order_index.asc(), AcademicClassOffering.created_at.asc())
        )
        if academic_year_id:
            stmt = stmt.where(AcademicClassOffering.academic_year_id == academic_year_id)
        if class_id:
            stmt = stmt.where(AcademicClassOffering.class_id == class_id)
        if status_filter:
            stmt = stmt.where(AcademicClassOffering.status == status_filter)

        res = await session.execute(stmt)
        offerings = []
        for row in res.all():
            offering, class_name, year_name, sec_count = row
            offerings.append({
                "id": offering.id,
                "school_id": offering.school_id,
                "class_id": offering.class_id,
                "academic_year_id": offering.academic_year_id,
                "status": offering.status,
                "version": offering.version,
                "created_at": offering.created_at,
                "updated_at": offering.updated_at,
                "class_name": class_name,
                "academic_year_name": year_name,
                "sections_count": sec_count,
            })
        return offerings

    @staticmethod
    async def create_offering(
        session: AsyncSession,
        school_id: str,
        class_id: str,
        academic_year_id: str,
        actor_id: Optional[str] = None,
    ) -> AcademicClassOffering:
        # 1. Validate class belongs to school and is active
        cls_stmt = select(Class).where(Class.id == class_id, Class.school_id == school_id)
        cls = (await session.execute(cls_stmt)).scalar_one_or_none()
        if not cls:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class not found.")
        if cls.status == "ARCHIVED":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot create offering for an archived Class.")

        # 2. Validate academic year belongs to school
        ay_stmt = select(AcademicYear).where(AcademicYear.id == academic_year_id, AcademicYear.school_id == school_id)
        ay = (await session.execute(ay_stmt)).scalar_one_or_none()
        if not ay:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Academic Year not found.")
        if ay.status == AcademicLifecycleStatus.ARCHIVED:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot create offering in an archived Academic Year.")

        # 3. Prevent duplicate offering
        dup_stmt = select(AcademicClassOffering).where(
            AcademicClassOffering.school_id == school_id,
            AcademicClassOffering.class_id == class_id,
            AcademicClassOffering.academic_year_id == academic_year_id,
        )
        if (await session.execute(dup_stmt)).scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Offering already exists for Class '{cls.name}' in Academic Year '{ay.name}'.",
            )

        offering = AcademicClassOffering(
            school_id=school_id,
            class_id=class_id,
            academic_year_id=academic_year_id,
            status="ACTIVE",
            version=1,
        )
        session.add(offering)
        await session.flush()

        await AuditService.log_event(
            session=session,
            school_id=school_id,
            actor_id=actor_id,
            action="offering.created",
            target_entity="academic_class_offerings",
            target_id=offering.id,
            after_state={"class_id": class_id, "academic_year_id": academic_year_id},
        )
        return offering

    @staticmethod
    async def archive_offering(
        session: AsyncSession,
        offering_id: str,
        school_id: str,
        actor_id: Optional[str] = None,
    ) -> AcademicClassOffering:
        stmt = select(AcademicClassOffering).where(
            AcademicClassOffering.id == offering_id,
            AcademicClassOffering.school_id == school_id,
        )
        offering = (await session.execute(stmt)).scalar_one_or_none()
        if not offering:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Offering not found.")

        offering.status = "ARCHIVED"
        offering.version += 1
        await session.flush()

        await AuditService.log_event(
            session=session,
            school_id=school_id,
            actor_id=actor_id,
            action="offering.archived",
            target_entity="academic_class_offerings",
            target_id=offering_id,
        )
        return offering


class StreamService:
    @staticmethod
    async def list_streams(session: AsyncSession, school_id: str) -> List[Stream]:
        stmt = select(Stream).where(Stream.school_id == school_id).order_by(Stream.name.asc())
        return list((await session.execute(stmt)).scalars().all())

    @staticmethod
    async def create_stream(session: AsyncSession, school_id: str, data: StreamCreate) -> Stream:
        code_norm = data.code.strip().upper()
        # Check duplicate code within school
        dup = select(Stream).where(Stream.school_id == school_id, func.upper(Stream.code) == code_norm)
        if (await session.execute(dup)).scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Stream with code '{code_norm}' already exists.",
            )

        stream = Stream(
            school_id=school_id,
            name=data.name.strip(),
            code=code_norm,
            description=data.description.strip() if data.description else None,
            status="ACTIVE",
            is_active=True,
        )
        session.add(stream)
        await session.flush()
        return stream

    @staticmethod
    async def delete_or_archive_stream(session: AsyncSession, stream_id: str, school_id: str) -> Dict[str, Any]:
        stmt = select(Stream).where(Stream.id == stream_id, Stream.school_id == school_id)
        stream = (await session.execute(stmt)).scalar_one_or_none()
        if not stream:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stream not found.")

        # Check references in sections or student_enrollments
        sec_cnt = (await session.execute(text("SELECT COUNT(*) FROM sections WHERE stream_id = :sid"), {"sid": stream_id})).scalar() or 0
        enr_cnt = (await session.execute(text("SELECT COUNT(*) FROM student_enrollments WHERE stream_id = :sid"), {"sid": stream_id})).scalar() or 0

        if sec_cnt > 0 or enr_cnt > 0:
            stream.status = "ARCHIVED"
            stream.is_active = False
            await session.flush()
            return {"action": "archived", "stream_id": stream_id, "sections": sec_cnt, "enrollments": enr_cnt}

        await session.delete(stream)
        await session.flush()
        return {"action": "deleted", "stream_id": stream_id}


class SectionService:
    @staticmethod
    async def list_sections(
        session: AsyncSession,
        school_id: str,
        offering_id: Optional[str] = None,
        class_id: Optional[str] = None,
        academic_year_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        stmt = (
            select(
                Section,
                func.count(StudentEnrollment.id).label("current_enrollment"),
            )
            .options(selectinload(Section.stream))
            .outerjoin(
                StudentEnrollment,
                and_(
                    StudentEnrollment.section_id == Section.id,
                    StudentEnrollment.status == "ACTIVE",
                ),
            )
            .where(Section.school_id == school_id)
            .group_by(Section.id)
            .order_by(Section.name.asc())
        )
        if offering_id:
            stmt = stmt.where(Section.class_offering_id == offering_id)
        if class_id:
            stmt = stmt.where(Section.class_id == class_id)
        if academic_year_id:
            stmt = stmt.where(Section.academic_year_id == academic_year_id)

        res = await session.execute(stmt)
        sections = []
        for sec, enr_count in res.all():
            sections.append({
                "id": sec.id,
                "school_id": sec.school_id,
                "class_id": sec.class_id,
                "class_offering_id": sec.class_offering_id,
                "stream_id": sec.stream_id,
                "name": sec.name,
                "code": sec.code,
                "capacity": sec.capacity,
                "current_enrollment": enr_count,
                "room_number": sec.room_number,
                "status": sec.status,
                "is_active": sec.is_active,
                "version": sec.version,
                "created_at": sec.created_at,
                "updated_at": sec.updated_at,
                "stream": sec.stream,
            })
        return sections

    @staticmethod
    async def create_section(
        session: AsyncSession,
        school_id: str,
        data: SectionCreate,
        actor_id: Optional[str] = None,
    ) -> Section:
        # 1. Resolve and validate Offering
        off_stmt = (
            select(AcademicClassOffering)
            .options(selectinload(AcademicClassOffering.class_entity))
            .where(
                AcademicClassOffering.id == data.class_offering_id,
                AcademicClassOffering.school_id == school_id,
            )
        )
        offering = (await session.execute(off_stmt)).scalar_one_or_none()
        if not offering:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Academic Class Offering not found.")

        cls = offering.class_entity
        # 2. Validate Stream requirements
        if cls.has_streams:
            if not data.stream_id:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Class '{cls.name}' requires a Stream. Please select a valid Stream.",
                )
            # Verify stream belongs to same school
            stream_stmt = select(Stream).where(Stream.id == data.stream_id, Stream.school_id == school_id)
            if not (await session.execute(stream_stmt)).scalar_one_or_none():
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Selected Stream not found.")
        else:
            if data.stream_id is not None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Class '{cls.name}' does not permit streams. stream_id must be null.",
                )

        # 3. Check Section name/code uniqueness within offering and stream
        code_norm = data.code.strip()
        dup_stmt = select(Section).where(
            Section.class_offering_id == data.class_offering_id,
            func.lower(func.trim(Section.code)) == code_norm.lower(),
        )
        if data.stream_id:
            dup_stmt = dup_stmt.where(Section.stream_id == data.stream_id)
        else:
            dup_stmt = dup_stmt.where(Section.stream_id.is_(None))

        if (await session.execute(dup_stmt)).scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Section with code '{code_norm}' already exists for this Offering/Stream.",
            )

        new_sec = Section(
            school_id=school_id,
            class_id=cls.id,
            class_offering_id=offering.id,
            stream_id=data.stream_id,
            name=data.name.strip(),
            code=code_norm,
            capacity=data.capacity,
            room_number=data.room_number.strip() if data.room_number else None,
            status="ACTIVE",
            is_active=True,
            academic_year_id=offering.academic_year_id,
            version=1,
        )
        session.add(new_sec)
        await session.flush()

        await AuditService.log_event(
            session=session,
            school_id=school_id,
            actor_id=actor_id,
            action="section.created",
            target_entity="sections",
            target_id=new_sec.id,
            after_state={"name": new_sec.name, "code": new_sec.code, "capacity": new_sec.capacity},
        )
        return new_sec

    @staticmethod
    async def update_section(
        session: AsyncSession,
        section_id: str,
        school_id: str,
        data: SectionUpdate,
        actor_id: Optional[str] = None,
    ) -> Section:
        stmt = select(Section).where(Section.id == section_id, Section.school_id == school_id)
        sec = (await session.execute(stmt)).scalar_one_or_none()
        if not sec:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Section not found.")

        before_state = {
            "name": sec.name,
            "code": sec.code,
            "capacity": sec.capacity,
            "room_number": sec.room_number,
        }

        if data.name is not None and data.name.strip():
            sec.name = data.name.strip()

        if data.code is not None and data.code.strip():
            code_norm = data.code.strip()
            dup_stmt = select(Section).where(
                Section.class_offering_id == sec.class_offering_id,
                func.lower(func.trim(Section.code)) == code_norm.lower(),
                Section.id != sec.id,
            )
            if (await session.execute(dup_stmt)).scalar_one_or_none():
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Section with code '{code_norm}' already exists for this Offering.",
                )
            sec.code = code_norm

        if data.capacity is not None and data.capacity > 0:
            sec.capacity = data.capacity

        if data.room_number is not None:
            sec.room_number = data.room_number.strip() if data.room_number.strip() else None

        sec.version = (sec.version or 1) + 1
        await session.flush()

        await AuditService.log_event(
            session=session,
            school_id=school_id,
            actor_id=actor_id,
            action="section.updated",
            target_entity="sections",
            target_id=sec.id,
            before_state=before_state,
            after_state={"name": sec.name, "code": sec.code, "capacity": sec.capacity, "room_number": sec.room_number},
        )
        return sec

    @staticmethod
    async def archive_or_delete_section(
        session: AsyncSession,
        section_id: str,
        school_id: str,
        actor_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        stmt = select(Section).where(Section.id == section_id, Section.school_id == school_id)
        sec = (await session.execute(stmt)).scalar_one_or_none()
        if not sec:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Section not found.")

        # Check dependencies (verify table exists before querying)
        existing_tables = set(
            (
                await session.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
                )
            ).scalars().all()
        )
        deps = {}
        for tbl in [
            "student_attendance_records",
            "attendance_sessions",
            "student_enrollments",
            "student_placement_history",
            "student_assessment_marks",
            "class_teacher_assignments",
            "subject_teacher_assignments",
            "timetable_slots",
            "homework_assignments",
        ]:
            if tbl not in existing_tables:
                continue
            cnt = (
                await session.execute(
                    text(f"SELECT COUNT(*) FROM {tbl} WHERE section_id = :sid AND school_id = :school_id"),
                    {"sid": section_id, "school_id": school_id},
                )
            ).scalar() or 0
            deps[tbl] = cnt

        total_deps = sum(deps.values())
        if total_deps > 0:
            sec.status = "ARCHIVED"
            sec.is_active = False
            sec.version += 1
            await session.flush()
            await AuditService.log_event(
                session=session,
                school_id=school_id,
                actor_id=actor_id,
                action="section.archived",
                target_entity="sections",
                target_id=section_id,
                reason="Dependencies exist; archived to preserve historical student records.",
            )
            return {"action": "archived", "section_id": section_id, "dependencies": deps}

        await session.delete(sec)
        await session.flush()
        return {"action": "deleted", "section_id": section_id}


class GradeScaleService:
    @staticmethod
    async def list_scales(session: AsyncSession, school_id: str) -> List[GradeScale]:
        stmt = (
            select(GradeScale)
            .options(selectinload(GradeScale.versions).selectinload(GradeScaleVersion.rules))
            .where(GradeScale.school_id == school_id)
            .order_by(GradeScale.name.asc())
        )
        return list((await session.execute(stmt)).scalars().all())

    @staticmethod
    async def get_scale(session: AsyncSession, scale_id: str, school_id: str) -> GradeScale:
        stmt = (
            select(GradeScale)
            .options(selectinload(GradeScale.versions).selectinload(GradeScaleVersion.rules))
            .where(GradeScale.id == scale_id, GradeScale.school_id == school_id)
        )
        scale = (await session.execute(stmt)).scalar_one_or_none()
        if not scale:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grade Scale not found.")
        return scale

    @staticmethod
    async def create_scale(session: AsyncSession, school_id: str, data: GradeScaleCreate) -> GradeScale:
        dup = select(GradeScale).where(
            GradeScale.school_id == school_id,
            func.lower(func.trim(GradeScale.name)) == data.name.strip().lower(),
        )
        if (await session.execute(dup)).scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Grade Scale with name '{data.name}' already exists.",
            )

        scale = GradeScale(
            school_id=school_id,
            name=data.name.strip(),
            class_type_id=data.class_type_id,
            description=data.description.strip() if data.description else None,
            status="ACTIVE",
        )
        session.add(scale)
        await session.flush()
        return scale

    @staticmethod
    def validate_rules_overlap_and_domain(rules: List[GradeScaleRuleCreate]) -> None:
        """Validate rule boundaries, check overlaps, and check bounds."""
        for r in rules:
            if r.mark_from > r.mark_to:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Rule '{r.grade_label}': lower bound ({r.mark_from}) cannot exceed upper bound ({r.mark_to}).",
                )

        # Sort by mark_from
        sorted_rules = sorted(rules, key=lambda x: (x.mark_from, x.mark_to))
        for i in range(len(sorted_rules) - 1):
            curr = sorted_rules[i]
            nxt = sorted_rules[i + 1]
            # [from, to) intervals overlap if curr.mark_to > nxt.mark_from
            if curr.mark_to > nxt.mark_from:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Overlapping grade rules detected between '{curr.grade_label}' ({curr.mark_from}-{curr.mark_to}) and '{nxt.grade_label}' ({nxt.mark_from}-{nxt.mark_to}).",
                )

    @staticmethod
    async def create_draft_version(
        session: AsyncSession,
        scale_id: str,
        school_id: str,
        data: GradeScaleVersionCreate,
        user_id: Optional[str] = None,
    ) -> GradeScaleVersion:
        scale = await GradeScaleService.get_scale(session, scale_id, school_id)

        GradeScaleService.validate_rules_overlap_and_domain(data.rules)

        # Get next version number
        next_ver = len(scale.versions) + 1

        version = GradeScaleVersion(
            grade_scale_id=scale.id,
            version_number=next_ver,
            status=GradeScaleVersionStatus.DRAFT.value,
            effective_from=data.effective_from,
            effective_to=data.effective_to,
            change_reason=data.change_reason,
            created_by=user_id,
        )
        session.add(version)
        await session.flush()

        for idx, r in enumerate(data.rules):
            rule = GradeScaleRule(
                grade_scale_version_id=version.id,
                grade_label=r.grade_label.strip(),
                mark_from=r.mark_from,
                mark_to=r.mark_to,
                grade_point=r.grade_point,
                remark=r.remark.strip() if r.remark else None,
                sort_order=r.sort_order if r.sort_order else idx + 1,
            )
            session.add(rule)

        await session.flush()
        await session.refresh(version, ["rules"])
        return version

    @staticmethod
    async def publish_version(
        session: AsyncSession,
        version_id: str,
        school_id: str,
        user_id: Optional[str] = None,
    ) -> GradeScaleVersion:
        stmt = (
            select(GradeScaleVersion)
            .options(selectinload(GradeScaleVersion.grade_scale), selectinload(GradeScaleVersion.rules))
            .where(GradeScaleVersion.id == version_id)
        )
        version = (await session.execute(stmt)).scalar_one_or_none()
        if not version or version.grade_scale.school_id != school_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grade scale version not found.")

        if version.status != GradeScaleVersionStatus.DRAFT.value:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Only DRAFT versions can be published. Current status: {version.status}")

        if not version.rules:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Cannot publish version without grading rules.")

        # Retire previously ACTIVE version under this scale
        retire_stmt = select(GradeScaleVersion).where(
            GradeScaleVersion.grade_scale_id == version.grade_scale_id,
            GradeScaleVersion.status == GradeScaleVersionStatus.ACTIVE.value,
        )
        active_versions = (await session.execute(retire_stmt)).scalars().all()
        for prev in active_versions:
            prev.status = GradeScaleVersionStatus.RETIRED.value

        version.status = GradeScaleVersionStatus.ACTIVE.value
        version.published_at = datetime.utcnow()
        await session.flush()

        await AuditService.log_event(
            session=session,
            school_id=school_id,
            actor_id=user_id,
            action="grade_scale.version_published",
            target_entity="grade_scale_versions",
            target_id=version_id,
            after_state={"version_number": version.version_number, "rules_count": len(version.rules)},
        )
        return version

    @staticmethod
    async def resolve_grade(
        session: AsyncSession,
        school_id: str,
        grade_scale_version_id: str,
        mark: float,
    ) -> Dict[str, Any]:
        """Deterministic interval evaluation: [from, to) for non-top, [from, 100] for top."""
        stmt = (
            select(GradeScaleVersion)
            .options(selectinload(GradeScaleVersion.grade_scale), selectinload(GradeScaleVersion.rules))
            .where(GradeScaleVersion.id == grade_scale_version_id)
        )
        ver = (await session.execute(stmt)).scalar_one_or_none()
        if not ver or ver.grade_scale.school_id != school_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grade scale version not found.")

        rules = sorted(ver.rules, key=lambda r: (float(r.mark_from), float(r.mark_to)))
        if not rules:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="No rules defined in grade scale version.")

        highest_rule = rules[-1]
        for rule in rules:
            r_from = float(rule.mark_from)
            r_to = float(rule.mark_to)

            if rule.id == highest_rule.id:
                # Top interval is inclusive on both ends: [from, to]
                if r_from <= mark <= r_to:
                    return {
                        "grade_label": rule.grade_label,
                        "grade_point": float(rule.grade_point),
                        "remark": rule.remark,
                        "rule_id": rule.id,
                        "grade_scale_version_id": ver.id,
                    }
            else:
                # Standard half-open interval: [from, to)
                if r_from <= mark < r_to:
                    return {
                        "grade_label": rule.grade_label,
                        "grade_point": float(rule.grade_point),
                        "remark": rule.remark,
                        "rule_id": rule.id,
                        "grade_scale_version_id": ver.id,
                    }

        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Mark '{mark}' does not resolve to any defined rule in this Grade Scale version.",
        )
