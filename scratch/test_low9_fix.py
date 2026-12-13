import asyncio
import sys
import os
sys.path.insert(0, os.path.abspath("backend"))

from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException, UploadFile
from app.core.storage import validate_uploaded_file_extension, ALLOWED_UPLOAD_EXTENSIONS

def test_file_type_whitelisting():
    # 1. Allowed extensions
    allowed_samples = [
        "document.pdf",
        "photo.PNG",
        "image.jpg",
        "scan.jpeg",
        "report.docx",
        "grades.xlsx",
        "presentation.pptx",
        "notes.txt",
        "data.csv",
    ]
    for fn in allowed_samples:
        ext = validate_uploaded_file_extension(fn)
        assert ext == os.path.splitext(fn)[1].lower()
    print(f"[PASS] Test 1: All {len(allowed_samples)} allowed file extensions passed")

    # 2. Block dangerous extensions
    disallowed_samples = [
        "malware.exe",
        "exploit.sh",
        "xss.html",
        "xss.svg",
        "script.js",
        "shell.php",
        "payload.bat",
        "trojan.py",
    ]
    for fn in disallowed_samples:
        try:
            validate_uploaded_file_extension(fn)
            assert False, f"Expected 415 for {fn}"
        except HTTPException as e:
            assert e.status_code == 415
            assert "not permitted" in e.detail
    print(f"[PASS] Test 2: All {len(disallowed_samples)} dangerous file extensions blocked with 415")

    # 3. Missing extension
    no_ext_samples = ["noextension", "", None]
    for fn in no_ext_samples:
        try:
            validate_uploaded_file_extension(fn)
            assert False, f"Expected 400 for {fn}"
        except HTTPException as e:
            assert e.status_code == 400
    print("[PASS] Test 3: Filenames missing extension blocked with 400")

    # 4. Storage router integration test
    from app.api.v1.storage import upload_tenant_file
    mock_file = MagicMock(spec=UploadFile)
    mock_file.filename = "bad_payload.exe"
    mock_file.read = AsyncMock(return_value=b"binary")

    ctx = {"tenant_id": "school_123", "role": "admin"}
    try:
        asyncio.run(upload_tenant_file(file=mock_file, category="attachments", ctx=ctx))
        assert False, "Should have rejected bad_payload.exe"
    except HTTPException as e:
        assert e.status_code == 415
        print("[PASS] Test 4: upload_tenant_file endpoint rejected malicious file with 415")

if __name__ == "__main__":
    test_file_type_whitelisting()
