import unittest
from unittest.mock import patch

from helpers import AppTestCase

from kofdom.mail import send_email


class FakeSMTP:
    instances = []

    def __init__(self, host, port, timeout=None):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.started_tls = False
        self.login_args = None
        self.sent = []
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def starttls(self):
        self.started_tls = True

    def login(self, username, password):
        self.login_args = (username, password)

    def send_message(self, message):
        self.sent.append(message)


class MailHelperTests(AppTestCase):
    def setUp(self):
        super().setUp()
        FakeSMTP.instances = []
        self.app.config.update(
            MAIL_ENABLED=True,
            SMTP_HOST="smtp.test.local",
            SMTP_PORT=587,
            SMTP_USER="mailer",
            SMTP_PASSWORD="secret",
            MAIL_FROM="no-reply@kofdomfoundation.org",
            ADMIN_EMAIL="admin@kofdomfoundation.org",
        )

    def test_disabled_mail_returns_false_and_logs(self):
        self.app.config["MAIL_ENABLED"] = False
        with self.assertLogs(self.app.logger, level="INFO") as logs:
            sent = send_email(self.app, "donor@example.com", "Subject", "Body")
        self.assertFalse(sent)
        self.assertTrue(any("MAIL_ENABLED is off" in line for line in logs.output))

    def test_enabled_mail_sends_through_smtp(self):
        with patch("kofdom.mail.smtplib.SMTP", FakeSMTP):
            sent = send_email(self.app, "donor@example.com", "Hello", "Message body")
        self.assertTrue(sent)
        self.assertEqual(len(FakeSMTP.instances), 1)
        smtp = FakeSMTP.instances[0]
        self.assertEqual(smtp.host, "smtp.test.local")
        self.assertTrue(smtp.started_tls)
        self.assertEqual(smtp.login_args, ("mailer", "secret"))
        self.assertEqual(len(smtp.sent), 1)
        message = smtp.sent[0]
        self.assertEqual(message["To"], "donor@example.com")
        self.assertEqual(message["Subject"], "Hello")
        self.assertIn("Message body", message.get_content())

    def test_smtp_failure_does_not_raise(self):
        class BrokenSMTP:
            def __init__(self, *args, **kwargs):
                raise OSError("connection refused")

        with patch("kofdom.mail.smtplib.SMTP", BrokenSMTP):
            with self.assertLogs(self.app.logger, level="ERROR"):
                sent = send_email(self.app, "donor@example.com", "Hello", "Body")
        self.assertFalse(sent)

    def test_missing_smtp_host_returns_false(self):
        self.app.config["SMTP_HOST"] = ""
        with self.assertLogs(self.app.logger, level="WARNING"):
            sent = send_email(self.app, "donor@example.com", "Hello", "Body")
        self.assertFalse(sent)

    def test_donation_sends_receipt_and_admin_notification(self):
        project_id = self.scalar("SELECT id FROM projects ORDER BY id LIMIT 1")
        with patch("kofdom.mail.smtplib.SMTP", FakeSMTP):
            response = self.post(
                "/donate",
                self.valid_donation(
                    email="donor@example.com",
                    amount="75",
                    project_id=str(project_id),
                ),
            )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(FakeSMTP.instances), 2)
        recipients = [smtp.sent[0]["To"] for smtp in FakeSMTP.instances]
        self.assertIn("donor@example.com", recipients)
        self.assertIn("admin@kofdomfoundation.org", recipients)
        receipt_bodies = [
            smtp.sent[0].get_content() for smtp in FakeSMTP.instances
        ]
        self.assertTrue(any("GHS 75.00" in body for body in receipt_bodies))

    def test_confirming_donation_sends_confirmation_email(self):
        with patch("kofdom.mail.smtplib.SMTP", FakeSMTP):
            self.post(
                "/donate", self.valid_donation(email="donor@example.com", amount="60")
            )
        donation_id = self.scalar("SELECT id FROM donations")
        self.login_ok()
        FakeSMTP.instances = []
        with patch("kofdom.mail.smtplib.SMTP", FakeSMTP):
            response = self.post(f"/admin/donations/{donation_id}/confirm")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(FakeSMTP.instances), 1)
        self.assertEqual(FakeSMTP.instances[0].sent[0]["To"], "donor@example.com")
        self.assertIn(
            "has been confirmed", FakeSMTP.instances[0].sent[0].get_content()
        )


if __name__ == "__main__":
    unittest.main()
