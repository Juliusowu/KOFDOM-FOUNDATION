"""Paystack payment integration.

The hosted checkout flow is used:

1. Create a Pending donation and call ``/transaction/initialize``.
2. Redirect the donor to Paystack's ``authorization_url``.
3. Paystack redirects back to ``/payments/paystack/callback`` where the
   transaction is verified with ``/transaction/verify/<reference>``.
4. Paystack also sends a signed ``charge.success`` webhook as a backstop.

Configuration is environment based (see README / .env.example). When
``PAYSTACK_SECRET_KEY`` is missing the integration is disabled and the site
falls back to manual Mobile Money / bank transfer instructions.
"""

import hashlib
import hmac
import http.client
import json
import urllib.error
import urllib.parse
import urllib.request

PAYSTACK_METHOD = "Paystack"


class PaystackError(Exception):
    """Raised when Paystack cannot be reached or rejects a request."""


def is_configured(app):
    return bool(
        app.config.get("PAYSTACK_ENABLED")
        and app.config.get("PAYSTACK_SECRET_KEY")
    )


def _request(app, method, path, payload=None):
    secret = app.config.get("PAYSTACK_SECRET_KEY")
    if not secret:
        raise PaystackError("Paystack is not configured.")

    base_url = (app.config.get("PAYSTACK_BASE_URL") or "https://api.paystack.co").rstrip("/")
    url = base_url + path
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")

    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {secret}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )

    try:
        with urllib.request.urlopen(
            request, timeout=app.config.get("PAYSTACK_TIMEOUT", 15)
        ) as response:
            body = json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode("utf-8") or "{}")
        except (ValueError, OSError):
            body = {}
        message = body.get("message") or f"Paystack request failed ({exc.code})."
        raise PaystackError(message) from exc
    except (
        urllib.error.URLError,
        http.client.HTTPException,
        TimeoutError,
        OSError,
    ) as exc:
        raise PaystackError(
            "Could not reach Paystack. Please try again or use the manual payment instructions."
        ) from exc
    except ValueError as exc:
        raise PaystackError("Paystack returned an invalid response.") from exc

    if not isinstance(body, dict):
        raise PaystackError("Paystack returned an invalid response.")
    if not body.get("status"):
        raise PaystackError(body.get("message") or "Paystack request failed.")
    data = body.get("data")
    return data if isinstance(data, dict) else {}


def initialize_transaction(
    app, email, amount_pesewas, reference, callback_url, metadata=None
):
    """Create a Paystack transaction and return its data (authorization_url etc.)."""
    payload = {
        "email": email,
        "amount": int(amount_pesewas),
        "currency": app.config.get("PAYSTACK_CURRENCY", "GHS"),
        "reference": reference,
        "callback_url": callback_url,
    }
    if metadata:
        payload["metadata"] = metadata
    return _request(app, "POST", "/transaction/initialize", payload)


def verify_transaction(app, reference):
    """Verify a transaction by its reference."""
    encoded = urllib.parse.quote(str(reference), safe="")
    return _request(app, "GET", f"/transaction/verify/{encoded}")


def verify_webhook_signature(app, raw_body, signature):
    """Validate the ``x-paystack-signature`` HMAC-SHA512 header."""
    secret = app.config.get("PAYSTACK_SECRET_KEY") or ""
    signature = (signature or "").strip().lower()
    if not secret or not signature:
        return False
    expected = hmac.new(
        secret.encode("utf-8"), raw_body, hashlib.sha512
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


def gateway_snapshot(data):
    """Return a small JSON string safe to store on the donation row."""
    keys = (
        "id",
        "reference",
        "status",
        "amount",
        "currency",
        "gateway_response",
        "channel",
        "paid_at",
        "created_at",
    )
    snapshot = {key: data.get(key) for key in keys if data.get(key) is not None}
    return json.dumps(snapshot, separators=(",", ":"))[:4000]
