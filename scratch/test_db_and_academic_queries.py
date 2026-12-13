import os
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

# Ensure backend root is in sys.path
sys.path.insert(0, os.path.abspath("backend"))

from app.services.academic_structure import ClassService, SectionService
from app.models.academic import Class, Section


class TestDbAndAcademicQueries(unittest.IsolatedAsyncioTestCase):

    async def test_academic_class_delete_tenant_scoped(self):
        mock_session = AsyncMock()
        mock_cls = MagicMock(spec=Class)
        mock_cls.id = "cls_1"
        mock_cls.school_id = "school_1"
        mock_cls.status = "ACTIVE"
        mock_cls.is_active = True
        mock_cls.version = 1

        mock_session.execute.return_value.scalar_one_or_none = MagicMock(return_value=mock_cls)
        mock_session.execute.return_value.scalar = MagicMock(return_value=0)

        with patch("app.services.academic_structure.AuditService.log_event", new_callable=AsyncMock):
            res = await ClassService.archive_or_delete_class(
                session=mock_session,
                school_id="school_1",
                class_id="cls_1",
                actor_id="admin_1"
            )
            # Verify text queries passed school_id in params
            calls = mock_session.execute.call_args_list
            for call in calls[1:]:  # skip initial select
                params = call[0][1]
                self.assertIn("school_id", params)
                self.assertEqual(params["school_id"], "school_1")
                self.assertIn("cid", params)
                self.assertEqual(params["cid"], "cls_1")
        print("[PASS] AcademicStructureService.archive_or_delete_class enforces school_id tenant scoping on dependency checks")

    async def test_academic_section_delete_tenant_scoped(self):
        mock_session = AsyncMock()
        mock_sec = MagicMock(spec=Section)
        mock_sec.id = "sec_1"
        mock_sec.school_id = "school_1"
        mock_sec.status = "ACTIVE"
        mock_sec.is_active = True
        mock_sec.version = 1

        mock_session.execute.return_value.scalar_one_or_none = MagicMock(return_value=mock_sec)
        mock_session.execute.return_value.scalar = MagicMock(return_value=0)

        with patch("app.services.academic_structure.AuditService.log_event", new_callable=AsyncMock):
            res = await SectionService.archive_or_delete_section(
                session=mock_session,
                school_id="school_1",
                section_id="sec_1",
                actor_id="admin_1"
            )
            calls = mock_session.execute.call_args_list
            for call in calls[1:]:
                params = call[0][1]
                self.assertIn("school_id", params)
                self.assertEqual(params["school_id"], "school_1")
                self.assertIn("sid", params)
                self.assertEqual(params["sid"], "sec_1")
        print("[PASS] AcademicStructureService.archive_or_delete_section enforces school_id tenant scoping on dependency checks")


if __name__ == "__main__":
    unittest.main()
