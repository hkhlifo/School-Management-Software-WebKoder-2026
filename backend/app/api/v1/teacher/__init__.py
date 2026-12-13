from fastapi import APIRouter
from app.api.v1.teacher.auth import router as auth_router
from app.api.v1.teacher.context import router as context_router
from app.api.v1.teacher.dashboard import router as dashboard_router
from app.api.v1.teacher.timetable import router as timetable_router
from app.api.v1.teacher.students import router as students_router
from app.api.v1.teacher.attendance import router as attendance_router
from app.api.v1.teacher.marks import router as marks_router
from app.api.v1.teacher.assignments import router as assignments_router
from app.api.v1.teacher.routes import router as operations_router
from app.api.v1.teacher.deps import require_teacher

router = APIRouter(prefix="/teacher", tags=["Teacher Portal API"])
router.include_router(auth_router)
router.include_router(context_router)
router.include_router(dashboard_router)
router.include_router(timetable_router)
router.include_router(students_router)
router.include_router(attendance_router)
router.include_router(marks_router)
router.include_router(assignments_router)
router.include_router(operations_router)

__all__ = ["router", "require_teacher"]
