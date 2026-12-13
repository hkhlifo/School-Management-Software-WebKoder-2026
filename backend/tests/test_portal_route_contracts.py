from pathlib import Path
import re

import pytest
from fastapi.testclient import TestClient

from app.core.config import COOKIE_NAME
from app.main import app


ERP_PAGES = Path(__file__).resolve().parents[2] / "frontend" / "src" / "app"


def test_admin_sidebar_targets_exist():
    dashboard = ERP_PAGES / "(dashboard)"
    layout = (dashboard / "layout.tsx").read_text(encoding="utf-8")
    destinations = re.findall(r'href: "(/[^"]*)"', layout)
    assert "/teachers" in destinations
    for destination in destinations:
        assert (dashboard / destination.lstrip("/") / "page.tsx").is_file(), destination


def test_teacher_sign_out_clears_erp_cookies():
    layout = (ERP_PAGES / "(teacher)" / "teacher" / "layout.tsx").read_text(encoding="utf-8")
    assert 'fetch("/api/v1/auth/logout"' in layout
    client = TestClient(app)
    cookie_names = {COOKIE_NAME, "auth_token"}
    for name in cookie_names:
        client.cookies.set(name, "old-session", domain="testserver.local", path="/")
    response = client.post("/api/v1/auth/logout")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    for name in cookie_names:
        assert name not in client.cookies
        assert any(
            header.startswith(f"{name}=") and "Max-Age=0" in header and "Path=/" in header
            for header in response.headers.get_list("set-cookie")
        )


@pytest.mark.parametrize(
    ("method", "path", "handler"),
    [
        ("POST", "/api/v1/teacher/attendance/submit", "submit_daily_attendance"),
        ("GET", "/api/v1/student/attendance/telemetry", "get_student_attendance_telemetry_compat"),
    ],
)
def test_attendance_route_keeps_its_public_contract(method, path, handler):
    operation = app.openapi()["paths"][path][method.lower()]
    assert operation["operationId"].startswith(f"{handler}_")
