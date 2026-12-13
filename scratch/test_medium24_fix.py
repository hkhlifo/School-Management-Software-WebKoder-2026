import asyncio
import os
import sys
import time
from unittest.mock import patch

# Add backend directory to sys.path
backend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
if backend_path not in sys.path:
    sys.path.insert(0, backend_path)

from fastapi import HTTPException
from app.api.v1.storage import (
    get_presigned_download_url,
    download_tenant_file,
    _extract_category,
    _enforce_category_rbac,
)
from app.core.storage import _sign_payload

async def run_tests():
    print("Testing Medium Issue 24: storage/presigned-signature-bypass-and-tenant-wide-read...")

    # Helper check: _extract_category
    cat = _extract_category("tenants/sch-alpha/ay-2026/csv_imports/users.csv")
    assert cat == "csv_imports", f"Expected csv_imports, got {cat}"

    cat_att = _extract_category("tenants/sch-alpha/ay-2026/attachments/hw.pdf")
    assert cat_att == "attachments", f"Expected attachments, got {cat_att}"
    print("Helper Test Passed: Category extracted correctly.")

    student_ctx = {"role": "student", "tenant_id": "sch-alpha", "school_id": "sch-alpha"}
    admin_ctx = {"role": "admin", "tenant_id": "sch-alpha", "school_id": "sch-alpha"}

    csv_key = "tenants/sch-alpha/ay-2026/csv_imports/passwords_and_pii.csv"
    att_key = "tenants/sch-alpha/ay-2026/attachments/homework_sol.pdf"

    # Test 1: Student attempting to presign csv_imports is rejected with 403
    try:
        await get_presigned_download_url(key=csv_key, ctx=student_ctx)
        assert False, "Should have rejected student presign on csv_imports"
    except HTTPException as e:
        assert e.status_code == 403
        assert "restricted to administrators" in e.detail
        print("Test 1 Passed: Student blocked from presigning csv_imports with 403.")

    # Test 2: Student attempting to download without sig & exp is rejected with 403
    try:
        await download_tenant_file(key=att_key, exp=None, sig=None, ctx=student_ctx)
        assert False, "Should have rejected unsigned download for student"
    except HTTPException as e:
        assert e.status_code == 403
        assert "presigned signature" in e.detail.lower()
        print("Test 2 Passed: Student blocked from unsigned download with 403.")

    # Test 3: Student downloading with valid sig & exp succeeds
    exp_ts = int(time.time()) + 300
    valid_sig = _sign_payload(att_key, "sch-alpha", exp_ts)

    with patch("app.api.v1.storage.get_object_bytes", return_value=b"PDF content"):
        res = await download_tenant_file(key=att_key, exp=exp_ts, sig=valid_sig, ctx=student_ctx)
        assert res.body == b"PDF content"
        print("Test 3 Passed: Student download with valid presigned signature succeeds.")

    # Test 4: Admin can presign and download directly (with or without sig)
    with patch("app.api.v1.storage.get_object_bytes", return_value=b"Admin CSV content"):
        res = await download_tenant_file(key=csv_key, exp=None, sig=None, ctx=admin_ctx)
        assert res.body == b"Admin CSV content"
        print("Test 4 Passed: Admin direct authorized download succeeds.")

    print("\nALL Medium 24 tests passed successfully!")

if __name__ == "__main__":
    asyncio.run(run_tests())
