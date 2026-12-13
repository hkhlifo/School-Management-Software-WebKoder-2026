import os
import sys
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

import shutil
import tempfile
import unittest
from fastapi import HTTPException
from app.core import storage

class TestMedium5Fix(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.orig_storage_root = os.environ.get("STORAGE_ROOT")
        self.orig_quota = os.environ.get("TENANT_STORAGE_QUOTA_BYTES")
        os.environ["STORAGE_ROOT"] = self.test_dir
        # Set a small quota for testing: 100 KB
        os.environ["TENANT_STORAGE_QUOTA_BYTES"] = str(100 * 1024)

    def tearDown(self):
        if self.orig_storage_root is not None:
            os.environ["STORAGE_ROOT"] = self.orig_storage_root
        else:
            os.environ.pop("STORAGE_ROOT", None)

        if self.orig_quota is not None:
            os.environ["TENANT_STORAGE_QUOTA_BYTES"] = self.orig_quota
        else:
            os.environ.pop("TENANT_STORAGE_QUOTA_BYTES", None)

        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_quota_enforcement(self):
        tenant_id = "tenant-test-1"
        key1 = storage.build_tenant_storage_key(tenant_id, "ay-2025", "docs", "file1.bin")
        # 60 KB write - should succeed
        storage.put_object_bytes(key1, b"A" * (60 * 1024))
        usage = storage.get_tenant_storage_usage(tenant_id)
        self.assertEqual(usage, 60 * 1024)

        # 50 KB write - total would be 110 KB > 100 KB limit -> should raise 507
        key2 = storage.build_tenant_storage_key(tenant_id, "ay-2025", "docs", "file2.bin")
        with self.assertRaises(HTTPException) as ctx:
            storage.put_object_bytes(key2, b"B" * (50 * 1024))
        self.assertEqual(ctx.exception.status_code, 507)

    def test_file_deletion_and_cross_tenant_isolation(self):
        tenant_a = "tenant-a"
        tenant_b = "tenant-b"
        key_a = storage.build_tenant_storage_key(tenant_a, "ay-2025", "docs", "docA.bin")
        storage.put_object_bytes(key_a, b"Some secret tenant A data")

        # Tenant B tries to delete Tenant A's file -> HTTP 403
        with self.assertRaises(HTTPException) as ctx:
            storage.delete_object(key_a, actor_tenant_id=tenant_b)
        self.assertEqual(ctx.exception.status_code, 403)

        # Tenant A deletes Tenant A's file -> Success
        success = storage.delete_object(key_a, actor_tenant_id=tenant_a)
        self.assertTrue(success)
        self.assertEqual(storage.get_tenant_storage_usage(tenant_a), 0)

if __name__ == "__main__":
    unittest.main()
