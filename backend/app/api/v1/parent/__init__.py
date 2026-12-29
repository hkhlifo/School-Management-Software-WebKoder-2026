from fastapi import APIRouter
from app.api.v1.parent.auth import router as auth_router
from app.api.v1.parent.context import router as context_router
from app.api.v1.parent.dashboard import router as dashboard_router
from app.api.v1.parent.timetable import router as timetable_router
from app.api.v1.parent.attendance import router as attendance_router
from app.api.v1.parent.assignments import router as assignments_router
from app.api.v1.parent.syllabus import router as syllabus_router
from app.api.v1.parent.remarks import router as remarks_router
from app.api.v1.parent.results import router as results_router
from app.api.v1.parent.communications import router as communications_router
from app.api.v1.parent.fees import router as fees_router
from app.api.v1.parent.profile import router as profile_router
from app.api.v1.parent.push_devices import router as push_devices_router
from app.api.v1.parent.preferences import router as preferences_router
from app.api.v1.parent.legacy import router as legacy_router
from app.api.v1.parent.deps import require_parent, require_parent_of_student

router = APIRouter(prefix="/parent", tags=["Parent Portal API"])
router.include_router(auth_router)
router.include_router(context_router)
router.include_router(dashboard_router)
router.include_router(timetable_router)
router.include_router(attendance_router)
router.include_router(assignments_router)
router.include_router(syllabus_router)
router.include_router(remarks_router)
router.include_router(results_router)
router.include_router(communications_router)
router.include_router(fees_router)
router.include_router(profile_router)
router.include_router(push_devices_router)
router.include_router(preferences_router)
router.include_router(legacy_router)

__all__ = ["router", "require_parent", "require_parent_of_student"]
