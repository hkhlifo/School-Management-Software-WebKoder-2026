import os
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

# Add backend directory to sys.path
backend_dir = r"d:\school_managemtn_antigravity\backend"
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.db.run_migrations import (
    ensure_schema_migrations_table,
    get_applied_migrations,
    record_migration,
    run_all_migrations,
)

class TestIssue7Fix(unittest.IsolatedAsyncioTestCase):

    def test_migration_009_source_code_safety(self):
        mig_path = os.path.join(backend_dir, "app", "db", "migrations", "009_principal_panel_foundation.py")
        with open(mig_path, "r", encoding="utf-8") as f:
            code = f.read()

        self.assertNotIn("DROP TABLE", code)
        self.assertIn("CREATE TABLE IF NOT EXISTS timetable_slots", code)

    async def test_schema_migrations_tracking_flow(self):
        session = AsyncMock()
        
        # Test ensure_schema_migrations_table
        await ensure_schema_migrations_table(session)
        sql_text = str(session.execute.call_args[0][0])
        self.assertIn("CREATE TABLE IF NOT EXISTS schema_migrations", sql_text)

        # Test get_applied_migrations
        mock_result = MagicMock()
        mock_result.fetchall.return_value = [("001_first",), ("002_second",)]
        session.execute.return_value = mock_result
        applied = await get_applied_migrations(session)
        self.assertEqual(applied, {"001_first", "002_second"})

        # Test record_migration
        await record_migration(session, "003_third")
        record_call = session.execute.call_args
        self.assertIn("INSERT INTO schema_migrations", str(record_call[0][0]))
        self.assertEqual(record_call[0][1]["ver"], "003_third")

    async def test_run_all_migrations_skips_applied(self):
        from pathlib import Path
        mig_dir = Path(backend_dir) / "app" / "db" / "migrations"
        all_files = {f.stem for f in mig_dir.glob("[0-9][0-9][0-9]_*.py")}

        with patch("app.db.run_migrations.AsyncSessionLocal") as m_sess:
            mock_s = AsyncMock()
            m_sess.return_value.__aenter__ = AsyncMock(return_value=mock_s)
            m_sess.return_value.__aexit__ = AsyncMock(return_value=None)
            with patch("app.db.run_migrations.get_applied_migrations", new_callable=AsyncMock) as m_get:
                m_get.return_value = all_files
                with patch("app.db.run_migrations.ensure_schema_migrations_table", new_callable=AsyncMock) as m_ens:
                    with patch("importlib.import_module") as m_imp:
                        await run_all_migrations()
                        self.assertEqual(m_imp.call_count, 0)

if __name__ == "__main__":
    unittest.main()
