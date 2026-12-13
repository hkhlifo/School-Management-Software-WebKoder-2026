from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_authenticated_user
from app.core.cache import get_cached, set_cached
from app.db.session import get_db_session
from app.middleware.tenant import get_current_school_id, get_current_user_id, get_current_user_role
from app.schemas.academic import ApiResponse
from app.schemas.academic_structure import (
    AcademicClassOfferingCreate,
    AcademicClassOfferingResponse,
    ClassCreate,
    ClassResponse,
    ClassTypeCreate,
    ClassTypeResponse,
    ClassUpdate,
    GradeResolutionRequest,
    GradeResolutionResponse,
    GradeScaleCreate,
    GradeScaleResponse,
    GradeScaleVersionCreate,
    GradeScaleVersionResponse,
    SectionCreate,
    SectionResponse,
    SectionUpdate,
    StreamCreate,
    StreamResponse,
)
from app.services.academic_structure import (
    AcademicClassOfferingService,
    ClassService,
    ClassTypeService,
    GradeScaleService,
    SectionService,
    StreamService,
)

router = APIRouter(
    prefix="/academic-structure",
    tags=["Academic Structure"],
    dependencies=[Depends(require_authenticated_user)],
)


def get_school_id_from_context() -> str:
    school_id = get_current_school_id()
    if not school_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="School tenant context could not be resolved.",
        )
    return str(school_id)


def require_admin(request: Request) -> None:
    role = getattr(request.state, "user_role", None) or get_current_user_role()
    if role not in ("admin", "super_admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Admin access required.",
        )


# =============================================================================
# 1. CLASS TYPES
# =============================================================================
@router.get("/class-types", response_model=ApiResponse[List[ClassTypeResponse]])
async def list_class_types(session: AsyncSession = Depends(get_db_session)):
    cache_key = "global:class_types"
    cached = await get_cached(cache_key)
    if cached is not None:
        return ApiResponse(data=cached)
    types = await ClassTypeService.list_types(session)
    data = [ClassTypeResponse.model_validate(t).model_dump(mode="json") for t in types]
    await set_cached(cache_key, data, ttl_seconds=120)
    return ApiResponse(data=data)


@router.post("/class-types", response_model=ApiResponse[ClassTypeResponse], status_code=status.HTTP_201_CREATED)
async def create_class_type(
    payload: ClassTypeCreate,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
):
    require_admin(request)
    new_type = await ClassTypeService.create_type(session, payload)
    return ApiResponse(
        data=ClassTypeResponse.model_validate(new_type),
        message="Class Type created successfully.",
    )


@router.get("/class-types/{type_id}", response_model=ApiResponse[ClassTypeResponse])
async def get_class_type(type_id: str, session: AsyncSession = Depends(get_db_session)):
    t = await ClassTypeService.get_type(session, type_id)
    return ApiResponse(data=ClassTypeResponse.model_validate(t))


# =============================================================================
# 2. PERMANENT CLASSES
# =============================================================================
@router.get("/classes", response_model=ApiResponse[List[ClassResponse]])
async def list_classes(
    class_type_id: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    search: Optional[str] = Query(None),
    session: AsyncSession = Depends(get_db_session),
):
    school_id = get_school_id_from_context()
    cache_key = f"school:{school_id}:academic:classes:{class_type_id or ''}:{status_filter or ''}:{(search or '').strip().lower()}"
    cached = await get_cached(cache_key)
    if cached is not None:
        return ApiResponse(data=cached)
    classes = await ClassService.list_classes(
        session, school_id, class_type_id=class_type_id, status_filter=status_filter, search=search
    )
    data = [ClassResponse.model_validate(c).model_dump(mode="json") for c in classes]
    await set_cached(cache_key, data, ttl_seconds=60)
    return ApiResponse(data=data)


@router.post("/classes", response_model=ApiResponse[ClassResponse], status_code=status.HTTP_201_CREATED)
async def create_class(
    payload: ClassCreate,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
):
    require_admin(request)
    school_id = get_school_id_from_context()
    actor_id = get_current_user_id()
    new_class = await ClassService.create_class(session, school_id, payload, actor_id=actor_id)
    return ApiResponse(
        data=ClassResponse.model_validate(new_class),
        message="Class created successfully.",
    )


@router.get("/classes/{class_id}", response_model=ApiResponse[ClassResponse])
async def get_class(class_id: str, session: AsyncSession = Depends(get_db_session)):
    school_id = get_school_id_from_context()
    cls = await ClassService.get_class(session, class_id, school_id)
    return ApiResponse(data=ClassResponse.model_validate(cls))


@router.patch("/classes/{class_id}", response_model=ApiResponse[ClassResponse])
async def update_class(
    class_id: str,
    payload: ClassUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
):
    require_admin(request)
    school_id = get_school_id_from_context()
    actor_id = get_current_user_id()
    updated = await ClassService.update_class(session, class_id, school_id, payload, actor_id=actor_id)
    return ApiResponse(
        data=ClassResponse.model_validate(updated),
        message="Class updated successfully.",
    )


@router.delete("/classes/{class_id}", response_model=ApiResponse[Dict[str, Any]])
async def delete_or_archive_class(
    class_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
):
    require_admin(request)
    school_id = get_school_id_from_context()
    actor_id = get_current_user_id()
    result = await ClassService.archive_or_delete_class(session, class_id, school_id, actor_id=actor_id)
    return ApiResponse(
        data=result,
        message=f"Class {result['action']} successfully.",
    )


# =============================================================================
# 3. ACADEMIC CLASS OFFERINGS
# =============================================================================
@router.get("/offerings", response_model=ApiResponse[List[AcademicClassOfferingResponse]])
async def list_offerings(
    academic_year_id: Optional[str] = Query(None),
    class_id: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    session: AsyncSession = Depends(get_db_session),
):
    school_id = get_school_id_from_context()
    offerings = await AcademicClassOfferingService.list_offerings(
        session, school_id, academic_year_id=academic_year_id, class_id=class_id, status_filter=status_filter
    )
    return ApiResponse(data=[AcademicClassOfferingResponse.model_validate(o) for o in offerings])


@router.post("/offerings", response_model=ApiResponse[AcademicClassOfferingResponse], status_code=status.HTTP_201_CREATED)
async def create_offering(
    payload: AcademicClassOfferingCreate,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
):
    require_admin(request)
    school_id = get_school_id_from_context()
    actor_id = get_current_user_id()
    offering = await AcademicClassOfferingService.create_offering(
        session, school_id, payload.class_id, payload.academic_year_id, actor_id=actor_id
    )
    return ApiResponse(
        data=AcademicClassOfferingResponse.model_validate(offering),
        message="Academic class offering created successfully.",
    )


@router.post("/offerings/{offering_id}/archive", response_model=ApiResponse[AcademicClassOfferingResponse])
async def archive_offering(
    offering_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
):
    require_admin(request)
    school_id = get_school_id_from_context()
    actor_id = get_current_user_id()
    offering = await AcademicClassOfferingService.archive_offering(session, offering_id, school_id, actor_id=actor_id)
    return ApiResponse(
        data=AcademicClassOfferingResponse.model_validate(offering),
        message="Academic class offering archived successfully.",
    )


# =============================================================================
# 4. STREAMS
# =============================================================================
@router.get("/streams", response_model=ApiResponse[List[StreamResponse]])
async def list_streams(session: AsyncSession = Depends(get_db_session)):
    school_id = get_school_id_from_context()
    streams = await StreamService.list_streams(session, school_id)
    return ApiResponse(data=[StreamResponse.model_validate(s) for s in streams])


@router.post("/streams", response_model=ApiResponse[StreamResponse], status_code=status.HTTP_201_CREATED)
async def create_stream(
    payload: StreamCreate,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
):
    require_admin(request)
    school_id = get_school_id_from_context()
    stream = await StreamService.create_stream(session, school_id, payload)
    return ApiResponse(
        data=StreamResponse.model_validate(stream),
        message="Stream created successfully.",
    )


@router.delete("/streams/{stream_id}", response_model=ApiResponse[Dict[str, Any]])
async def delete_or_archive_stream(
    stream_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
):
    require_admin(request)
    school_id = get_school_id_from_context()
    result = await StreamService.delete_or_archive_stream(session, stream_id, school_id)
    return ApiResponse(
        data=result,
        message=f"Stream {result['action']} successfully.",
    )


# =============================================================================
# 5. SECTIONS
# =============================================================================
@router.get("/sections", response_model=ApiResponse[List[SectionResponse]])
async def list_sections(
    offering_id: Optional[str] = Query(None),
    class_id: Optional[str] = Query(None),
    academic_year_id: Optional[str] = Query(None),
    session: AsyncSession = Depends(get_db_session),
):
    school_id = get_school_id_from_context()
    cache_key = f"school:{school_id}:academic:sections:{offering_id or ''}:{class_id or ''}:{academic_year_id or ''}"
    cached = await get_cached(cache_key)
    if cached is not None:
        return ApiResponse(data=cached)
    sections = await SectionService.list_sections(
        session, school_id, offering_id=offering_id, class_id=class_id, academic_year_id=academic_year_id
    )
    data = [SectionResponse.model_validate(s).model_dump(mode="json") for s in sections]
    await set_cached(cache_key, data, ttl_seconds=60)
    return ApiResponse(data=data)


@router.post("/sections", response_model=ApiResponse[SectionResponse], status_code=status.HTTP_201_CREATED)
async def create_section(
    payload: SectionCreate,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
):
    require_admin(request)
    school_id = get_school_id_from_context()
    actor_id = get_current_user_id()
    new_sec = await SectionService.create_section(session, school_id, payload, actor_id=actor_id)
    return ApiResponse(
        data=SectionResponse.model_validate(new_sec),
        message="Section created successfully.",
    )


@router.put("/sections/{section_id}", response_model=ApiResponse[SectionResponse])
@router.patch("/sections/{section_id}", response_model=ApiResponse[SectionResponse])
async def update_section(
    section_id: str,
    payload: SectionUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
):
    require_admin(request)
    school_id = get_school_id_from_context()
    actor_id = get_current_user_id()
    updated_sec = await SectionService.update_section(session, section_id, school_id, payload, actor_id=actor_id)
    return ApiResponse(
        data=SectionResponse.model_validate(updated_sec),
        message="Section updated successfully.",
    )


@router.delete("/sections/{section_id}", response_model=ApiResponse[Dict[str, Any]])
async def delete_or_archive_section(
    section_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
):
    require_admin(request)
    school_id = get_school_id_from_context()
    actor_id = get_current_user_id()
    result = await SectionService.archive_or_delete_section(session, section_id, school_id, actor_id=actor_id)
    return ApiResponse(
        data=result,
        message=f"Section {result['action']} successfully.",
    )


# =============================================================================
# 6. GRADE SCALES & VERSIONING
# =============================================================================
@router.get("/grade-scales", response_model=ApiResponse[List[GradeScaleResponse]])
async def list_grade_scales(session: AsyncSession = Depends(get_db_session)):
    school_id = get_school_id_from_context()
    scales = await GradeScaleService.list_scales(session, school_id)
    out = []
    for s in scales:
        active_ver = next((v for v in s.versions if v.status == "ACTIVE"), None)
        out.append(GradeScaleResponse(
            id=s.id,
            school_id=s.school_id,
            name=s.name,
            class_type_id=s.class_type_id,
            description=s.description,
            status=s.status,
            created_at=s.created_at,
            updated_at=s.updated_at,
            active_version=GradeScaleVersionResponse.model_validate(active_ver) if active_ver else None,
            versions_count=len(s.versions),
        ))
    return ApiResponse(data=out)


@router.post("/grade-scales", response_model=ApiResponse[GradeScaleResponse], status_code=status.HTTP_201_CREATED)
async def create_grade_scale(
    payload: GradeScaleCreate,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
):
    require_admin(request)
    school_id = get_school_id_from_context()
    scale = await GradeScaleService.create_scale(session, school_id, payload)
    return ApiResponse(
        data=GradeScaleResponse(
            id=scale.id,
            school_id=scale.school_id,
            name=scale.name,
            class_type_id=scale.class_type_id,
            description=scale.description,
            status=scale.status,
            created_at=scale.created_at,
            updated_at=scale.updated_at,
            versions_count=0,
        ),
        message="Grade scale created successfully.",
    )


@router.get("/grade-scales/{scale_id}", response_model=ApiResponse[GradeScaleResponse])
async def get_grade_scale(scale_id: str, session: AsyncSession = Depends(get_db_session)):
    school_id = get_school_id_from_context()
    scale = await GradeScaleService.get_scale(session, scale_id, school_id)
    active_ver = next((v for v in scale.versions if v.status == "ACTIVE"), None)
    return ApiResponse(
        data=GradeScaleResponse(
            id=scale.id,
            school_id=scale.school_id,
            name=scale.name,
            class_type_id=scale.class_type_id,
            description=scale.description,
            status=scale.status,
            created_at=scale.created_at,
            updated_at=scale.updated_at,
            active_version=GradeScaleVersionResponse.model_validate(active_ver) if active_ver else None,
            versions_count=len(scale.versions),
        )
    )


@router.post("/grade-scales/{scale_id}/versions", response_model=ApiResponse[GradeScaleVersionResponse], status_code=status.HTTP_201_CREATED)
async def create_draft_version(
    scale_id: str,
    payload: GradeScaleVersionCreate,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
):
    require_admin(request)
    school_id = get_school_id_from_context()
    user_id = get_current_user_id()
    ver = await GradeScaleService.create_draft_version(session, scale_id, school_id, payload, user_id=user_id)
    return ApiResponse(
        data=GradeScaleVersionResponse.model_validate(ver),
        message=f"Draft version {ver.version_number} created successfully.",
    )


@router.post("/grade-scale-versions/{version_id}/publish", response_model=ApiResponse[GradeScaleVersionResponse])
async def publish_grade_scale_version(
    version_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
):
    require_admin(request)
    school_id = get_school_id_from_context()
    user_id = get_current_user_id()
    ver = await GradeScaleService.publish_version(session, version_id, school_id, user_id=user_id)
    return ApiResponse(
        data=GradeScaleVersionResponse.model_validate(ver),
        message=f"Grade Scale version {ver.version_number} is now PUBLISHED & ACTIVE.",
    )


@router.post("/grade-resolution", response_model=ApiResponse[GradeResolutionResponse])
async def resolve_grade(
    payload: GradeResolutionRequest,
    session: AsyncSession = Depends(get_db_session),
):
    school_id = get_school_id_from_context()
    res = await GradeScaleService.resolve_grade(session, school_id, payload.grade_scale_version_id, payload.mark)
    return ApiResponse(data=GradeResolutionResponse(**res))
