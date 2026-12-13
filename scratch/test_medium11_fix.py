import os
import sys
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException

from app.api.v1.principal.bell_schedules import bulk_update_class_schedule_allocations
from app.schemas.bell_schedule import ClassAllocationBulkUpdate, ClassAllocationItem

class TestMedium11Fix(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.mock_session = AsyncMock()
        self.mock_session.add = MagicMock()
        self.mock_request = MagicMock()
        self.mock_request.client.host = "127.0.0.1"

    async def test_bulk_update_rejects_foreign_class_id(self):
        payload = ClassAllocationBulkUpdate(allocations=[
            ClassAllocationItem(class_id="cls-school-b", template_id="bst-1")
        ])
        principal_ctx = {"school_id": "sch-a", "user_id": "usr-principal-a"}

        with patch("app.api.v1.principal.bell_schedules._resolve_active_session_id", new_callable=AsyncMock) as mock_ses:
            mock_ses.return_value = "ay-2025"

            # Mock template query: template bst-1 exists in sch-a
            mock_t_res = MagicMock()
            mock_t_res.scalars.return_value.all.return_value = ["bst-1"]

            # Mock class query: cls-school-b DOES NOT exist in sch-a
            mock_c_res = MagicMock()
            mock_c_res.scalars.return_value.all.return_value = []

            self.mock_session.execute.side_effect = [mock_t_res, mock_c_res]

            with self.assertRaises(HTTPException) as ctx:
                await bulk_update_class_schedule_allocations(
                    payload=payload,
                    request=self.mock_request,
                    session=self.mock_session,
                    principal_ctx=principal_ctx,
                )
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertIn("Invalid Class IDs", ctx.exception.detail)

    async def test_bulk_update_rejects_foreign_template_id(self):
        payload = ClassAllocationBulkUpdate(allocations=[
            ClassAllocationItem(class_id="cls-1", template_id="bst-foreign")
        ])
        principal_ctx = {"school_id": "sch-a", "user_id": "usr-principal-a"}

        with patch("app.api.v1.principal.bell_schedules._resolve_active_session_id", new_callable=AsyncMock) as mock_ses:
            mock_ses.return_value = "ay-2025"

            # Mock template query: template bst-foreign does not exist in sch-a
            mock_t_res = MagicMock()
            mock_t_res.scalars.return_value.all.return_value = []
            self.mock_session.execute.return_value = mock_t_res

            with self.assertRaises(HTTPException) as ctx:
                await bulk_update_class_schedule_allocations(
                    payload=payload,
                    request=self.mock_request,
                    session=self.mock_session,
                    principal_ctx=principal_ctx,
                )
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertIn("Invalid Bell Schedule Template IDs", ctx.exception.detail)

    async def test_bulk_update_success_when_all_belong_to_school(self):
        payload = ClassAllocationBulkUpdate(allocations=[
            ClassAllocationItem(class_id="cls-1", template_id="bst-1")
        ])
        principal_ctx = {"school_id": "sch-a", "user_id": "usr-principal-a"}

        with patch("app.api.v1.principal.bell_schedules._resolve_active_session_id", new_callable=AsyncMock) as mock_ses:
            mock_ses.return_value = "ay-2025"

            # 1. template check
            mock_t_res = MagicMock()
            mock_t_res.scalars.return_value.all.return_value = ["bst-1"]

            # 2. class check
            mock_c_res = MagicMock()
            mock_c_res.scalars.return_value.all.return_value = ["cls-1"]

            # 3. existing mapping check
            mock_map_res = MagicMock()
            mock_map_res.scalar_one_or_none.return_value = None

            self.mock_session.execute.side_effect = [mock_t_res, mock_c_res, mock_map_res]

            result = await bulk_update_class_schedule_allocations(
                payload=payload,
                request=self.mock_request,
                session=self.mock_session,
                principal_ctx=principal_ctx,
            )
            self.assertEqual(result.get("allocated_count"), 1)
            self.assertEqual(result.get("status"), "ok")

if __name__ == "__main__":
    unittest.main()
