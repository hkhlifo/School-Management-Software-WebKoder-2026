import os
import sys
import unittest
from unittest.mock import patch

# Add super_admin backend directory to sys.path
super_admin_dir = r"d:\school_managemtn_antigravity\super_admin\backend"
if super_admin_dir not in sys.path:
    sys.path.insert(0, super_admin_dir)

class TestIssue12Fix(unittest.TestCase):

    def test_production_rejects_default_password(self):
        env_vars = {
            "ENVIRONMENT": "production",
            "JWT_SECRET_KEY": "a" * 32,
            "SUPER_ADMIN_PASSWORD": "Admin@12345",
            "TESTING": "0",
        }
        with patch.dict(os.environ, env_vars, clear=False):
            # Reload module
            if "app.core.config" in sys.modules:
                del sys.modules["app.core.config"]
            with self.assertRaises(RuntimeError) as cm:
                import app.core.config
            self.assertIn("SUPER_ADMIN_PASSWORD", str(cm.exception))

    def test_production_rejects_weak_jwt_secret(self):
        env_vars = {
            "ENVIRONMENT": "production",
            "JWT_SECRET_KEY": "short",
            "SUPER_ADMIN_PASSWORD": "StrongPassword!2026",
            "TESTING": "0",
        }
        with patch.dict(os.environ, env_vars, clear=False):
            if "app.core.config" in sys.modules:
                del sys.modules["app.core.config"]
            with self.assertRaises(RuntimeError) as cm:
                import app.core.config
            self.assertIn("JWT_SECRET_KEY", str(cm.exception))

    def test_production_accepts_strong_credentials(self):
        env_vars = {
            "ENVIRONMENT": "production",
            "JWT_SECRET_KEY": "super_strong_production_secret_key_64_characters_long_abcdef12345678",
            "SUPER_ADMIN_PASSWORD": "UltraSecurePassword2026!#",
            "TESTING": "0",
        }
        with patch.dict(os.environ, env_vars, clear=False):
            if "app.core.config" in sys.modules:
                del sys.modules["app.core.config"]
            import app.core.config
            self.assertEqual(app.core.config.settings.ENVIRONMENT, "production")
            self.assertEqual(app.core.config.settings.SUPER_ADMIN_PASSWORD, "UltraSecurePassword2026!#")

if __name__ == "__main__":
    unittest.main()
