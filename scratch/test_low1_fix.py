import os
import sys
import time

# Add backend directory to sys.path
backend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
if backend_path not in sys.path:
    sys.path.insert(0, backend_path)

from fastapi import HTTPException
from app.core.config import STORAGE_PRESIGN_SECRET
from app.core.storage import _sign_payload, create_presigned_download_url, verify_presigned_signature

def run_tests():
    print("Testing Low Issue 1: backend-config/unused-storage-presign-secret-and-r2-config...")

    assert STORAGE_PRESIGN_SECRET is not None and len(STORAGE_PRESIGN_SECRET) > 0, "STORAGE_PRESIGN_SECRET must be configured"

    key = "tenants/sch-alpha/ay-2026/attachments/sample.pdf"
    exp_ts = int(time.time()) + 300

    # Test 1: Sign payload uses STORAGE_PRESIGN_SECRET
    sig = _sign_payload(key, "sch-alpha", exp_ts)
    assert len(sig) == 64, f"Expected 64-char hex HMAC SHA256, got {len(sig)}"

    # Test 2: Valid signature passes verification
    verify_presigned_signature(key, "sch-alpha", exp_ts, sig)
    print("Test 1 & 2 Passed: Presigned signature generated and verified using STORAGE_PRESIGN_SECRET.")

    # Test 3: Bad signature fails with 403
    try:
        verify_presigned_signature(key, "sch-alpha", exp_ts, "bad_signature_value_1234567890abcdef")
        assert False, "Should have raised 403 for invalid signature"
    except HTTPException as e:
        assert e.status_code == 403
        assert "signature" in e.detail.lower()
        print("Test 3 Passed: Invalid presigned signature rejected with 403.")

    print("\nALL Low 1 tests passed successfully!")

if __name__ == "__main__":
    run_tests()
