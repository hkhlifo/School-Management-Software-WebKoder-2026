import os
import subprocess
import sys


def test_production_with_testing_raises():
    cmd = [
        sys.executable,
        "-c",
        "import os; os.environ['ENVIRONMENT']='production'; os.environ['TESTING']='1'; import app.core.config"
    ]
    env = os.environ.copy()
    env["PYTHONPATH"] = "backend"
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
    assert proc.returncode != 0, "Startup must fail when ENVIRONMENT=production and TESTING=1"
    assert "FATAL SECURITY CONFIGURATION: TESTING mode cannot be enabled when ENVIRONMENT=production" in proc.stderr
    print("[PASS] Startup fails fast with RuntimeError when ENVIRONMENT=production and TESTING=1")


def test_production_safe_defaults():
    cmd = [
        sys.executable,
        "-c",
        "import os; os.environ['ENVIRONMENT']='production'; os.environ.pop('TESTING', None); from app.core import config; assert config.IS_PRODUCTION is True; assert config.IS_TESTING is False; assert config.COOKIE_SECURE is True; print('PROD_OK')"
    ]
    env = os.environ.copy()
    env["PYTHONPATH"] = "backend"
    env.pop("TESTING", None)
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
    assert proc.returncode == 0, f"Failed: {proc.stderr}"
    assert "PROD_OK" in proc.stdout
    print("[PASS] In production, IS_PRODUCTION=True, IS_TESTING=False, COOKIE_SECURE=True")


def test_development_testing_allowed():
    cmd = [
        sys.executable,
        "-c",
        "import os; os.environ['ENVIRONMENT']='development'; os.environ['TESTING']='1'; from app.core import config; assert config.IS_PRODUCTION is False; assert config.IS_TESTING is True; print('DEV_OK')"
    ]
    env = os.environ.copy()
    env["PYTHONPATH"] = "backend"
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
    assert proc.returncode == 0, f"Failed: {proc.stderr}"
    assert "DEV_OK" in proc.stdout
    print("[PASS] In development, TESTING=1 is permitted without crash")


if __name__ == "__main__":
    test_production_with_testing_raises()
    test_production_safe_defaults()
    test_development_testing_allowed()
    print("ALL ISSUE 3 VALIDATION CHECKS PASSED!")
