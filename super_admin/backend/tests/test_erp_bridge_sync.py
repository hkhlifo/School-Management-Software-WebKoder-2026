from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy import text

from app.core.config import settings
from app.core.security import verify_password
from app.db.erp_bridge import get_erp_tx
from app.db.init_db import init_and_bootstrap
from app.db.session import AsyncSessionLocal
from app.main import app
from app.services.erp_sync import derive_erp_school_id, derive_erp_user_id


@pytest.mark.asyncio
async def test_super_admin_to_erp_bridge_lifecycle(disposable_bridge_databases) -> None:
    await init_and_bootstrap()

    unique_tag = uuid.uuid4().hex[:6].upper()
    school_code = f"BRG-{unique_tag}"
    admin_email = f"principal.{unique_tag.lower()}@bridge-test.edu"

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        login_res = await client.post(
            "/api/v1/super-admin/auth/login",
            json={
                "email": settings.SUPER_ADMIN_EMAIL,
                "password": settings.SUPER_ADMIN_PASSWORD,
            },
        )
        assert login_res.status_code == 200, login_res.text
        token = login_res.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # 1. Onboard school -> verify immediate sync to sms_db
        onboard_res = await client.post(
            "/api/v1/super-admin/schools",
            headers=headers,
            json={
                "name": f"Bridge Test Academy {unique_tag}",
                "school_code": school_code,
                "board": "CBSE",
                "city": "Bengaluru",
                "contact_person": "Dr. Rao",
                "contact_phone": "9876543210",
                "contact_email": f"contact.{unique_tag.lower()}@bridge-test.edu",
                "admin_name": "Admin Clerk",
                "admin_email": admin_email,
                "total_agreed_fee": "50000.00",
                "initial_paid_amount": "10000.00",
                "payment_mode": "UPI",
            },
        )
        assert onboard_res.status_code == 201, onboard_res.text
        body = onboard_res.json()
        school_uuid = uuid.UUID(body["school"]["id"])
        erp_school_id = derive_erp_school_id(school_uuid)
        temp_password = body["credentials"]["generated_password"]

        try:
            async with AsyncSessionLocal() as control_session:
                credential_id = await control_session.scalar(
                    text("SELECT id FROM school_admins WHERE school_id = :sid"), {"sid": school_uuid}
                )
                assert credential_id is not None
            async with get_erp_tx() as erp_session:
                erp_school = (
                    await erp_session.execute(
                        text("SELECT id, code, name, is_active FROM schools WHERE id = :sid"),
                        {"sid": erp_school_id},
                    )
                ).mappings().one_or_none()
                assert erp_school is not None
                assert erp_school["code"] == school_code
                assert erp_school["is_active"] is True

                erp_tenant = (
                    await erp_session.execute(
                        text("SELECT id, school_code, school_id, status FROM tenants WHERE id = :tid"),
                        {"tid": school_uuid},
                    )
                ).mappings().one_or_none()
                assert erp_tenant is not None
                assert erp_tenant["school_code"] == school_code
                assert erp_tenant["school_id"] == erp_school_id
                assert erp_tenant["status"] == "ACTIVE"

                erp_user = (
                    await erp_session.execute(
                        text(
                            "SELECT id, email, user_type, password_hash, must_change_password, is_active "
                            "FROM users WHERE school_id = :sid AND user_type = 'admin'"
                        ),
                        {"sid": erp_school_id},
                    )
                ).mappings().one_or_none()
                assert erp_user is not None
                assert erp_user["id"] == derive_erp_user_id(credential_id)
                assert erp_user["email"] == admin_email
                assert erp_user["must_change_password"] is True
                assert erp_user["is_active"] is True
                assert verify_password(temp_password, erp_user["password_hash"])

                cls_count = (
                    await erp_session.execute(
                        text("SELECT COUNT(*) FROM classes WHERE school_id = :sid"),
                        {"sid": erp_school_id},
                    )
                ).scalar_one()
                assert cls_count == 10

                fc_count = (
                    await erp_session.execute(
                        text("SELECT COUNT(*) FROM fee_categories WHERE tenant_id = :sid"),
                        {"sid": erp_school_id},
                    )
                ).scalar_one()
                assert fc_count == 3

                anf_count = (
                    await erp_session.execute(
                        text("SELECT COUNT(*) FROM admission_number_formats WHERE school_id = :sid"),
                        {"sid": erp_school_id},
                    )
                ).scalar_one()
                assert anf_count >= 1

            # 2. Rescue credentials -> verify sms_db.users password_hash updates
            rescue_res = await client.post(
                f"/api/v1/super-admin/schools/{school_uuid}/rescue-credentials",
                headers=headers,
                json={"admin_name": "Updated Admin Clerk"},
            )
            assert rescue_res.status_code == 200, rescue_res.text
            new_password = rescue_res.json()["new_password"]

            async with get_erp_tx() as erp_session:
                erp_user_after = (
                    await erp_session.execute(
                        text(
                            "SELECT name, password_hash, must_change_password "
                            "FROM users WHERE school_id = :sid AND user_type = 'admin'"
                        ),
                        {"sid": erp_school_id},
                    )
                ).mappings().one()
                assert erp_user_after["name"] == "Updated Admin Clerk"
                assert erp_user_after["must_change_password"] is True
                assert verify_password(new_password, erp_user_after["password_hash"])

            # 3. Status toggle SUSPENDED -> ACTIVE -> DEBOARDED
            suspend_res = await client.patch(
                f"/api/v1/super-admin/schools/{school_uuid}/status",
                headers=headers,
                json={"status": "SUSPENDED", "suspension_reason": "Invoice overdue"},
            )
            assert suspend_res.status_code == 200, suspend_res.text

            async with get_erp_tx() as erp_session:
                s_row = (
                    await erp_session.execute(
                        text("SELECT is_active FROM schools WHERE id = :sid"),
                        {"sid": erp_school_id},
                    )
                ).mappings().one()
                t_row = (
                    await erp_session.execute(
                        text("SELECT status, suspension_reason FROM tenants WHERE id = :tid"),
                        {"tid": school_uuid},
                    )
                ).mappings().one()
                u_row = (
                    await erp_session.execute(
                        text("SELECT is_active, account_status FROM users WHERE school_id = :sid AND user_type = 'admin'"),
                        {"sid": erp_school_id},
                    )
                ).mappings().one()
                assert s_row["is_active"] is False
                assert t_row["status"] == "SUSPENDED"
                assert t_row["suspension_reason"] == "Invoice overdue"
                assert u_row["is_active"] is False
                assert u_row["account_status"] == "SUSPENDED"

            reactivate_res = await client.patch(
                f"/api/v1/super-admin/schools/{school_uuid}/status",
                headers=headers,
                json={"status": "ACTIVE"},
            )
            assert reactivate_res.status_code == 200, reactivate_res.text

            async with get_erp_tx() as erp_session:
                t_row = (
                    await erp_session.execute(
                        text("SELECT status, suspension_reason FROM tenants WHERE id = :tid"),
                        {"tid": school_uuid},
                    )
                ).mappings().one()
                assert t_row["status"] == "ACTIVE"
                assert t_row["suspension_reason"] is None

        finally:
            del_res = await client.delete(
                f"/api/v1/super-admin/schools/{school_uuid}",
                headers=headers,
            )
            assert del_res.status_code == 409, del_res.text

        async with get_erp_tx() as erp_session:
            rem_school = (
                await erp_session.execute(
                    text("SELECT id FROM schools WHERE id = :sid"),
                    {"sid": erp_school_id},
                )
            ).scalar_one_or_none()
            rem_tenant = (
                await erp_session.execute(
                    text("SELECT id FROM tenants WHERE id = :tid"),
                    {"tid": school_uuid},
                )
            ).scalar_one_or_none()
            assert rem_school is not None
            assert rem_tenant is not None

