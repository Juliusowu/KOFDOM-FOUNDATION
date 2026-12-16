import hashlib
import hmac
import io
import json
import os
import re
import unittest
import urllib.error
import urllib.parse
from types import SimpleNamespace
from unittest.mock import patch

from helpers import AppTestCase

from kofdom import create_app, payments

TEST_SECRET = "sk_test_kofdom_secret_key_123"


def success_data(reference, amount=10000, currency="GHS", status="success", **extra):
    data = {
        "id": 4242,
        "status": status,
        "reference": reference,
        "amount": amount,
        "currency": currency,
        "paid_at": "2026-12-16T12:05:00.000Z",
        "channel": "card",
        "gateway_response": "Successful",
    }
    data.update(extra)
    return data


def json_payload(payload):
    return json.dumps(payload).encode("utf-8")


class FakeHTTPResponse:
    def __init__(self, body):
        self._body = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeUrlopen:
    """Records requests and returns queued responses/exceptions."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, request, timeout=None):
        self.calls.append((request, timeout))
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return FakeHTTPResponse(item)


class PaystackModuleTests(unittest.TestCase):
    def setUp(self):
        self.app = SimpleNamespace(
            config={
                "PAYSTACK_ENABLED": True,
                "PAYSTACK_SECRET_KEY": TEST_SECRET,
                "PAYSTACK_BASE_URL": "https://api.paystack.co",
                "PAYSTACK_CURRENCY": "GHS",
                "PAYSTACK_TIMEOUT": 7,
            }
        )

    def test_is_configured_requires_enabled_and_secret(self):
        self.assertTrue(payments.is_configured(self.app))
        self.app.config["PAYSTACK_ENABLED"] = False
        self.assertFalse(payments.is_configured(self.app))
        self.app.config.update(PAYSTACK_ENABLED=True, PAYSTACK_SECRET_KEY="")
        self.assertFalse(payments.is_configured(self.app))

    def test_initialize_transaction_sends_expected_request(self):
        fake = FakeUrlopen(
            {"status": True, "data": {"authorization_url": "https://checkout.paystack.com/abc"}}
        )
        with patch("kofdom.payments.urllib.request.urlopen", fake):
            data = payments.initialize_transaction(
                self.app,
                email="donor@example.com",
                amount_pesewas=150050,
                reference="KFD-20261216120000-ABCD",
                callback_url="https://example.org/payments/paystack/callback",
                metadata={"donation_reference": "KFD-20261216120000-ABCD"},
            )
        self.assertEqual(data["authorization_url"], "https://checkout.paystack.com/abc")
        request, timeout = fake.calls[0]
        self.assertEqual(timeout, 7)
        self.assertEqual(request.full_url, "https://api.paystack.co/transaction/initialize")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Authorization"), f"Bearer {TEST_SECRET}")
        self.assertEqual(request.get_header("Content-type"), "application/json")
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["email"], "donor@example.com")
        self.assertEqual(payload["amount"], 150050)
        self.assertEqual(payload["currency"], "GHS")
        self.assertEqual(payload["reference"], "KFD-20261216120000-ABCD")
        self.assertEqual(
            payload["callback_url"], "https://example.org/payments/paystack/callback"
        )
        self.assertEqual(
            payload["metadata"], {"donation_reference": "KFD-20261216120000-ABCD"}
        )

    def test_verify_transaction_quotes_reference_and_uses_get(self):
        fake = FakeUrlopen({"status": True, "data": {"status": "success"}})
        with patch("kofdom.payments.urllib.request.urlopen", fake):
            payments.verify_transaction(self.app, "KFD-1/abc x")
        request, _ = fake.calls[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(
            request.full_url,
            "https://api.paystack.co/transaction/verify/KFD-1%2Fabc%20x",
        )
        self.assertIsNone(request.data)

    def test_http_error_message_is_surfaced(self):
        error = urllib.error.HTTPError(
            "https://api.paystack.co/transaction/initialize",
            400,
            "Bad Request",
            {},
            io.BytesIO(json_payload({"status": False, "message": "Invalid amount"})),
        )
        fake = FakeUrlopen(error)
        try:
            with patch("kofdom.payments.urllib.request.urlopen", fake):
                with self.assertRaises(payments.PaystackError) as caught:
                    payments.initialize_transaction(
                        self.app,
                        email="a@example.com",
                        amount_pesewas=100,
                        reference="REF",
                        callback_url="https://example.org/cb",
                    )
        finally:
            error.close()
        self.assertIn("Invalid amount", str(caught.exception))

    def test_network_error_raises_friendly_error(self):
        fake = FakeUrlopen(urllib.error.URLError("dns failure"))
        with patch("kofdom.payments.urllib.request.urlopen", fake):
            with self.assertRaises(payments.PaystackError) as caught:
                payments.verify_transaction(self.app, "REF")
        self.assertIn("Could not reach Paystack", str(caught.exception))
        self.assertNotIn("dns failure", str(caught.exception))

    def test_status_false_response_raises(self):
        fake = FakeUrlopen({"status": False, "message": "Duplicate transaction reference"})
        with patch("kofdom.payments.urllib.request.urlopen", fake):
            with self.assertRaises(payments.PaystackError) as caught:
                payments.initialize_transaction(
                    self.app,
                    email="a@example.com",
                    amount_pesewas=100,
                    reference="REF",
                    callback_url="https://example.org/cb",
                )
        self.assertIn("Duplicate transaction reference", str(caught.exception))

    def test_invalid_json_raises(self):
        fake = FakeUrlopen(b"<html>oops</html>")
        with patch("kofdom.payments.urllib.request.urlopen", fake):
            with self.assertRaises(payments.PaystackError):
                payments.verify_transaction(self.app, "REF")

    def test_non_dict_body_or_data_is_rejected_safely(self):
        for body in (
            b"[]",
            b'"text"',
            {"status": True, "data": ["unexpected"]},
        ):
            fake = FakeUrlopen(body)
            with patch("kofdom.payments.urllib.request.urlopen", fake):
                if isinstance(body, dict):
                    self.assertEqual(
                        payments.verify_transaction(self.app, "REF"), {}
                    )
                else:
                    with self.assertRaises(payments.PaystackError):
                        payments.verify_transaction(self.app, "REF")

    def test_http_protocol_exception_is_wrapped(self):
        import http.client

        fake = FakeUrlopen(http.client.BadStatusLine("oops"))
        with patch("kofdom.payments.urllib.request.urlopen", fake):
            with self.assertRaises(payments.PaystackError) as caught:
                payments.verify_transaction(self.app, "REF")
        self.assertIn("Could not reach Paystack", str(caught.exception))

    def test_webhook_signature_validation(self):
        body = b'{"event": "charge.success", "data": {"reference": "KFD-1"}}'
        signature = hmac.new(
            TEST_SECRET.encode("utf-8"), body, hashlib.sha512
        ).hexdigest()
        self.assertTrue(payments.verify_webhook_signature(self.app, body, signature))
        self.assertTrue(
            payments.verify_webhook_signature(self.app, body, signature.upper())
        )
        self.assertTrue(
            payments.verify_webhook_signature(self.app, body, f"  {signature}  ")
        )
        self.assertFalse(payments.verify_webhook_signature(self.app, body + b" ", signature))
        self.assertFalse(payments.verify_webhook_signature(self.app, body, "0" * 128))
        self.assertFalse(payments.verify_webhook_signature(self.app, body, ""))
        self.assertFalse(payments.verify_webhook_signature(self.app, body, None))
        self.app.config["PAYSTACK_SECRET_KEY"] = ""
        self.assertFalse(payments.verify_webhook_signature(self.app, body, signature))

    def test_gateway_snapshot_is_small_json(self):
        snapshot = payments.gateway_snapshot(success_data("KFD-1"))
        parsed = json.loads(snapshot)
        self.assertEqual(parsed["reference"], "KFD-1")
        self.assertEqual(parsed["status"], "success")
        self.assertEqual(parsed["amount"], 10000)
        self.assertNotIn("authorization_url", parsed)
        huge = success_data("KFD-2", gateway_response="x" * 10000)
        self.assertLessEqual(len(payments.gateway_snapshot(huge)), 4000)


class PaystackFlowTestCase(AppTestCase):
    def setUp(self):
        super().setUp()
        self.enable_paystack()

    def enable_paystack(self, **overrides):
        config = {
            "PAYSTACK_ENABLED": True,
            "PAYSTACK_SECRET_KEY": TEST_SECRET,
            "PAYSTACK_PUBLIC_KEY": "pk_test_public_key",
            "PAYSTACK_BASE_URL": "https://api.paystack.co",
            "PAYSTACK_CURRENCY": "GHS",
            "PAYSTACK_TIMEOUT": 5,
            "PAYSTACK_CALLBACK_URL": "",
        }
        config.update(overrides)
        self.app.config.update(config)

    def paystack_form(self, **overrides):
        data = self.valid_donation(
            payment_method="Paystack", email="ama@example.com"
        )
        data.update(overrides)
        return data

    def make_paystack_donation(self, **overrides):
        data = {
            "donor_name": "Ama Mensah",
            "phone": "0244000000",
            "email": "ama@example.com",
            "amount_pesewas": 10000,
            "purpose": "Education",
            "payment_method": "Paystack",
            "reference": "KFD-20261216120000-ABCD",
            "status": "Pending",
            "created_at": "2026-12-16 12:00:00",
        }
        data.update(overrides)
        self.insert_donation(**data)
        return data

    def reference_from_location(self, location):
        parsed = urllib.parse.urlparse(location)
        return urllib.parse.parse_qs(parsed.query)["ref"][0]

    # -- Donation page / form ------------------------------------------------

    def test_donate_page_offers_paystack_when_configured(self):
        body = self.client.get("/donate").get_data(as_text=True)
        self.assertIn("Pay Online with Paystack", body)
        self.assertIn('value="Paystack"', body)
        self.assertIn("Paystack (card / mobile money online)", body)
        self.assertNotIn(TEST_SECRET, body)
        self.assertNotIn("pk_test_public_key", body)

    def test_donate_page_hides_paystack_when_disabled(self):
        self.enable_paystack(PAYSTACK_ENABLED=False)
        body = self.client.get("/donate").get_data(as_text=True)
        self.assertNotIn("Pay Online with Paystack", body)
        self.assertNotIn('value="Paystack"', body)
        self.assertIn('value="Mobile Money"', body)

    def test_donate_page_hides_paystack_without_secret_key(self):
        self.enable_paystack(PAYSTACK_SECRET_KEY="")
        body = self.client.get("/donate").get_data(as_text=True)
        self.assertNotIn('value="Paystack"', body)

    def test_paystack_rejected_when_disabled(self):
        self.enable_paystack(PAYSTACK_ENABLED=False)
        response = self.post("/donate", self.paystack_form(), follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "Online payment is not available right now",
            response.get_data(as_text=True),
        )
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM donations"), 0)

    def test_paystack_requires_email(self):
        response = self.post(
            "/donate", self.paystack_form(email=""), follow_redirects=True
        )
        self.assertIn(
            "An email address is required for online payments",
            response.get_data(as_text=True),
        )
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM donations"), 0)

    def test_paystack_rejects_invalid_email(self):
        response = self.post(
            "/donate", self.paystack_form(email="not-an-email"), follow_redirects=True
        )
        self.assertIn("valid email address", response.get_data(as_text=True))
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM donations"), 0)

    def test_paystack_initialize_redirects_to_checkout(self):
        captured = {}

        def fake_initialize(app, email, amount_pesewas, reference, callback_url, metadata=None):
            captured.update(
                email=email,
                amount=amount_pesewas,
                reference=reference,
                callback_url=callback_url,
                metadata=metadata,
            )
            return {
                "authorization_url": "https://checkout.paystack.com/unit-test",
                "access_code": "acc_test",
                "reference": reference,
            }

        with patch(
            "kofdom.payments.initialize_transaction", side_effect=fake_initialize
        ):
            response = self.post(
                "/donate",
                self.paystack_form(amount="100", project_id=""),
            )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response.headers["Location"], "https://checkout.paystack.com/unit-test"
        )

        row = self.query("SELECT * FROM donations")[0]
        self.assertEqual(row["status"], "Pending")
        self.assertEqual(row["payment_method"], "Paystack")
        self.assertEqual(row["amount_pesewas"], 10000)
        self.assertEqual(row["paystack_status"], "initialized")
        self.assertEqual(row["paystack_reference"], row["reference"])
        self.assertIn(row["reference"], row["gateway_response"])

        self.assertEqual(captured["email"], "ama@example.com")
        self.assertEqual(captured["amount"], 10000)
        self.assertEqual(captured["reference"], row["reference"])
        self.assertTrue(
            captured["callback_url"].endswith("/payments/paystack/callback")
        )
        self.assertTrue(captured["callback_url"].startswith("http"))
        self.assertEqual(captured["metadata"]["donation_reference"], row["reference"])

    def test_callback_url_configuration_override_is_used(self):
        captured = {}

        def fake_initialize(app, email, amount_pesewas, reference, callback_url, metadata=None):
            captured["callback_url"] = callback_url
            return {
                "authorization_url": "https://checkout.paystack.com/override",
                "reference": reference,
            }

        self.enable_paystack(
            PAYSTACK_CALLBACK_URL="https://kofdomfoundation.org/payments/paystack/callback"
        )
        with patch(
            "kofdom.payments.initialize_transaction", side_effect=fake_initialize
        ):
            response = self.post("/donate", self.paystack_form())
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            captured["callback_url"],
            "https://kofdomfoundation.org/payments/paystack/callback",
        )

    def test_initialize_error_keeps_pledge_and_shows_manual_fallback(self):
        with patch(
            "kofdom.payments.initialize_transaction",
            side_effect=payments.PaystackError("Merchant is unavailable."),
        ):
            response = self.post("/donate", self.paystack_form())
        self.assertEqual(response.status_code, 302)
        location = response.headers["Location"]
        self.assertIn("/donate?", location)
        ref = self.reference_from_location(location)

        row = self.query("SELECT * FROM donations WHERE reference = ?", (ref,))[0]
        self.assertEqual(row["status"], "Pending")
        self.assertEqual(row["paystack_status"], "error")
        self.assertIsNone(row["paystack_reference"])

        receipt = self.client.get(location).get_data(as_text=True)
        self.assertIn("Online payment could not be started", receipt)
        self.assertIn("Merchant is unavailable.", receipt)
        self.assertIn(self.app.config["MOMO_NUMBER"], receipt)
        self.assertIn("Pay now with Paystack", receipt)

    def test_non_https_checkout_url_is_not_followed(self):
        for bad_url in (
            "http://checkout.paystack.com/insecure",
            "javascript:alert(1)",
            "//evil.example/checkout",
            "",
            None,
        ):
            with patch(
                "kofdom.payments.initialize_transaction",
                return_value={"authorization_url": bad_url, "reference": "x"},
            ):
                response = self.post("/donate", self.paystack_form())
            self.assertEqual(response.status_code, 302, bad_url)
            self.assertIn("/donate?", response.headers["Location"], bad_url)
            self.assertNotIn("evil.example", response.headers["Location"])

    def test_full_flow_through_http_layer(self):
        server = FakeUrlopen()

        def fake_urlopen(request, timeout=None):
            server.calls.append((request, timeout))
            if request.full_url.endswith("/transaction/initialize"):
                payload = json.loads(request.data.decode("utf-8"))
                return FakeHTTPResponse(
                    {
                        "status": True,
                        "data": {
                            "authorization_url": "https://checkout.paystack.com/full",
                            "access_code": "acc_full",
                            "reference": payload["reference"],
                        },
                    }
                )
            if "/transaction/verify/" in request.full_url:
                ref = urllib.parse.unquote(request.full_url.rsplit("/", 1)[1])
                return FakeHTTPResponse(
                    {
                        "status": True,
                        "data": success_data(
                            ref, amount=12500, gateway_response="Approved"
                        ),
                    }
                )
            raise AssertionError("Unexpected Paystack URL " + request.full_url)

        project_id = self.scalar("SELECT id FROM projects ORDER BY id LIMIT 1")
        with patch("kofdom.payments.urllib.request.urlopen", fake_urlopen):
            response = self.post(
                "/donate",
                self.paystack_form(amount="125", project_id=str(project_id)),
            )
            self.assertEqual(response.status_code, 302)
            self.assertEqual(
                response.headers["Location"], "https://checkout.paystack.com/full"
            )
            ref = self.scalar("SELECT reference FROM donations")

            callback = self.client.get(
                "/payments/paystack/callback",
                query_string={"reference": ref, "trxref": ref},
            )
            self.assertEqual(callback.status_code, 302)
            self.assertIn("paid=1", callback.headers["Location"])

        self.assertEqual(len(server.calls), 2)
        init_request, timeout = server.calls[0]
        self.assertEqual(timeout, 5)
        self.assertEqual(init_request.get_header("Authorization"), f"Bearer {TEST_SECRET}")
        init_payload = json.loads(init_request.data.decode("utf-8"))
        self.assertEqual(init_payload["amount"], 12500)
        self.assertEqual(init_payload["currency"], "GHS")
        self.assertEqual(init_payload["email"], "ama@example.com")
        self.assertEqual(init_payload["reference"], ref)

        verify_request, _ = server.calls[1]
        self.assertEqual(verify_request.get_method(), "GET")
        self.assertEqual(
            verify_request.full_url,
            f"https://api.paystack.co/transaction/verify/{ref}",
        )
        self.assertEqual(
            verify_request.get_header("Authorization"), f"Bearer {TEST_SECRET}"
        )

        row = self.query("SELECT * FROM donations")[0]
        self.assertEqual(row["status"], "Confirmed")
        self.assertEqual(row["paystack_status"], "success")
        self.assertEqual(row["paystack_paid_at"], "2026-12-16T12:05:00.000Z")
        self.assertIn("Approved", row["gateway_response"])

        receipt = self.client.get(callback.headers["Location"]).get_data(as_text=True)
        self.assertIn("Payment received", receipt)
        self.assertIn("Confirmed", receipt)
        self.assertIn("GHS 125.00", receipt)

        self.assertIn("GHS 125.00", self.client.get("/").get_data(as_text=True))
        self.assertIn(
            "GHS 125.00", self.client.get("/projects").get_data(as_text=True)
        )

    # -- Callback verification ----------------------------------------------

    def test_callback_success_confirms_donation_and_credits_project(self):
        project_id = self.scalar("SELECT id FROM projects ORDER BY id LIMIT 1")
        ref = "KFD-20261216120000-ABCD"
        self.make_paystack_donation(
            reference=ref,
            paystack_reference=ref,
            paystack_status="initialized",
            project_id=project_id,
        )
        with patch(
            "kofdom.payments.verify_transaction",
            return_value=success_data(ref),
        ) as verify, patch("kofdom.public.send_email") as send:
            response = self.client.get(
                "/payments/paystack/callback", query_string={"reference": ref}
            )
        self.assertEqual(response.status_code, 302)
        self.assertIn(f"ref={ref}", response.headers["Location"])
        self.assertIn("paid=1", response.headers["Location"])
        verify.assert_called_once()
        self.assertEqual(verify.call_args.args[1], ref)

        row = self.query("SELECT * FROM donations WHERE reference = ?", (ref,))[0]
        self.assertEqual(row["status"], "Confirmed")
        self.assertEqual(row["paystack_status"], "success")
        self.assertEqual(row["paystack_paid_at"], "2026-12-16T12:05:00.000Z")
        self.assertIn("Successful", row["gateway_response"])

        send.assert_called_once()
        email_args = send.call_args.args
        self.assertEqual(email_args[1], "ama@example.com")
        self.assertIn(ref, email_args[2])
        self.assertIn("GHS 100.00", email_args[3])

        receipt = self.client.get(response.headers["Location"]).get_data(as_text=True)
        self.assertIn("Payment received", receipt)
        self.assertIn("Confirmed", receipt)
        self.assertIn("GHS 100.00", self.client.get("/").get_data(as_text=True))
        self.assertIn(
            "GHS 100.00", self.client.get("/projects").get_data(as_text=True)
        )

    def test_callback_accepts_trxref_parameter(self):
        ref = "KFD-20261216120000-7A11"
        self.make_paystack_donation(reference=ref, paystack_reference=ref)
        with patch(
            "kofdom.payments.verify_transaction",
            return_value=success_data(ref),
        ):
            response = self.client.get(
                "/payments/paystack/callback", query_string={"trxref": ref}
            )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.scalar("SELECT status FROM donations WHERE reference = ?", (ref,)),
            "Confirmed",
        )

    def test_callback_finds_donation_by_paystack_reference(self):
        base_ref = "KFD-20261216120000-BA5E"
        gateway_ref = base_ref + "-A1B2"
        self.make_paystack_donation(
            reference=base_ref, paystack_reference=gateway_ref
        )
        with patch(
            "kofdom.payments.verify_transaction",
            return_value=success_data(gateway_ref),
        ) as verify:
            response = self.client.get(
                "/payments/paystack/callback",
                query_string={"reference": gateway_ref},
            )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(verify.call_args.args[1], gateway_ref)
        self.assertIn(f"ref={base_ref}", response.headers["Location"])
        self.assertEqual(
            self.scalar("SELECT status FROM donations WHERE reference = ?", (base_ref,)),
            "Confirmed",
        )

    def test_callback_amount_mismatch_does_not_confirm(self):
        ref = "KFD-20261216120000-A15C"
        self.make_paystack_donation(reference=ref, paystack_reference=ref)
        with patch(
            "kofdom.payments.verify_transaction",
            return_value=success_data(ref, amount=9999),
        ):
            response = self.client.get(
                "/payments/paystack/callback", query_string={"reference": ref}
            )
        self.assertEqual(response.status_code, 302)
        row = self.query("SELECT * FROM donations WHERE reference = ?", (ref,))[0]
        self.assertEqual(row["status"], "Pending")
        self.assertEqual(row["paystack_status"], "amount_mismatch")
        self.assertIsNone(row["paystack_paid_at"])
        body = self.client.get(response.headers["Location"]).get_data(as_text=True)
        self.assertIn("did not match", body)

    def test_callback_currency_mismatch_does_not_confirm(self):
        ref = "KFD-20261216120000-C0DE"
        self.make_paystack_donation(reference=ref, paystack_reference=ref)
        with patch(
            "kofdom.payments.verify_transaction",
            return_value=success_data(ref, currency="USD"),
        ):
            response = self.client.get(
                "/payments/paystack/callback", query_string={"reference": ref}
            )
        row = self.query("SELECT * FROM donations WHERE reference = ?", (ref,))[0]
        self.assertEqual(row["status"], "Pending")
        self.assertEqual(row["paystack_status"], "amount_mismatch")
        self.assertEqual(response.status_code, 302)

    def test_callback_failed_status_does_not_confirm(self):
        ref = "KFD-20261216120000-FA11"
        self.make_paystack_donation(reference=ref, paystack_reference=ref)
        with patch(
            "kofdom.payments.verify_transaction",
            return_value=success_data(ref, status="failed"),
        ):
            response = self.client.get(
                "/payments/paystack/callback", query_string={"reference": ref}
            )
        row = self.query("SELECT * FROM donations WHERE reference = ?", (ref,))[0]
        self.assertEqual(row["status"], "Pending")
        self.assertEqual(row["paystack_status"], "failed")
        body = self.client.get(response.headers["Location"]).get_data(as_text=True)
        self.assertIn("was not completed", body)
        self.assertNotIn("Payment received", body)

    def test_callback_verification_error_keeps_donation_pending(self):
        ref = "KFD-20261216120000-E001"
        self.make_paystack_donation(reference=ref, paystack_reference=ref)
        with patch(
            "kofdom.payments.verify_transaction",
            side_effect=payments.PaystackError("network down"),
        ):
            response = self.client.get(
                "/payments/paystack/callback", query_string={"reference": ref}
            )
        row = self.query("SELECT * FROM donations WHERE reference = ?", (ref,))[0]
        self.assertEqual(row["status"], "Pending")
        self.assertEqual(row["paystack_status"], "verification_failed")
        body = self.client.get(response.headers["Location"]).get_data(as_text=True)
        self.assertIn("could not verify", body)

    def test_callback_is_idempotent_for_confirmed_donations(self):
        ref = "KFD-20261216120000-A1EA"
        self.make_paystack_donation(
            reference=ref,
            paystack_reference=ref,
            status="Confirmed",
            paystack_status="success",
            paystack_paid_at="2026-12-16T12:05:00.000Z",
        )
        with patch(
            "kofdom.payments.verify_transaction",
            return_value=success_data(ref),
        ), patch("kofdom.public.send_email") as send:
            response = self.client.get(
                "/payments/paystack/callback", query_string={"reference": ref}
            )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.scalar("SELECT status FROM donations WHERE reference = ?", (ref,)),
            "Confirmed",
        )
        send.assert_not_called()
        body = self.client.get(response.headers["Location"]).get_data(as_text=True)
        self.assertIn("already confirmed", body)

    def test_callback_ignores_non_paystack_donations(self):
        ref = "KFD-20261216120000-A0A1"
        self.make_paystack_donation(
            reference=ref,
            payment_method="Mobile Money",
            paystack_reference=None,
        )
        with patch(
            "kofdom.payments.verify_transaction",
            return_value=success_data(ref),
        ), patch("kofdom.public.send_email") as send:
            response = self.client.get(
                "/payments/paystack/callback", query_string={"reference": ref}
            )
        self.assertEqual(response.status_code, 302)
        row = self.query("SELECT * FROM donations WHERE reference = ?", (ref,))[0]
        self.assertEqual(row["status"], "Pending")
        send.assert_not_called()
        body = self.client.get(response.headers["Location"]).get_data(as_text=True)
        self.assertIn("could not apply", body)

    def test_callback_unknown_or_missing_reference(self):
        with patch("kofdom.payments.verify_transaction") as verify:
            missing = self.client.get("/payments/paystack/callback")
            self.assertEqual(missing.status_code, 302)
            self.assertTrue(missing.headers["Location"].endswith("/donate"))

            unknown = self.client.get(
                "/payments/paystack/callback",
                query_string={"reference": "KFD-20261216120000-NOPE"},
            )
            self.assertEqual(unknown.status_code, 302)
            self.assertTrue(unknown.headers["Location"].endswith("/donate"))
            verify.assert_not_called()

    # -- Webhooks ------------------------------------------------------------

    def sign(self, body, secret=TEST_SECRET):
        return hmac.new(secret.encode("utf-8"), body, hashlib.sha512).hexdigest()

    def post_webhook(self, payload, signature=None, raw=None, secret=TEST_SECRET):
        body = raw if raw is not None else json_payload(payload)
        headers = {}
        if signature != "omit":
            headers["x-paystack-signature"] = (
                self.sign(body, secret) if signature is None else signature
            )
        return self.client.post(
            "/payments/paystack/webhook",
            data=body,
            content_type="application/json",
            headers=headers,
        )

    def test_webhook_charge_success_confirms_without_csrf(self):
        ref = "KFD-20261216120000-F00D"
        project_id = self.scalar("SELECT id FROM projects ORDER BY id LIMIT 1")
        self.make_paystack_donation(
            reference=ref,
            paystack_reference=ref,
            paystack_status="initialized",
            project_id=project_id,
        )
        payload = {
            "event": "charge.success",
            "data": success_data(ref, gateway_response="Webhook Approved"),
        }
        with patch("kofdom.public.send_email") as send:
            response = self.post_webhook(payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "ok"})
        row = self.query("SELECT * FROM donations WHERE reference = ?", (ref,))[0]
        self.assertEqual(row["status"], "Confirmed")
        self.assertEqual(row["paystack_status"], "success")
        self.assertIn("Webhook Approved", row["gateway_response"])
        send.assert_called_once()
        self.assertIn("GHS 100.00", self.client.get("/projects").get_data(as_text=True))

    def test_webhook_is_idempotent_and_sends_one_email(self):
        ref = "KFD-20261216120000-F00E"
        self.make_paystack_donation(reference=ref, paystack_reference=ref)
        payload = {"event": "charge.success", "data": success_data(ref)}
        with patch("kofdom.public.send_email") as send:
            first = self.post_webhook(payload)
            second = self.post_webhook(payload)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(send.call_count, 1)
        self.assertEqual(
            self.scalar("SELECT status FROM donations WHERE reference = ?", (ref,)),
            "Confirmed",
        )

    def test_webhook_rejects_invalid_signature(self):
        ref = "KFD-20261216120000-BAD5"
        self.make_paystack_donation(reference=ref, paystack_reference=ref)
        payload = {"event": "charge.success", "data": success_data(ref)}
        response = self.post_webhook(payload, signature="deadbeef")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.get_json(), {"status": "invalid signature"})
        self.assertEqual(
            self.scalar("SELECT status FROM donations WHERE reference = ?", (ref,)),
            "Pending",
        )

    def test_webhook_rejects_missing_signature(self):
        ref = "KFD-20261216120000-0516"
        self.make_paystack_donation(reference=ref, paystack_reference=ref)
        payload = {"event": "charge.success", "data": success_data(ref)}
        response = self.post_webhook(payload, signature="omit")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(
            self.scalar("SELECT status FROM donations WHERE reference = ?", (ref,)),
            "Pending",
        )

    def test_webhook_rejects_signature_for_different_body(self):
        ref = "KFD-20261216120000-0BAD"
        self.make_paystack_donation(reference=ref, paystack_reference=ref)
        payload = {"event": "charge.success", "data": success_data(ref)}
        original = json_payload(payload)
        tampered = original + b" "
        response = self.post_webhook(
            None, raw=tampered, signature=self.sign(original)
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(
            self.scalar("SELECT status FROM donations WHERE reference = ?", (ref,)),
            "Pending",
        )

    def test_webhook_with_wrong_secret_is_rejected(self):
        ref = "KFD-20261216120000-5EC2"
        self.make_paystack_donation(reference=ref, paystack_reference=ref)
        payload = {"event": "charge.success", "data": success_data(ref)}
        body = json_payload(payload)
        response = self.post_webhook(
            None, raw=body, signature=self.sign(body, secret="sk_test_other")
        )
        self.assertEqual(response.status_code, 401)

    def test_webhook_invalid_json_returns_400_when_signed(self):
        body = b"not valid json"
        response = self.post_webhook(None, raw=body, signature=self.sign(body))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json(), {"status": "invalid payload"})

    def test_webhook_amount_mismatch_does_not_confirm(self):
        ref = "KFD-20261216120000-A15D"
        self.make_paystack_donation(reference=ref, paystack_reference=ref)
        payload = {
            "event": "charge.success",
            "data": success_data(ref, amount=5000),
        }
        with patch("kofdom.public.send_email") as send:
            response = self.post_webhook(payload)
        self.assertEqual(response.status_code, 200)
        row = self.query("SELECT * FROM donations WHERE reference = ?", (ref,))[0]
        self.assertEqual(row["status"], "Pending")
        self.assertEqual(row["paystack_status"], "amount_mismatch")
        send.assert_not_called()

    def test_webhook_charge_failed_marks_status_but_keeps_pending(self):
        ref = "KFD-20261216120000-FA12"
        self.make_paystack_donation(reference=ref, paystack_reference=ref)
        payload = {
            "event": "charge.failed",
            "data": success_data(ref, status="failed", gateway_response="Declined"),
        }
        response = self.post_webhook(payload)
        self.assertEqual(response.status_code, 200)
        row = self.query("SELECT * FROM donations WHERE reference = ?", (ref,))[0]
        self.assertEqual(row["status"], "Pending")
        self.assertEqual(row["paystack_status"], "failed")
        self.assertIn("Declined", row["gateway_response"])

    def test_webhook_unknown_event_and_reference_are_acknowledged(self):
        ref = "KFD-20261216120000-F0F0"
        self.make_paystack_donation(reference=ref, paystack_reference=ref)
        response = self.post_webhook(
            {"event": "transfer.success", "data": success_data(ref)}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.scalar("SELECT status FROM donations WHERE reference = ?", (ref,)),
            "Pending",
        )
        response = self.post_webhook(
            {
                "event": "charge.success",
                "data": success_data("KFD-20261216120000-MISSING"),
            }
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "ok"})

    def test_webhook_ignores_non_paystack_donations(self):
        ref = "KFD-20261216120000-A0A2"
        self.make_paystack_donation(
            reference=ref, payment_method="Mobile Money", paystack_reference=None
        )
        response = self.post_webhook(
            {"event": "charge.success", "data": success_data(ref)}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.scalar("SELECT status FROM donations WHERE reference = ?", (ref,)),
            "Pending",
        )

    # -- Pay-now retry -------------------------------------------------------

    def test_pay_now_starts_checkout_for_pending_donation(self):
        ref = "KFD-20261216120000-9A0F"
        self.make_paystack_donation(reference=ref)
        captured = {}

        def fake_initialize(app, email, amount_pesewas, reference, callback_url, metadata=None):
            captured["reference"] = reference
            return {
                "authorization_url": "https://checkout.paystack.com/retry",
                "reference": reference,
            }

        with patch(
            "kofdom.payments.initialize_transaction", side_effect=fake_initialize
        ):
            response = self.post("/donate/pay", {"reference": ref})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response.headers["Location"], "https://checkout.paystack.com/retry"
        )
        self.assertEqual(captured["reference"], ref)
        row = self.query("SELECT * FROM donations WHERE reference = ?", (ref,))[0]
        self.assertEqual(row["paystack_reference"], ref)
        self.assertEqual(row["paystack_status"], "initialized")

    def test_pay_now_retry_uses_fresh_paystack_reference(self):
        ref = "KFD-20261216120000-7E7A"
        self.make_paystack_donation(
            reference=ref, paystack_reference=ref, paystack_status="failed"
        )
        captured = {}

        def fake_initialize(app, email, amount_pesewas, reference, callback_url, metadata=None):
            captured["reference"] = reference
            return {
                "authorization_url": "https://checkout.paystack.com/retry2",
                "reference": reference,
            }

        with patch(
            "kofdom.payments.initialize_transaction", side_effect=fake_initialize
        ):
            response = self.post("/donate/pay", {"reference": ref})
        self.assertEqual(response.status_code, 302)
        self.assertRegex(captured["reference"], rf"^{re.escape(ref)}-[0-9A-F]{{4}}$")
        self.assertNotEqual(captured["reference"], ref)
        row = self.query("SELECT * FROM donations WHERE reference = ?", (ref,))[0]
        self.assertEqual(row["paystack_reference"], captured["reference"])

    def test_pay_now_requires_csrf(self):
        ref = "KFD-20261216120000-C5F0"
        self.make_paystack_donation(reference=ref)
        with patch("kofdom.payments.initialize_transaction") as init:
            response = self.client.post("/donate/pay", data={"reference": ref})
        self.assertEqual(response.status_code, 400)
        init.assert_not_called()
        self.assertIn(b"security token", response.data)

    def test_pay_now_confirmed_donation_does_not_restart_payment(self):
        ref = "KFD-20261216120000-9A1D"
        self.make_paystack_donation(reference=ref, status="Confirmed")
        with patch("kofdom.payments.initialize_transaction") as init:
            response = self.post(
                "/donate/pay", {"reference": ref}, follow_redirects=True
            )
        init.assert_not_called()
        body = response.get_data(as_text=True)
        self.assertIn("already been paid and confirmed", body)
        self.assertIn("Confirmed", body)

    def test_pay_now_rejected_and_non_paystack_donations(self):
        rejected = "KFD-20261216120000-8E1C"
        self.make_paystack_donation(reference=rejected, status="Rejected")
        manual = "KFD-20261216120000-A0A3"
        self.make_paystack_donation(reference=manual, payment_method="Mobile Money")

        with patch("kofdom.payments.initialize_transaction") as init:
            response = self.post(
                "/donate/pay", {"reference": rejected}, follow_redirects=True
            )
            self.assertIn("was rejected", response.get_data(as_text=True))
            response = self.post(
                "/donate/pay", {"reference": manual}, follow_redirects=True
            )
            self.assertIn("not set up for online payment", response.get_data(as_text=True))
            response = self.post(
                "/donate/pay", {"reference": "KFD-20261216120000-D0E0"},
                follow_redirects=True,
            )
            self.assertIn("Donation not found", response.get_data(as_text=True))
        init.assert_not_called()

    def test_pay_now_unavailable_when_disabled(self):
        ref = "KFD-20261216120000-D15A"
        self.make_paystack_donation(reference=ref)
        self.enable_paystack(PAYSTACK_ENABLED=False)
        with patch("kofdom.payments.initialize_transaction") as init:
            response = self.post(
                "/donate/pay", {"reference": ref}, follow_redirects=True
            )
        init.assert_not_called()
        self.assertIn("Online payment is not available", response.get_data(as_text=True))

    def test_pay_now_initialize_error_is_reported(self):
        ref = "KFD-20261216120000-E007"
        self.make_paystack_donation(reference=ref)
        with patch(
            "kofdom.payments.initialize_transaction",
            side_effect=payments.PaystackError("Try later"),
        ):
            response = self.post(
                "/donate/pay", {"reference": ref}, follow_redirects=True
            )
        body = response.get_data(as_text=True)
        self.assertIn("Online payment could not be started", body)
        self.assertIn("Try later", body)
        row = self.query("SELECT * FROM donations WHERE reference = ?", (ref,))[0]
        self.assertEqual(row["paystack_status"], "error")
        self.assertEqual(row["status"], "Pending")

    # -- Admin visibility, exports and reports -------------------------------

    def test_admin_donations_page_and_csv_show_paystack_details(self):
        ref = "KFD-20261216120000-AD01"
        project_id = self.scalar("SELECT id FROM projects ORDER BY id LIMIT 1")
        self.make_paystack_donation(
            reference=ref,
            paystack_reference=ref,
            paystack_status="success",
            paystack_paid_at="2026-12-16T12:05:00.000Z",
            gateway_response='{"reference":"KFD-20261216120000-AD01","status":"success"}',
            status="Confirmed",
            project_id=project_id,
        )
        self.login_ok()
        body = self.client.get("/admin/donations").get_data(as_text=True)
        self.assertIn("Paystack: success", body)
        self.assertIn("GHS 100.00", body)

        csv_response = self.client.get("/admin/export/donations.csv")
        self.assertEqual(csv_response.status_code, 200)
        csv_text = csv_response.get_data(as_text=True)
        self.assertIn("paystack_reference", csv_text)
        self.assertIn("paystack_status", csv_text)
        self.assertIn(ref, csv_text)
        self.assertIn("2026-12-16T12:05:00.000Z", csv_text)

        reports = self.client.get("/admin/reports").get_data(as_text=True)
        self.assertIn("By Payment Method", reports)
        self.assertIn("Paystack", reports)

    # -- Extra hardening -----------------------------------------------------

    def test_callback_rejects_mismatched_verified_reference(self):
        ref = "KFD-20261216120000-BEEF"
        self.make_paystack_donation(reference=ref, paystack_reference=ref)
        with patch(
            "kofdom.payments.verify_transaction",
            return_value=success_data("KFD-20261216120000-0THE"),
        ):
            response = self.client.get(
                "/payments/paystack/callback", query_string={"reference": ref}
            )
        self.assertEqual(response.status_code, 302)
        row = self.query("SELECT * FROM donations WHERE reference = ?", (ref,))[0]
        self.assertEqual(row["status"], "Pending")
        self.assertEqual(row["paystack_status"], "verification_failed")
        body = self.client.get(response.headers["Location"]).get_data(as_text=True)
        self.assertIn("could not verify", body)

    def test_webhook_charge_failed_does_not_downgrade_confirmed_donation(self):
        ref = "KFD-20261216120000-C0F1"
        self.make_paystack_donation(
            reference=ref,
            paystack_reference=ref,
            status="Confirmed",
            paystack_status="success",
        )
        response = self.post_webhook(
            {
                "event": "charge.failed",
                "data": success_data(ref, status="failed"),
            }
        )
        self.assertEqual(response.status_code, 200)
        row = self.query("SELECT * FROM donations WHERE reference = ?", (ref,))[0]
        self.assertEqual(row["status"], "Confirmed")
        self.assertEqual(row["paystack_status"], "success")

    def test_stale_confirmation_does_not_double_email(self):
        from kofdom import public
        from kofdom.db import get_db

        ref = "KFD-20261216120000-57A1"
        self.make_paystack_donation(reference=ref, paystack_reference=ref)
        with self.app.test_request_context():
            conn = get_db()
            stale_row = conn.execute(
                "SELECT * FROM donations WHERE reference = ?", (ref,)
            ).fetchone()
            # Another request (e.g. the webhook) confirms the pledge first.
            conn.execute(
                "UPDATE donations SET status = 'Confirmed', paystack_status = 'success' "
                "WHERE id = ?",
                (stale_row["id"],),
            )
            conn.commit()
            with patch("kofdom.public.send_email") as send:
                result = public._apply_paystack_payment(
                    stale_row, success_data(ref)
                )
        self.assertEqual(result, "already")
        send.assert_not_called()
        row = self.query("SELECT * FROM donations WHERE reference = ?", (ref,))[0]
        self.assertEqual(row["status"], "Confirmed")
        self.assertEqual(row["paystack_status"], "success")


class PaystackEnvironmentConfigTests(AppTestCase):
    def test_secret_key_enables_paystack_by_default(self):
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("PAYSTACK_")
        }
        env.update(
            {
                "PAYSTACK_SECRET_KEY": TEST_SECRET,
                "PAYSTACK_PUBLIC_KEY": "pk_test_env",
                "DATABASE": os.path.join(self.tmpdir, "env.db"),
            }
        )
        with patch.dict(os.environ, env, clear=True):
            app = create_app({"TESTING": True, "SECRET_KEY": "k"})
        self.assertTrue(app.config["PAYSTACK_ENABLED"])
        self.assertEqual(app.config["PAYSTACK_SECRET_KEY"], TEST_SECRET)
        self.assertTrue(payments.is_configured(app))

    def test_explicit_disable_overrides_secret_key(self):
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("PAYSTACK_")
        }
        env.update(
            {
                "PAYSTACK_SECRET_KEY": TEST_SECRET,
                "PAYSTACK_ENABLED": "0",
                "DATABASE": os.path.join(self.tmpdir, "env-off.db"),
            }
        )
        with patch.dict(os.environ, env, clear=True):
            app = create_app({"TESTING": True, "SECRET_KEY": "k"})
        self.assertFalse(app.config["PAYSTACK_ENABLED"])
        self.assertFalse(payments.is_configured(app))

    def test_enabled_without_secret_key_is_not_configured(self):
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("PAYSTACK_")
        }
        env.update(
            {
                "PAYSTACK_ENABLED": "1",
                "DATABASE": os.path.join(self.tmpdir, "env-nokey.db"),
            }
        )
        with patch.dict(os.environ, env, clear=True):
            app = create_app({"TESTING": True, "SECRET_KEY": "k"})
        self.assertFalse(payments.is_configured(app))


if __name__ == "__main__":
    unittest.main()
