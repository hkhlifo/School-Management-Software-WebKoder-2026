import asyncio
import sys
import os
sys.path.insert(0, os.path.abspath("backend"))

from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException
import jwt

async def test_portal_deps_no_bypass():
    # Setup JWT token with user_id="usr-teacher-1"
    secret = "test-secret-key-32-bytes-minimum-length!"
    with patch("app.middleware.tenant.JWT_SECRET_KEY", secret):
        from app.api.v1.teacher.deps import require_teacher
        from app.api.v1.student.deps import require_student
        from app.api.v1.parent.deps import require_parent

        token_payload = {
            "sub": "usr-teacher-1",
            "user_id": "usr-teacher-1",
            "role": "teacher",
            "school_id": "sch_123",
            "tenant_id": "11111111-1111-1111-1111-111111111111",
            "credential_version": 1,
        }
        token = jwt.encode(token_payload, secret, algorithm="HS256")

        request = MagicMock()
        request.headers = {"Authorization": f"Bearer {token}"}
        request.cookies = {}

        session = AsyncMock()
        # When DB lookup is performed for User, return None (user not in DB)
        session.get.return_value = None

        # Test 1: In non-testing environment, require_teacher MUST query DB for usr-teacher-1
        with patch.dict(os.environ, {"TESTING": "0"}, clear=False), \
             patch("sys.modules", {k: v for k, v in sys.modules.items() if "pytest" not in k}), \
             patch("app.api.v1.teacher.deps.verify_tenant_active", AsyncMock(return_value=("11111111-1111-1111-1111-111111111111", "sch_123"))):
            gen = require_teacher(request, session)
            try:
                await anext(gen)
                assert False, "Should have queried DB and raised 403 because user does not exist"
            except HTTPException as e:
                assert e.status_code == 403
                assert "inactive or disabled" in e.detail
                assert session.get.called, "session.get should have been called!"
                print("[PASS] Test 1: require_teacher queries DB and fails closed for usr-teacher-1 outside test mode")

        # Test 2: In non-testing environment, require_student queries DB for usr-student-1
        session.get.reset_mock()
        token_payload_student = {
            "sub": "usr-student-1",
            "user_id": "usr-student-1",
            "role": "student",
            "school_id": "sch_123",
            "tenant_id": "11111111-1111-1111-1111-111111111111",
            "credential_version": 1,
        }
        token_s = jwt.encode(token_payload_student, secret, algorithm="HS256")
        request_s = MagicMock()
        request_s.headers = {"Authorization": f"Bearer {token_s}"}
        request_s.cookies = {}

        with patch.dict(os.environ, {"TESTING": "0"}, clear=False), \
             patch("sys.modules", {k: v for k, v in sys.modules.items() if "pytest" not in k}), \
             patch("app.api.v1.student.deps.verify_tenant_active", AsyncMock(return_value=("11111111-1111-1111-1111-111111111111", "sch_123"))):
            gen_s = require_student(request_s, session)
            try:
                await anext(gen_s)
                assert False, "Should have queried DB and raised 403 because user does not exist"
            except HTTPException as e:
                assert e.status_code == 403
                assert "inactive or disabled" in e.detail
                assert session.get.called
                print("[PASS] Test 2: require_student queries DB and fails closed for usr-student-1 outside test mode")

        # Test 3: In non-testing environment, require_parent queries DB for usr-parent-1
        session.get.reset_mock()
        token_payload_parent = {
            "sub": "usr-parent-1",
            "user_id": "usr-parent-1",
            "role": "parent",
            "school_id": "sch_123",
            "tenant_id": "11111111-1111-1111-1111-111111111111",
            "credential_version": 1,
        }
        token_p = jwt.encode(token_payload_parent, secret, algorithm="HS256")
        request_p = MagicMock()
        request_p.headers = {"Authorization": f"Bearer {token_p}"}
        request_p.cookies = {}

        with patch.dict(os.environ, {"TESTING": "0"}, clear=False), \
             patch("sys.modules", {k: v for k, v in sys.modules.items() if "pytest" not in k}), \
             patch("app.api.v1.parent.deps.verify_tenant_active", AsyncMock(return_value=("11111111-1111-1111-1111-111111111111", "sch_123"))):
            gen_p = require_parent(request_p, session)
            try:
                await anext(gen_p)
                assert False, "Should have queried DB and raised 403 because user does not exist"
            except HTTPException as e:
                assert e.status_code == 403
                assert "inactive or disabled" in e.detail
                assert session.get.called
                print("[PASS] Test 3: require_parent queries DB and fails closed for usr-parent-1 outside test mode")

if __name__ == "__main__":
    asyncio.run(test_portal_deps_no_bypass())
