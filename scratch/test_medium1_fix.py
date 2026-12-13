import os
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException

# Add backend directory to sys.path
backend_dir = r"d:\school_managemtn_antigravity\backend"
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.services.academic_year import AcademicYearService
from app.models.academic import AcademicYear, AcademicLifecycleStatus

class TestMedium1Fix(unittest.IsolatedAsyncioTestCase):

    async def test_activate_year_rejects_closed_status(self):
        session = AsyncMock()
        closed_year = MagicMock(spec=AcademicYear)
        closed_year.id = "yr-closed"
        closed_year.status = AcademicLifecycleStatus.CLOSED
        closed_year.name = "2024-2025"

        with patch("app.services.academic_year.AcademicYearService.get_year_or_404", return_value=closed_year):
            with self.assertRaises(HTTPException) as cm:
                await AcademicYearService.activate_year(
                    session=session,
                    school_id="sch-1",
                    year_id="yr-closed",
                )
            self.assertEqual(cm.exception.status_code, 409)
            self.assertIn("Closed academic years cannot be activated directly", cm.exception.detail)

    async def test_delete_year_blocked_by_active_operational_records(self):
        session = AsyncMock()
        planned_year = MagicMock(spec=AcademicYear)
        planned_year.id = "yr-planned"
        planned_year.status = AcademicLifecycleStatus.PLANNED
        planned_year.name = "2025-2026"

        preview_data = {
            "year_id": "yr-planned",
            "name": "2025-2026",
            "status": AcademicLifecycleStatus.PLANNED,
            "dependencies": {
                "terms": 1,
                "enrollments": 0,
                "attendance_records": 5, # 5 attendance records exist!
                "assessment_marks": 0,
                "timetables": 0,
                "class_teacher_assignments": 0,
                "subject_teacher_assignments": 0,
                "fee_structures": 0,
            }
        }

        with patch("app.services.academic_year.AcademicYearService.get_year_or_404", return_value=planned_year):
            with patch("app.services.academic_year.AcademicYearService.get_impact_preview", return_value=preview_data):
                with self.assertRaises(HTTPException) as cm:
                    await AcademicYearService.delete_year(
                        session=session,
                        school_id="sch-1",
                        year_id="yr-planned",
                    )
                self.assertEqual(cm.exception.status_code, 409)
                self.assertIn("Cannot delete academic year: 5 operational record(s) exist", cm.exception.detail)

if __name__ == "__main__":
    unittest.main()
