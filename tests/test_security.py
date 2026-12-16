import re
import unittest

from helpers import AppTestCase

from werkzeug.security import check_password_hash


class SecurityHeadersTests(AppTestCase):
    def test_security_headers_are_present(self):
        response = self.client.get("/")
        self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(response.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("Referrer-Policy", response.headers)
        csp = response.headers.get("Content-Security-Policy", "")
        self.assertIn("default-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)

    def test_session_cookie_configuration(self):
        self.assertTrue(self.app.config["SESSION_COOKIE_HTTPONLY"])
        self.assertEqual(self.app.config["SESSION_COOKIE_SAMESITE"], "Lax")
        self.assertNotEqual(
            self.app.config["SECRET_KEY"], "kofdom-foundation-secret-key"
        )


class CsrfTests(AppTestCase):
    def test_post_without_csrf_token_is_rejected(self):
        response = self.client.post(
            "/donate",
            data={
                "name": "No Token",
                "amount": "10",
                "purpose": "Education",
                "payment_method": "Cash",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"security token", response.data)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM donations"), 0)

    def test_post_with_invalid_csrf_token_is_rejected(self):
        self.token()
        response = self.client.post(
            "/volunteer",
            data={"name": "Bad Token", "csrf_token": "not-the-token"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM volunteers"), 0)

    def test_login_requires_csrf_token(self):
        response = self.client.post(
            "/admin/login",
            data={"username": "admin", "password": "testpass123"},
        )
        self.assertEqual(response.status_code, 400)

    def test_donation_confirm_is_post_only(self):
        donation_id = self.insert_donation()
        self.login_ok()
        response = self.client.get(f"/admin/donations/{donation_id}/confirm")
        self.assertEqual(response.status_code, 405)
        self.assertEqual(
            self.scalar("SELECT status FROM donations WHERE id = ?", (donation_id,)),
            "Pending",
        )

    def test_logout_is_post_only(self):
        self.login_ok()
        self.assertEqual(self.client.get("/admin/logout").status_code, 405)

    def test_admin_post_without_login_is_rejected_even_with_csrf(self):
        donation_id = self.insert_donation()
        response = self.post(f"/admin/donations/{donation_id}/confirm")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login", response.headers["Location"])
        self.assertEqual(
            self.scalar("SELECT status FROM donations WHERE id = ?", (donation_id,)),
            "Pending",
        )


class AuthenticationTests(AppTestCase):
    def test_admin_pages_require_login(self):
        for path in (
            "/admin",
            "/admin/donations",
            "/admin/beneficiaries",
            "/admin/volunteers",
            "/admin/projects",
            "/admin/events",
            "/admin/messages",
            "/admin/reports",
            "/admin/password",
        ):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 302, path)
            self.assertIn("/admin/login", response.headers["Location"], path)

    def test_login_page_does_not_leak_demo_credentials(self):
        body = self.client.get("/admin/login").get_data(as_text=True)
        self.assertNotIn("admin123", body)
        self.assertNotIn("testpass123", body)
        self.assertNotIn("Demo login", body)

    def test_admin_password_is_hashed_in_database(self):
        row = self.query("SELECT username, password_hash FROM admin_users")[0]
        self.assertEqual(row["username"], "admin")
        self.assertNotEqual(row["password_hash"], self.admin_password)
        self.assertNotIn(self.admin_password, row["password_hash"])
        self.assertTrue(check_password_hash(row["password_hash"], self.admin_password))

    def test_login_rejects_wrong_credentials(self):
        response = self.login(password="wrong-password")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Invalid username or password", response.get_data(as_text=True))
        self.assertEqual(self.client.get("/admin").status_code, 302)

    def test_login_and_logout_flow(self):
        self.login_ok()
        self.assertEqual(self.client.get("/admin").status_code, 200)
        response = self.post("/admin/logout")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get("/admin").status_code, 302)

    def test_login_rate_limit_blocks_bruteforce(self):
        token = self.token("/admin/login")
        for _ in range(5):
            response = self.client.post(
                "/admin/login",
                data={
                    "username": "admin",
                    "password": "wrong",
                    "csrf_token": token,
                },
            )
            self.assertEqual(response.status_code, 200)

        response = self.client.post(
            "/admin/login",
            data={
                "username": "admin",
                "password": self.admin_password,
                "csrf_token": token,
            },
        )
        self.assertEqual(response.status_code, 429)
        self.assertIn(
            "Too many failed login attempts", response.get_data(as_text=True)
        )
        self.assertEqual(self.client.get("/admin").status_code, 302)

    def test_successful_login_resets_failed_attempts(self):
        token = self.token("/admin/login")
        for _ in range(3):
            self.client.post(
                "/admin/login",
                data={"username": "admin", "password": "wrong", "csrf_token": token},
            )
        ok = self.client.post(
            "/admin/login",
            data={
                "username": "admin",
                "password": self.admin_password,
                "csrf_token": token,
            },
        )
        self.assertEqual(ok.status_code, 302)
        limiter = self.app.extensions["login_limiter"]
        self.assertEqual(limiter.retry_after("127.0.0.1"), 0)

    def test_change_password_flow(self):
        self.login_ok()
        token = self.token("/admin/password")

        # Wrong current password is rejected.
        response = self.client.post(
            "/admin/password",
            data={
                "current_password": "nope",
                "new_password": "newpass456",
                "confirm_password": "newpass456",
                "csrf_token": token,
            },
            follow_redirects=True,
        )
        self.assertIn("Current password is incorrect", response.get_data(as_text=True))

        # Too short is rejected.
        response = self.client.post(
            "/admin/password",
            data={
                "current_password": self.admin_password,
                "new_password": "short",
                "confirm_password": "short",
                "csrf_token": token,
            },
            follow_redirects=True,
        )
        self.assertIn("at least 8 characters", response.get_data(as_text=True))

        # Mismatched confirmation is rejected.
        response = self.client.post(
            "/admin/password",
            data={
                "current_password": self.admin_password,
                "new_password": "newpass456",
                "confirm_password": "different789",
                "csrf_token": token,
            },
            follow_redirects=True,
        )
        self.assertIn("do not match", response.get_data(as_text=True))

        # Valid change succeeds.
        response = self.client.post(
            "/admin/password",
            data={
                "current_password": self.admin_password,
                "new_password": "newpass456",
                "confirm_password": "newpass456",
                "csrf_token": token,
            },
            follow_redirects=True,
        )
        self.assertIn("Password updated successfully", response.get_data(as_text=True))

        self.post("/admin/logout")
        self.assertEqual(self.login(password=self.admin_password).status_code, 200)
        self.assertEqual(self.login(password="newpass456").status_code, 302)

    def test_search_parameters_are_parameterised(self):
        self.login_ok()
        response = self.client.get(
            "/admin/donations", query_string={"q": "' OR 1=1 --"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("No donations found", response.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
