"""Input validation helpers shared by public and admin routes."""

import re
from datetime import datetime

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

DONATION_PURPOSES = [
    "General Support",
    "Education",
    "Health",
    "Community Support",
    "Other",
]

PAYMENT_METHODS = ["Mobile Money", "Bank Transfer", "Cash", "Paystack"]

PROJECT_STATUSES = ["Active", "Completed", "Upcoming"]

VOLUNTEER_AVAILABILITY = ["Weekdays", "Weekends", "Both", "Occasionally"]


def clean_text(value, max_length=None):
    """Strip whitespace and optionally cap length."""
    if value is None:
        return ""
    text = str(value).strip()
    if max_length is not None:
        text = text[:max_length]
    return text


def is_valid_email(email):
    if not email:
        return False
    if len(email) > 254:
        return False
    return bool(EMAIL_RE.fullmatch(email))


def parse_non_negative_int(raw, field="Value", maximum=1_000_000_000):
    """Parse an optional non-negative integer. Returns (value, error)."""
    if raw is None or str(raw).strip() == "":
        return 0, None
    text = str(raw).strip()
    try:
        value = int(text)
    except ValueError:
        return None, f"{field} must be a whole number."
    if value < 0:
        return None, f"{field} cannot be negative."
    if value > maximum:
        return None, f"{field} is too large."
    return value, None


def parse_iso_date(raw, field="Date"):
    """Validate a YYYY-MM-DD date. Returns (date_text, error)."""
    text = clean_text(raw)
    if not text:
        return None, f"{field} is required."
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return None, f"{field} must be a valid date (YYYY-MM-DD)."
    return text, None


def is_valid_choice(value, choices):
    return value in choices
