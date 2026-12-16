"""Money helpers.

All amounts are stored in the database as integer pesewas (1 GHS = 100 pesewas)
to avoid floating point rounding errors.
"""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

MAX_AMOUNT_PESEWAS = 1_000_000_000 * 100  # GHS 1 billion


def parse_amount_to_pesewas(raw):
    """Parse a user supplied GHS amount.

    Returns ``(pesewas, error)`` where exactly one of the two is ``None``.
    Rejects non-finite values (nan/inf), non-numeric text, zero and negatives.
    """
    if raw is None:
        return None, "Amount is required."

    text = str(raw).strip()
    if not text:
        return None, "Amount is required."

    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError):
        return None, "Please enter a valid amount."

    if not value.is_finite():
        return None, "Please enter a valid amount."

    if value <= 0:
        return None, "Amount must be greater than zero."

    if value > Decimal(MAX_AMOUNT_PESEWAS) / 100:
        return None, "Amount is too large."

    pesewas = int((value * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))

    if pesewas <= 0:
        return None, "Amount must be at least GHS 0.01."

    return pesewas, None


def parse_non_negative_pesewas(raw, field="Amount"):
    """Parse an optional non-negative GHS amount (used for project targets)."""
    if raw is None or str(raw).strip() == "":
        return 0, None

    try:
        value = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError):
        return None, f"{field} must be a valid amount."

    if not value.is_finite():
        return None, f"{field} must be a valid amount."

    if value < 0:
        return None, f"{field} cannot be negative."

    if value > Decimal(MAX_AMOUNT_PESEWAS) / 100:
        return None, f"{field} is too large."

    pesewas = int((value * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return pesewas, None


def format_pesewas(pesewas):
    """Format integer pesewas as a GHS figure, e.g. 500000 -> '5,000.00'."""
    if pesewas is None:
        return "0.00"
    try:
        pesewas = int(pesewas)
    except (TypeError, ValueError):
        return "0.00"

    sign = "-" if pesewas < 0 else ""
    pesewas = abs(pesewas)
    return f"{sign}{pesewas // 100:,}.{pesewas % 100:02d}"
