from fastapi import APIRouter
from app.api.v1.student.auth import router as auth_router
from app.api.v1.student.context import router as context_router
from app.api.v1.student.dashboard import router as dashboard_router
from app.api.v1.student.timetable import router as timetable_router
from app.api.v1.student.attendance import router as attendance_router
from app.api.v1.student.assignments import router as assignments_router
from app.api.v1.student.syllabus import router as syllabus_router
from app.api.v1.student.results import router as results_router
from app.api.v1.student.fees import router as fees_router
from app.api.v1.student.queries import router as queries_router
from app.api.v1.student.routes import router as operations_router
from app.api.v1.student.deps import require_student

router = APIRouter(prefix="/student", tags=["Student Portal API"])
router.include_router(auth_router)
router.include_router(context_router)
router.include_router(dashboard_router)
router.include_router(timetable_router)
router.include_router(attendance_router)
router.include_router(assignments_router)
router.include_router(syllabus_router)
router.include_router(results_router)
router.include_router(fees_router)
router.include_router(queries_router)
router.include_router(operations_router)

__all__ = ["router", "require_student"]
