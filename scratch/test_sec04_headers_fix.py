import os
import sys
from fastapi.testclient import TestClient

# Ensure backend root is in sys.path
sys.path.insert(0, os.path.abspath("backend"))

os.environ["ENVIRONMENT"] = "production"
os.environ["TESTING"] = "0"

from app.main import app as backend_app


def test_backend_security_headers_and_docs():
    client = TestClient(backend_app)
    
    # Check /health headers
    res = client.get("/health")
    assert res.status_code == 200
    assert res.headers.get("X-Content-Type-Options") == "nosniff"
    assert res.headers.get("X-Frame-Options") == "DENY"

    # Check API route headers (no-store, no-cache)
    res_api = client.get("/api/v1/health")
    assert res_api.headers.get("X-Content-Type-Options") == "nosniff"
    assert "no-store" in (res_api.headers.get("Cache-Control") or "")
    print("[PASS] Backend API security headers enforced (Cache-Control: no-store, X-Content-Type-Options: nosniff, X-Frame-Options: DENY)")

    # When ENVIRONMENT=production, docs_url should be None
    # Let's verify FastAPI docs_url setting when IS_PRODUCTION is True
    from app.core import config
    assert config.IS_PRODUCTION is True
    assert backend_app.docs_url is None
    assert backend_app.redoc_url is None
    assert backend_app.openapi_url is None
    print("[PASS] Backend docs/redoc/openapi endpoints disabled in production")


def test_super_admin_security_headers_and_docs():
    import subprocess
    cmd = [
        sys.executable,
        "-c",
        (
            "import os, sys; "
            "sys.path.insert(0, os.path.abspath('super_admin/backend')); "
            "os.environ['ENVIRONMENT'] = 'production'; "
            "os.environ['TESTING'] = '0'; "
            "os.environ['JWT_SECRET_KEY'] = 'A'*32; "
            "os.environ['SUPER_ADMIN_PASSWORD'] = 'SecureSuperAdmin!123'; "
            "from app.main import app as sa_app; "
            "from app.core.config import settings; "
            "assert settings.is_production is True, 'settings.is_production should be True'; "
            "assert sa_app.docs_url is None, 'docs_url should be None'; "
            "assert sa_app.redoc_url is None, 'redoc_url should be None'; "
            "assert sa_app.openapi_url is None, 'openapi_url should be None'; "
            "print('[PASS] Super-Admin docs/redoc/openapi endpoints disabled in production')"
        )
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print("Super admin test stderr:", res.stderr)
        raise RuntimeError("Super admin test failed: " + res.stderr)
    print(res.stdout.strip())


if __name__ == "__main__":
    test_backend_security_headers_and_docs()
    test_super_admin_security_headers_and_docs()
