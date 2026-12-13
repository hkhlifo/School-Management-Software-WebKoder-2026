"""Browser regressions for the consolidated Super Admin dashboard.

Start the ERP Next app with NEXT_PUBLIC_TURNSTILE_SITE_KEY=synthetic-test-key and
SUPER_ADMIN_JWT_SECRET=dashboard-browser-test. Start the redirect app with
NEXT_PUBLIC_ERP_URL set to ERP_BROWSER_TEST_URL (defaults to http://localhost:3000).
Run this file directly with Python and an installed Playwright Chromium.
All auth requests and the verification provider are intercepted in the browser.
"""

import os
import time
import unittest
from urllib.parse import parse_qs, urlsplit

import jwt
from playwright.sync_api import expect, sync_playwright


ERP_URL = os.getenv("ERP_BROWSER_TEST_URL", "http://localhost:3000")
LEGACY_URL = os.getenv("LEGACY_BROWSER_TEST_URL", "http://localhost:3001")
LOGIN_URL = f"{ERP_URL}/super-admin/login"
OWNER = {"id": "owner-test", "name": "Test Owner", "email": "owner@example.test", "role": "super_admin", "tenant_id": None}
PROVIDER = """
window.turnstile = {
  render(container, options) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = 'Complete test verification';
    button.onclick = () => options.callback('synthetic-response');
    container.replaceChildren(button);
    return 'synthetic-widget';
  },
  remove() {}
};
"""


class SignInBrowserTest(unittest.TestCase):
    def test_challenge_retry_and_cookie_rejection(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                self.check_sign_in(browser.new_page(), LOGIN_URL)
            finally:
                browser.close()

    def check_sign_in(self, page, url):
        submissions = []

        def intercept(route):
            request = route.request
            parsed = urlsplit(request.url)
            if parsed.hostname == "challenges.cloudflare.com":
                return route.fulfill(content_type="application/javascript", body=PROVIDER)
            if parsed.path.endswith("/auth/login") and request.method == "POST":
                submissions.append(request.post_data_json)
                if len(submissions) == 1:
                    return route.fulfill(status=403, json={"error": "CAPTCHA_REQUIRED"})
                return route.fulfill(json={"user": {"name": "Test", "email": "owner@example.test"}})
            if parsed.path.endswith("/auth/me"):
                return route.fulfill(status=401, json={"detail": "No session"})
            if parsed.path.startswith("/api/") or parsed.hostname not in {"localhost", "127.0.0.1"}:
                return route.abort()
            return route.continue_()

        page.route("**/*", intercept)
        page.goto(url)
        page.locator('input[type="email"]').fill("owner@example.test")
        page.locator('input[type="password"]').fill("synthetic-password")
        submit = page.locator('button[type="submit"]')
        submit.click()
        expect(page.get_by_text("Complete security verification, then sign in again.")).to_be_visible()
        expect(submit).to_be_disabled()
        page.get_by_role("button", name="Complete test verification").click()
        submit.click()
        expect(page.get_by_text("Sign-in was accepted", exact=False)).to_be_visible()
        self.assertEqual(len(submissions), 2)
        self.assertNotIn("turnstile_token", submissions[0])
        self.assertEqual(submissions[1]["turnstile_token"], "synthetic-response")
        self.assertEqual(page.url, url)


class DashboardBrowserTest(unittest.TestCase):
    def test_legacy_routes_and_single_dashboard(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": 1536, "height": 864}, color_scheme="dark")
                self.check_dashboard(page)
            finally:
                browser.close()

    def check_dashboard(self, page):
        token = jwt.encode(
            {"sub": OWNER["id"], "role": "super_admin", "exp": int(time.time()) + 600},
            "dashboard-browser-test",
            algorithm="HS256",
        )
        page.context.add_cookies([{"name": "super_admin_token", "value": token, "url": ERP_URL, "httpOnly": True}])
        tenant = {
            "id": "tenant-test", "school_code": "EDU-001", "name": "Test School",
            "city": "Belagavi", "status": "ACTIVE", "affiliation_board": "CBSE",
            "plan_name": "Standard Plan", "max_students": 500, "current_student_count": 20,
            "subscription_expires_at": "2026-12-24T00:00:00Z",
        }
        telemetry = {
            "total_schools": 1, "active_schools": 1, "grace_period_schools": 0,
            "suspended_schools": 0, "total_students": 20, "total_faculty": 1,
            "total_revenue_inr": "5000", "expiring_soon_count": 1, "expiring_soon": [tenant],
        }
        responses = {
            "/auth/me": OWNER,
            "/dashboard/telemetry": telemetry,
            "/tenants": [tenant],
            "/plans": [],
            "/audit-logs": [],
        }

        def intercept(route):
            url = route.request.url
            api_prefix = f"{ERP_URL}/api/v1/super-admin"
            if url.startswith(f"{api_prefix}/"):
                path = urlsplit(url).path.removeprefix("/api/v1/super-admin")
                if path == "/auth/logout":
                    return route.fulfill(status=503, json={"detail": "Service unavailable"})
                if path in responses:
                    return route.fulfill(json=responses[path])
                return route.abort()
            if url.startswith((f"{ERP_URL}/", f"{LEGACY_URL}/")):
                return route.continue_()
            return route.abort()

        page.route("**/*", intercept)
        page.goto(f"{LEGACY_URL}/login")
        expect(page).to_have_url(LOGIN_URL)
        page.goto(f"{LEGACY_URL}/")
        expect(page).to_have_url(f"{ERP_URL}/super-admin")
        expect(page.get_by_role("heading", name="Total Schools")).to_be_visible()
        expect(page.get_by_role("cell", name="EDU-001", exact=True)).to_be_visible()
        self.assertTrue(page.evaluate("matchMedia('(prefers-color-scheme: dark)').matches"))
        expect(page.locator("html")).to_have_css("color-scheme", "light")
        expect(page.locator("main").locator("..")).to_have_css("background-color", "rgb(244, 246, 248)")
        screenshot = os.getenv("DASHBOARD_SCREENSHOT_PATH")
        if screenshot:
            page.screenshot(path=screenshot)

        page.get_by_role("button", name="Sign Out").click()
        expect(page.get_by_role("alert").filter(has_text="Sign-out could not be confirmed")).to_be_visible()
        expect(page).to_have_url(f"{ERP_URL}/super-admin")

        page.get_by_role("button", name="Expiring Subscriptions", exact=True).click()
        expect(page.get_by_role("link", name="Record renewal")).to_be_visible()
        page.get_by_role("link", name="Record renewal").click()
        expect(page).to_have_url(f"{ERP_URL}/super-admin?view=plans&tenant=tenant-test")
        page.get_by_role("link", name="Back to schools").click()
        page.get_by_role("link", name="Global Audit Trail").click()
        expect(page.get_by_role("heading", name="Global Cross-Tenant Audit Trail")).to_be_visible()

        for _ in range(2):
            page.get_by_role("link", name="Onboard New School").click()
            expect(page.get_by_role("heading", name="Onboard New School")).to_be_visible()
            page.get_by_role("button", name="Cancel", exact=True).click()

        page.get_by_role("button", name="Manage", exact=True).click()
        expect(page.get_by_role("heading", name="Manage School Status")).to_be_visible()
        page.get_by_role("button", name="Delete School", exact=True).click()
        expect(page.get_by_role("heading", name="Delete School Permanently")).to_be_visible()

        page.goto(f"{ERP_URL}/super-admin/plans?tenant=tenant-test")
        self.assertEqual(urlsplit(page.url).path, "/super-admin")
        self.assertEqual(parse_qs(urlsplit(page.url).query), {"tenant": ["tenant-test"], "view": ["plans"]})


if __name__ == "__main__":
    unittest.main()
