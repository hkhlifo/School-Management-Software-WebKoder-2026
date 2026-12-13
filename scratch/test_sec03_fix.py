import asyncio
import os
import sys
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

# Ensure backend root is in sys.path
sys.path.insert(0, os.path.abspath("backend"))

from app.api.v1.parent.deps import require_parent
from app.api.v1.teacher.deps import require_teacher
from app.api.v1.student.deps import require_student
from app.api.v1.principal.deps import require_principal
from app.middleware.tenant import JWT_SECRET_KEY, JWT_ALGORITHM
import jwt


def create_token(role: str, user_id: str, school_id: str, tenant_id: str):
    return jwt.encode(
        {
            "sub": user_id,
            "role": role,
            "user_type": role,
            "school_id": school_id,
            "tenant_id": tenant_id,
            "credential_version": 1,
        },
        JWT_SECRET_KEY,
        algorithm=JWT_ALGORITHM,
    )


async def test_portal_deps_apply_pg_gucs():
    test_tenant_id = str(uuid.uuid4())
    test_school_id = "school_test_123"

    mock_tenant = MagicMock()
    mock_tenant.id = uuid.UUID(test_tenant_id)
    mock_tenant.school_id = test_school_id
    mock_tenant.status = "ACTIVE"
    mock_tenant.subscription_status = "ACTIVE"

    # Test Parent
    with patch("app.api.v1.parent.deps.apply_pg_tenant_gucs", new_callable=AsyncMock) as mock_gucs:
        mock_req = MagicMock()
        mock_req.headers = {
            "Authorization": f"Bearer {create_token('parent', 'usr-parent-1', test_school_id, test_tenant_id)}"
        }
        mock_req.cookies = {}

        mock_session = AsyncMock()
        mock_session.info = {}
        mock_session.execute.return_value.scalar_one_or_none = MagicMock(return_value=mock_tenant)
        mock_session.execute.return_value.scalar_one_or_none.return_value = mock_tenant

        gen = require_parent(mock_req, mock_session)
        ctx = await anext(gen)
        assert ctx["role"] == "parent"
        mock_gucs.assert_awaited_once()
        args = mock_gucs.await_args[0]
        assert str(args[1]) == test_tenant_id
        assert args[2] == test_school_id
        assert mock_session.info.get("tenant_uuid") == uuid.UUID(test_tenant_id)
        assert mock_session.info.get("tenant_school_id") == test_school_id
        try:
            await anext(gen)
        except StopAsyncIteration:
            pass
        print("[PASS] require_parent synchronizes PostgreSQL RLS GUCs")

    # Test Teacher
    with patch("app.api.v1.teacher.deps.apply_pg_tenant_gucs", new_callable=AsyncMock) as mock_gucs:
        mock_req = MagicMock()
        mock_req.headers = {
            "Authorization": f"Bearer {create_token('teacher', 'usr-teacher-1', test_school_id, test_tenant_id)}"
        }
        mock_req.cookies = {}

        mock_session = AsyncMock()
        mock_session.info = {}
        mock_session.execute.return_value.scalar_one_or_none = MagicMock(return_value=mock_tenant)

        gen = require_teacher(mock_req, mock_session)
        ctx = await anext(gen)
        assert ctx["role"] == "teacher"
        mock_gucs.assert_awaited_once()
        args = mock_gucs.await_args[0]
        assert str(args[1]) == test_tenant_id
        assert args[2] == test_school_id
        assert mock_session.info.get("tenant_uuid") == uuid.UUID(test_tenant_id)
        assert mock_session.info.get("tenant_school_id") == test_school_id
        try:
            await anext(gen)
        except StopAsyncIteration:
            pass
        print("[PASS] require_teacher synchronizes PostgreSQL RLS GUCs")

    # Test Student
    with patch("app.api.v1.student.deps.apply_pg_tenant_gucs", new_callable=AsyncMock) as mock_gucs:
        mock_req = MagicMock()
        mock_req.headers = {
            "Authorization": f"Bearer {create_token('student', 'usr-student-1', test_school_id, test_tenant_id)}"
        }
        mock_req.cookies = {}

        mock_session = AsyncMock()
        mock_session.info = {}
        mock_session.execute.return_value.scalar_one_or_none = MagicMock(return_value=mock_tenant)

        gen = require_student(mock_req, mock_session)
        ctx = await anext(gen)
        assert ctx["role"] == "student"
        mock_gucs.assert_awaited_once()
        args = mock_gucs.await_args[0]
        assert str(args[1]) == test_tenant_id
        assert args[2] == test_school_id
        assert mock_session.info.get("tenant_uuid") == uuid.UUID(test_tenant_id)
        assert mock_session.info.get("tenant_school_id") == test_school_id
        try:
            await anext(gen)
        except StopAsyncIteration:
            pass
        print("[PASS] require_student synchronizes PostgreSQL RLS GUCs")

    # Test Principal
    with patch("app.api.v1.principal.deps.apply_pg_tenant_gucs", new_callable=AsyncMock) as mock_gucs:
        mock_req = MagicMock()
        mock_req.headers = {
            "Authorization": f"Bearer {create_token('principal', 'usr-principal-1', test_school_id, test_tenant_id)}"
        }
        mock_req.cookies = {}

        mock_session = AsyncMock()
        mock_session.info = {}
        mock_session.execute.return_value.scalar_one_or_none = MagicMock(return_value=mock_tenant)

        gen = require_principal(mock_req, mock_session)
        ctx = await anext(gen)
        assert ctx["role"] == "principal"
        mock_gucs.assert_awaited_once()
        args = mock_gucs.await_args[0]
        assert str(args[1]) == test_tenant_id
        assert args[2] == test_school_id
        assert mock_session.info.get("tenant_uuid") == uuid.UUID(test_tenant_id)
        assert mock_session.info.get("tenant_school_id") == test_school_id
        try:
            await anext(gen)
        except StopAsyncIteration:
            pass
        print("[PASS] require_principal synchronizes PostgreSQL RLS GUCs")


if __name__ == "__main__":
    os.environ["TESTING"] = "1"
    asyncio.run(test_portal_deps_apply_pg_gucs())
