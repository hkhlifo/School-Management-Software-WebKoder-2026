import os
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException

# Add backend directory to sys.path
backend_dir = r"d:\school_managemtn_antigravity\backend"
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.services.credential import CredentialService
from app.services.teacher_import import TeacherImportService, MAX_IMPORT_ROWS

class TestMedium3Fix(unittest.IsolatedAsyncioTestCase):

    async def test_hash_password_async(self):
        pwd = "TestTemporaryPassword123!"
        hashed = await CredentialService.hash_password_async(pwd)
        self.assertTrue(hashed.startswith("$argon2"))
        self.assertTrue(CredentialService.verify_password(hashed, pwd))

    async def test_create_dry_run_job_enforces_row_limit(self):
        session = AsyncMock()
        # Create CSV content with 501 rows (> MAX_IMPORT_ROWS)
        header = "given_name,family_name,email,state_code,district_code,employment_type,joining_date\n"
        rows = "".join(f"Teacher{i},LastName,teacher{i}@school.edu,DL,CENTRAL,PERMANENT,2026-01-01\n" for i in range(501))
        csv_content = header + rows

        with self.assertRaises(HTTPException) as cm:
            await TeacherImportService.create_dry_run_job(
                session=session,
                school_id="sch-test",
                csv_content=csv_content,
                actor_user_id="usr-admin",
            )
        self.assertEqual(cm.exception.status_code, 413)
        self.assertIn(f"exceeds maximum limit of {MAX_IMPORT_ROWS}", cm.exception.detail)

if __name__ == "__main__":
    unittest.main()
