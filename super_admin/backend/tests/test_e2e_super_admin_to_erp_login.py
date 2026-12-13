from __future__ import annotations

from pathlib import Path
import os
import socket
import subprocess
import sys
import time
import uuid

import httpx
import pytest

from app.core.config import settings
from app.db.init_db import init_and_bootstrap
from app.main import app as super_admin_app

_REPO_ROOT = Path(__file__).resolve().parents[3]
_ERP_BACKEND_DIR = _REPO_ROOT / "backend"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def erp_server(disposable_bridge_databases):
    """Start the Main 5-Panel ERP backend on a dedicated ephemeral test port."""
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["DATABASE_URL"] = settings.ERP_DATABASE_URL
    env.pop("JWT_SECRET_KEY", None)
    env["TESTING"] = "1"
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=str(_ERP_BACKEND_DIR),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.time() + 20.0
    ready = False
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"ERP server exited early with code {proc.returncode}")
        try:
            r = httpx.get(f"{base_url}/health", timeout=1.0)
            if r.status_code == 200:
                ready = True
                break
        except Exception:
            pass
        time.sleep(0.3)

    if not ready:
        proc.terminate()
        raise RuntimeError("ERP server did not become healthy in time.")

    try:
        yield base_url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.mark.asyncio
async def test_e2e_super_admin_to_erp_login_and_lifecycle(erp_server: str) -> None:
    await init_and_bootstrap()
    school_code = f"E2E-{uuid.uuid4().hex[:12].upper()}"

    admin_email = f"admin.kle.{uuid.uuid4().hex[:6]}@kle.edu"
    sa_transport = httpx.ASGITransport(app=super_admin_app)

    async with (
        httpx.AsyncClient(transport=sa_transport, base_url="http://sa-test") as sa_client,
        httpx.AsyncClient(base_url=erp_server, timeout=10.0) as erp_client,
    ):
        # Login to Super-Admin
        sa_login = await sa_client.post(
            "/api/v1/super-admin/auth/login",
            json={
                "email": settings.SUPER_ADMIN_EMAIL,
                "password": settings.SUPER_ADMIN_PASSWORD,
            },
        )
        assert sa_login.status_code == 200, sa_login.text
        sa_headers = {"Authorization": f"Bearer {sa_login.json()['access_token']}"}

        # 1. Onboard a school unique to this test run
        onboard_res = await sa_client.post(
            "/api/v1/super-admin/schools",
            headers=sa_headers,
            json={
                "name": "Kle Society School",
                "school_code": school_code,
                "board": "CBSE",
                "city": "Belagavi",
                "contact_person": "Principal KLE",
                "contact_phone": "9988776655",
                "contact_email": "office@kle.edu",
                "admin_name": "KLE Admin",
                "admin_email": admin_email,
                "total_agreed_fee": "75000.00",
                "initial_paid_amount": "25000.00",
                "payment_mode": "BANK_TRANSFER",
            },
        )
        assert onboard_res.status_code == 201, onboard_res.text
        school_id = onboard_res.json()["school"]["id"]
        temp_password = onboard_res.json()["credentials"]["generated_password"]

        try:
            # Verify public school branding lookup (case-insensitive, public fields only)
            pub_res = await erp_client.get(f"/api/v1/public/schools/{school_code.lower()}")
            assert pub_res.status_code == 200, pub_res.text
            pub_data = pub_res.json()
            assert pub_data["school_code"] == school_code
            assert pub_data["name"] == "Kle Society School"
            assert set(pub_data.keys()) <= {"name", "school_code", "logo_url", "primary_color_hex"}

            # 2. Main ERP Login (case-insensitive school_code)
            erp_login = await erp_client.post(
                "/api/v1/auth/login",
                json={
                    "school_code": school_code.lower(),
                    "identifier": admin_email,
                    "password": temp_password,
                },
            )
            assert erp_login.status_code == 200, erp_login.text
            login_data = erp_login.json()
            assert login_data["user"]["must_change_password"] is True
            assert login_data["user"]["school_code"] == school_code
            erp_token = login_data["access_token"]
            erp_headers = {"Authorization": f"Bearer {erp_token}"}

            # Also verify /api/v1/admin/auth/login works with the same credentials
            admin_login = await erp_client.post(
                "/api/v1/admin/auth/login",
                json={
                    "school_code": school_code,
                    "email": admin_email,
                    "password": temp_password,
                },
            )
            assert admin_login.status_code == 200, admin_login.text
            assert admin_login.json()["user"]["must_change_password"] is True

            # 3. Change password -> must_change_password becomes False + access dashboard stats
            new_pw = "KleSecure@2026!"
            cp_res = await erp_client.post(
                "/api/v1/admin/auth/change-password",
                headers=erp_headers,
                json={"current_password": temp_password, "new_password": new_pw},
            )
            assert cp_res.status_code == 200, cp_res.text
            assert cp_res.json()["must_change_password"] is False

            relogin = await erp_client.post(
                "/api/v1/auth/login",
                json={
                    "school_code": school_code,
                    "identifier": admin_email,
                    "password": new_pw,
                },
            )
            assert relogin.status_code == 200, relogin.text
            assert relogin.json()["user"]["must_change_password"] is False
            erp_headers = {"Authorization": f"Bearer {relogin.json()['access_token']}"}

            stats_res = await erp_client.get(
                "/api/v1/admin/dashboard/stats",
                headers=erp_headers,
            )
            assert stats_res.status_code == 200, stats_res.text
            stats = stats_res.json()
            assert stats["students"] == 0
            assert stats["teachers"] == 0
            assert stats["classes"] == 10
            assert stats["school_profile"]["school_code"] == school_code
            assert stats["school_profile"]["affiliation_board"] == "CBSE"
            assert stats["school_profile"]["city"] == "Belagavi"
            assert stats["school_profile"]["state"] == "Karnataka"

            # 4. Suspend in Super-Admin -> Main ERP rejects login & API requests
            susp_res = await sa_client.patch(
                f"/api/v1/super-admin/schools/{school_id}/status",
                headers=sa_headers,
                json={"status": "SUSPENDED", "suspension_reason": "Payment overdue"},
            )
            assert susp_res.status_code == 200, susp_res.text

            blocked_login = await erp_client.post(
                "/api/v1/auth/login",
                json={
                    "school_code": school_code,
                    "identifier": admin_email,
                    "password": new_pw,
                },
            )
            assert blocked_login.status_code in (402, 403), blocked_login.text

            blocked_api = await erp_client.get(
                "/api/v1/admin/dashboard/stats",
                headers=erp_headers,
            )
            assert blocked_api.status_code in (402, 403), blocked_api.text

            # 5. Rescue credentials + Reactivate -> rescued password logs in with must_change_password == True
            rescue_res = await sa_client.post(
                f"/api/v1/super-admin/schools/{school_id}/rescue-credentials",
                headers=sa_headers,
                json={},
            )
            assert rescue_res.status_code == 200, rescue_res.text
            rescued_pw = rescue_res.json()["new_password"]

            react_res = await sa_client.patch(
                f"/api/v1/super-admin/schools/{school_id}/status",
                headers=sa_headers,
                json={"status": "ACTIVE"},
            )
            assert react_res.status_code == 200, react_res.text

            rescued_login = await erp_client.post(
                "/api/v1/auth/login",
                json={
                    "school_code": school_code,
                    "identifier": admin_email,
                    "password": rescued_pw,
                },
            )
            assert rescued_login.status_code == 200, rescued_login.text
            assert rescued_login.json()["user"]["must_change_password"] is True

        finally:
            await sa_client.delete(
                f"/api/v1/super-admin/schools/{school_id}",
                headers=sa_headers,
            )

