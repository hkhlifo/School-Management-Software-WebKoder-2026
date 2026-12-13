from fastapi import APIRouter
from app.api.v1.principal.auth import router as auth_router
from app.api.v1.principal.dashboard import router as dashboard_router
from app.api.v1.principal.directory import router as directory_router
from app.api.v1.principal.allocations import router as allocations_router
from app.api.v1.principal.timetable import router as timetable_router
from app.api.v1.principal.subjects import router as subjects_router
from app.api.v1.principal.analytics import router as analytics_router
from app.api.v1.principal.bell_schedules import router as bell_schedules_router
from app.api.v1.principal.leaves import router as leaves_router

router = APIRouter()
router.include_router(auth_router)
router.include_router(dashboard_router)
router.include_router(directory_router)
router.include_router(allocations_router)
router.include_router(timetable_router)
router.include_router(subjects_router)
router.include_router(analytics_router)
router.include_router(bell_schedules_router)
router.include_router(leaves_router)

__all__ = ["router"]
