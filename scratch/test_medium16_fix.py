import unittest
from pathlib import Path

class TestMedium16Fix(unittest.TestCase):
    def test_super_admin_fetch_no_localstorage_token(self):
        super_admin_api_path = Path("frontend/src/lib/superAdminApi.ts")
        content = super_admin_api_path.read_text(encoding="utf-8")
        self.assertNotIn('localStorage.getItem("sa_access_token")', content)
        self.assertNotIn("Bearer ${token}", content)

    def test_super_admin_login_does_not_set_sa_access_token(self):
        login_path = Path("frontend/src/app/(super-admin)/super-admin/login/page.tsx")
        content = login_path.read_text(encoding="utf-8")
        self.assertNotIn('localStorage.setItem("sa_access_token"', content)
        self.assertIn('localStorage.removeItem("sa_access_token")', content)

    def test_tenant_login_purges_sa_access_token(self):
        tenant_login_path = Path("frontend/src/app/(auth)/login/page.tsx")
        content = tenant_login_path.read_text(encoding="utf-8")
        self.assertIn('localStorage.removeItem("sa_access_token")', content)

if __name__ == "__main__":
    unittest.main()
