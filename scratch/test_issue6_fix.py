import os
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException

# Add backend directory to sys.path
backend_dir = r"d:\school_managemtn_antigravity\backend"
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.api.v1.admin.subjects import (
    resolve_school_id,
    get_global_subject,
    update_global_subject,
    delete_global_subject,
    get_class_subjects_mapping,
    SubjectUpdate,
)
from app.models.academic import Subject, Class

class TestIssue6Fix(unittest.IsolatedAsyncioTestCase):

    def test_resolve_school_id_missing_context(self):
        ctx = {"school_id": None}
        with patch("app.api.v1.admin.subjects.get_current_school_id", return_value=None):
            with self.assertRaises(HTTPException) as cm:
                resolve_school_id(ctx)
            self.assertEqual(cm.exception.status_code, 403)
            self.assertIn("Tenant context missing", cm.exception.detail)

    async def test_get_global_subject_cross_tenant_blocked(self):
        request = MagicMock()
        session = AsyncMock()
        # Mock DB returning None because subject belongs to tenant B while caller is tenant A
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        session.execute.return_value = mock_result

        with self.assertRaises(HTTPException) as cm:
            await get_global_subject(
                subject_id="sub-tenantB",
                request=request,
                session=session,
                school_id="sch-tenantA",
            )
        self.assertEqual(cm.exception.status_code, 404)

    async def test_update_global_subject_cross_tenant_and_global_blocked(self):
        request = MagicMock()
        session = AsyncMock()
        
        # 1. Subject belongs to another school
        other_school_sub = MagicMock(spec=Subject)
        other_school_sub.school_id = "sch-other"
        session.get.return_value = other_school_sub

        with self.assertRaises(HTTPException) as cm:
            await update_global_subject(
                subject_id="sub-other",
                payload=SubjectUpdate(name="Hacked"),
                request=request,
                session=session,
                school_id="sch-my-school",
            )
        self.assertEqual(cm.exception.status_code, 404)

        # 2. Subject is a platform global subject (school_id is None)
        global_sub = MagicMock(spec=Subject)
        global_sub.school_id = None
        session.get.return_value = global_sub

        with self.assertRaises(HTTPException) as cm:
            await update_global_subject(
                subject_id="sub-global",
                payload=SubjectUpdate(name="Hacked Global"),
                request=request,
                session=session,
                school_id="sch-my-school",
            )
        self.assertEqual(cm.exception.status_code, 403)
        self.assertIn("Cannot modify platform-wide global subjects", cm.exception.detail)

    async def test_delete_global_subject_cross_tenant_and_global_blocked(self):
        request = MagicMock()
        session = AsyncMock()

        # Subject belongs to another school
        other_school_sub = MagicMock(spec=Subject)
        other_school_sub.school_id = "sch-other"
        session.get.return_value = other_school_sub

        with self.assertRaises(HTTPException) as cm:
            await delete_global_subject(
                subject_id="sub-other",
                request=request,
                session=session,
                school_id="sch-my-school",
            )
        self.assertEqual(cm.exception.status_code, 404)

        # Subject is global
        global_sub = MagicMock(spec=Subject)
        global_sub.school_id = None
        session.get.return_value = global_sub

        with self.assertRaises(HTTPException) as cm:
            await delete_global_subject(
                subject_id="sub-global",
                request=request,
                session=session,
                school_id="sch-my-school",
            )
        self.assertEqual(cm.exception.status_code, 403)
        self.assertIn("Cannot delete platform-wide global subjects", cm.exception.detail)

    async def test_delete_scoped_sql_queries(self):
        request = MagicMock()
        session = AsyncMock()
        my_sub = MagicMock(spec=Subject)
        my_sub.id = "sub-123"
        my_sub.name = "Math"
        my_sub.code = "M101"
        my_sub.school_id = "sch-my-school"
        session.get.return_value = my_sub

        res = await delete_global_subject(
            subject_id="sub-123",
            request=request,
            session=session,
            school_id="sch-my-school",
        )
        self.assertEqual(res["status"], "ok")
        # Verify that session.execute was called with school_id parameter for deletions
        calls = session.execute.call_args_list
        self.assertEqual(len(calls), 3) # class_subjects, timetable_slots, subject_teacher_assignments
        for call in calls:
            sql_text = str(call[0][0])
            params = call[0][1]
            self.assertIn("school_id = :school_id", sql_text)
            self.assertEqual(params["school_id"], "sch-my-school")
            self.assertEqual(params["sid"], "sub-123")

    async def test_get_class_subjects_mapping_cross_tenant_class_blocked(self):
        request = MagicMock()
        session = AsyncMock()
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None # Class not found in this school
        session.execute.return_value = mock_result

        with self.assertRaises(HTTPException) as cm:
            await get_class_subjects_mapping(
                class_id="cls-tenantB",
                request=request,
                session=session,
                school_id="sch-tenantA",
            )
        self.assertEqual(cm.exception.status_code, 404)

if __name__ == "__main__":
    unittest.main()
