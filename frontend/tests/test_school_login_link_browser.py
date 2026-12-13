"""Run with Playwright Chromium and the ERP Next.js app listening locally."""

import os
import unittest
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


BASE_URL = os.getenv("ERP_BROWSER_TEST_URL", "http://127.0.0.1:3000")
LINKED_SCHOOL = {"name": "Onboarded Test School", "school_code": "EDU-001"}
REMEMBERED_SCHOOL = {"name": "Remembered Test School", "school_code": "XYZ-01"}


class SchoolLoginLinkTest(unittest.TestCase):
    def test_explicit_school_wins_over_remembered_school_and_alias_branding(self):
        for result in (LINKED_SCHOOL, REMEMBERED_SCHOOL):
            with self.subTest(lookup_returns=result["school_code"]), sync_playwright() as playwright:
                browser = playwright.chromium.launch()
                try:
                    self.check_link(browser.new_page(), result)
                finally:
                    browser.close()

    def check_link(self, page, result):
        page.add_init_script(
            """() => {
                localStorage.setItem("last_school_code", "XYZ-01");
                sessionStorage.setItem("school_branding_cache:edu-001", JSON.stringify({
                    expiresAt: Date.now() + 60_000,
                    branding: { name: "Remembered Test School", school_code: "XYZ-01" },
                }));
            }"""
        )
        lookups = []

        def intercept(route):
            path = urlsplit(route.request.url).path
            if path.startswith("/api/v1/public/schools/"):
                lookups.append(path.rsplit("/", 1)[-1].upper())
                route.fulfill(json=result)
            elif path == "/api/v1/auth/login":
                route.fulfill(status=401, json={"detail": "Synthetic login response"})
            elif not route.request.url.startswith(f"{BASE_URL}/"):
                route.abort()
            else:
                route.continue_()

        page.route("**/*", intercept)
        page.goto(f"{BASE_URL}/login?school=EDU-001")
        if result == LINKED_SCHOOL:
            expect(page.get_by_role("heading", name=LINKED_SCHOOL["name"])).to_be_visible()
        else:
            expect(page.get_by_placeholder("Enter School Code")).to_have_value("EDU-001")
            expect(page.get_by_text('Unable to verify the school linked as "EDU-001".')).to_be_visible()
        expect(page.get_by_text(REMEMBERED_SCHOOL["name"])).to_have_count(0)
        self.assertEqual(lookups, ["EDU-001"])

        page.locator('form input[type="text"]').fill("school-admin@example.test")
        page.locator('form input[type="password"]').fill("synthetic-password")
        with page.expect_request("**/api/v1/auth/login") as login:
            page.get_by_role("button", name="Sign In", exact=True).click()
        self.assertEqual(login.value.post_data_json["school_code"], "EDU-001")


if __name__ == "__main__":
    unittest.main()
