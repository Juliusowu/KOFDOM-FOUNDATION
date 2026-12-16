"""Public facing routes."""

import re
import secrets
import sqlite3
from datetime import date, datetime
from urllib.parse import urlparse

from flask import (
    Blueprint,
    Response,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from . import payments
from .db import fetch_projects_with_totals, get_db
from .mail import send_email
from .money import format_pesewas, parse_amount_to_pesewas
from .validation import (
    DONATION_PURPOSES,
    PAYMENT_METHODS,
    VOLUNTEER_AVAILABILITY,
    clean_text,
    is_valid_choice,
    is_valid_email,
)

bp = Blueprint("public", __name__)

REFERENCE_RE = re.compile(r"^KFD-\d{14}(-[0-9A-F]{4})?$")
PAYSTACK_METHOD = payments.PAYSTACK_METHOD


def _payment_instructions_text():
    config = current_app.config
    lines = [
        "Mobile Money:",
        f"  Number: {config['MOMO_NUMBER']}",
        f"  Name: {config['MOMO_NAME']}",
    ]
    if config.get("BANK_ACCOUNT_NUMBER"):
        lines.extend(
            [
                "",
                "Bank Transfer:",
                f"  Bank: {config['BANK_NAME']}",
                f"  Account Name: {config['BANK_ACCOUNT_NAME']}",
                f"  Account Number: {config['BANK_ACCOUNT_NUMBER']}",
            ]
        )
    return "\n".join(lines)


def _generate_reference(conn):
    for _ in range(20):
        candidate = (
            "KFD-"
            + datetime.now().strftime("%Y%m%d%H%M%S")
            + "-"
            + secrets.token_hex(2).upper()
        )
        exists = conn.execute(
            "SELECT 1 FROM donations WHERE reference = ?", (candidate,)
        ).fetchone()
        if not exists:
            return candidate
    # Extremely unlikely fallback with extra entropy.
    return "KFD-" + datetime.now().strftime("%Y%m%d%H%M%S") + "-" + secrets.token_hex(4).upper()


# ---------------------------------------------------------------------------
# Paystack helpers
# ---------------------------------------------------------------------------


def _paystack_enabled():
    return payments.is_configured(current_app)


def _paystack_callback_url():
    configured = (current_app.config.get("PAYSTACK_CALLBACK_URL") or "").strip()
    if configured:
        return configured
    return url_for("public.paystack_callback", _external=True)


def _safe_authorization_url(value):
    """Only follow HTTPS checkout URLs returned by Paystack."""
    value = (value or "").strip()
    if not value:
        return None
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc:
        return None
    return value


def _new_paystack_reference(conn, donation):
    """Return a unique Paystack reference for this payment attempt.

    The first attempt uses the donation reference so the donor sees the same
    value everywhere. Retries get a short suffix because Paystack rejects a
    reference that has already been used.
    """
    base = donation["reference"]
    if not donation["paystack_reference"]:
        return base
    for _ in range(20):
        candidate = f"{base}-{secrets.token_hex(2).upper()}"
        exists = conn.execute(
            "SELECT 1 FROM donations WHERE paystack_reference = ?", (candidate,)
        ).fetchone()
        if not exists:
            return candidate
    return f"{base}-{secrets.token_hex(4).upper()}"


def _initialize_paystack(conn, donation):
    """Start a hosted checkout. Returns ``(authorization_url, error)``."""
    app = current_app._get_current_object()
    reference = _new_paystack_reference(conn, donation)
    try:
        data = payments.initialize_transaction(
            app,
            email=donation["email"],
            amount_pesewas=donation["amount_pesewas"],
            reference=reference,
            callback_url=_paystack_callback_url(),
            metadata={
                "donation_reference": donation["reference"],
                "donor_name": donation["donor_name"],
            },
        )
    except payments.PaystackError as exc:
        conn.execute(
            "UPDATE donations SET paystack_status = 'error' WHERE id = ?",
            (donation["id"],),
        )
        conn.commit()
        app.logger.warning(
            "Paystack initialize failed for %s: %s", donation["reference"], exc
        )
        return None, str(exc)

    authorization_url = _safe_authorization_url(data.get("authorization_url"))
    if not authorization_url:
        conn.execute(
            "UPDATE donations SET paystack_status = 'error' WHERE id = ?",
            (donation["id"],),
        )
        conn.commit()
        app.logger.error(
            "Paystack returned no usable authorization_url for %s",
            donation["reference"],
        )
        return None, (
            "Paystack did not return a valid checkout link. Please try again "
            "or use the manual payment instructions."
        )

    gateway_reference = clean_text(data.get("reference")) or reference
    conn.execute(
        """
        UPDATE donations
        SET paystack_reference = ?, paystack_status = 'initialized',
            gateway_response = ?
        WHERE id = ?
        """,
        (gateway_reference, payments.gateway_snapshot(data), donation["id"]),
    )
    conn.commit()
    return authorization_url, None


def _find_donation_by_reference(conn, reference):
    if not reference:
        return None
    return conn.execute(
        """
        SELECT * FROM donations
        WHERE paystack_reference = ? OR reference = ?
        ORDER BY id DESC
        LIMIT 1
        """,
        (reference, reference),
    ).fetchone()


def _receipt_redirect(donation, paid=False):
    return redirect(
        url_for(
            "public.donate",
            ref=donation["reference"],
            paid=1 if paid else None,
        )
    )


def _apply_paystack_payment(row, data):
    """Apply a verified Paystack transaction to a donation row.

    Returns one of ``confirmed``, ``already``, ``failed`` or ``mismatch``.
    """
    conn = get_db()
    app = current_app._get_current_object()
    status = str(data.get("status") or "").strip().lower()
    snapshot = payments.gateway_snapshot(data)

    if row["payment_method"] != PAYSTACK_METHOD:
        app.logger.warning(
            "Ignoring Paystack transaction for non-Paystack donation %s",
            row["reference"],
        )
        return "invalid"
    gateway_reference = clean_text(data.get("reference")) or row["paystack_reference"] or row["reference"]
    paid_at = clean_text(data.get("paid_at")) or datetime.now().strftime(
        "%Y-%m-%d %H:%M:%S"
    )

    if row["status"] == "Confirmed":
        if status == "success":
            conn.execute(
                """
                UPDATE donations
                SET paystack_status = 'success',
                    paystack_reference = COALESCE(paystack_reference, ?),
                    paystack_paid_at = COALESCE(paystack_paid_at, ?),
                    gateway_response = COALESCE(gateway_response, ?)
                WHERE id = ?
                """,
                (gateway_reference, paid_at, snapshot, row["id"]),
            )
            conn.commit()
        return "already"

    if status != "success":
        cursor = conn.execute(
            """
            UPDATE donations
            SET paystack_status = ?, gateway_response = ?
            WHERE id = ? AND status != 'Confirmed'
            """,
            (status or "failed", snapshot, row["id"]),
        )
        conn.commit()
        if cursor.rowcount == 0:
            return "already"
        app.logger.warning(
            "Paystack payment for %s finished with status %r",
            row["reference"],
            status or "failed",
        )
        return "failed"

    try:
        paid_amount = int(data.get("amount"))
    except (TypeError, ValueError):
        paid_amount = -1
    currency = str(data.get("currency") or "").strip().upper()
    expected_currency = str(
        app.config.get("PAYSTACK_CURRENCY", "GHS")
    ).strip().upper()

    if paid_amount != int(row["amount_pesewas"]) or currency != expected_currency:
        cursor = conn.execute(
            """
            UPDATE donations
            SET paystack_status = 'amount_mismatch', gateway_response = ?
            WHERE id = ? AND status != 'Confirmed'
            """,
            (snapshot, row["id"]),
        )
        conn.commit()
        if cursor.rowcount == 0:
            return "already"
        app.logger.error(
            "Paystack amount mismatch for %s: expected %s %s, got %s %s",
            row["reference"],
            row["amount_pesewas"],
            expected_currency,
            paid_amount,
            currency,
        )
        return "mismatch"

    cursor = conn.execute(
        """
        UPDATE donations
        SET status = 'Confirmed',
            paystack_status = 'success',
            paystack_reference = COALESCE(?, paystack_reference),
            paystack_paid_at = ?,
            gateway_response = ?
        WHERE id = ? AND status != 'Confirmed'
        """,
        (gateway_reference, paid_at, snapshot, row["id"]),
    )
    conn.commit()
    if cursor.rowcount == 0:
        return "already"

    if row["email"]:
        send_email(
            app,
            row["email"],
            f"Donation confirmed - {row['reference']}",
            (
                f"Dear {row['donor_name']},\n\n"
                f"Thank you! We have received your online payment of "
                f"GHS {format_pesewas(row['amount_pesewas'])} "
                f"(reference {row['reference']}).\n\n"
                f"With gratitude,\n{app.config['SITE_NAME']}"
            ),
        )
    return "confirmed"


@bp.route("/")
def home():
    conn = get_db()
    projects = fetch_projects_with_totals(conn, limit=3)
    confirmed_total = conn.execute(
        "SELECT COALESCE(SUM(amount_pesewas), 0) FROM donations WHERE status = 'Confirmed'"
    ).fetchone()[0]
    project_beneficiaries = conn.execute(
        "SELECT COALESCE(SUM(beneficiaries), 0) FROM projects"
    ).fetchone()[0]
    volunteer_count = conn.execute("SELECT COUNT(*) FROM volunteers").fetchone()[0]
    project_count = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]

    return render_template(
        "index.html",
        title="Home",
        projects=projects,
        confirmed_total=confirmed_total,
        project_beneficiaries=project_beneficiaries,
        volunteer_count=volunteer_count,
        project_count=project_count,
    )


@bp.route("/about")
def about():
    return render_template("about.html", title="About")


@bp.route("/projects")
def projects():
    conn = get_db()
    project_rows = fetch_projects_with_totals(conn)
    return render_template("projects.html", title="Projects", projects=project_rows)


@bp.route("/events")
def events():
    conn = get_db()
    today = date.today().isoformat()
    upcoming = conn.execute(
        "SELECT * FROM events WHERE event_date >= ? ORDER BY event_date ASC",
        (today,),
    ).fetchall()
    past = conn.execute(
        "SELECT * FROM events WHERE event_date < ? OR event_date IS NULL OR event_date = '' "
        "ORDER BY event_date DESC",
        (today,),
    ).fetchall()
    return render_template(
        "events.html", title="Events", upcoming=upcoming, past=past
    )


@bp.route("/donate", methods=["GET", "POST"])
def donate():
    conn = get_db()
    project_rows = conn.execute(
        "SELECT id, name FROM projects ORDER BY id DESC"
    ).fetchall()
    paystack_enabled = _paystack_enabled()
    available_methods = [
        method
        for method in PAYMENT_METHODS
        if method != PAYSTACK_METHOD or paystack_enabled
    ]

    if request.method == "POST":
        errors = []

        name = clean_text(request.form.get("name"))
        phone = clean_text(request.form.get("phone"))
        email = clean_text(request.form.get("email"))
        purpose = clean_text(request.form.get("purpose")) or "General Support"
        payment_method = clean_text(request.form.get("payment_method")) or "Mobile Money"
        project_raw = clean_text(request.form.get("project_id"))

        if not name:
            errors.append("Full name is required.")
        elif len(name) > 120:
            errors.append("Full name must be 120 characters or fewer.")

        if len(phone) > 40:
            errors.append("Phone number is too long.")

        if email and (not is_valid_email(email) or len(email) > 254):
            errors.append("Please enter a valid email address.")

        if payment_method == PAYSTACK_METHOD:
            if not paystack_enabled:
                errors.append(
                    "Online payment is not available right now. Please choose "
                    "Mobile Money or Bank Transfer."
                )
            elif not email:
                errors.append("An email address is required for online payments.")

        if not is_valid_choice(purpose, DONATION_PURPOSES):
            errors.append("Please choose a valid purpose.")

        if not is_valid_choice(payment_method, PAYMENT_METHODS):
            errors.append("Please choose a valid payment method.")

        amount_pesewas, amount_error = parse_amount_to_pesewas(
            request.form.get("amount")
        )
        if amount_error:
            errors.append(amount_error)

        project_id = None
        if project_raw:
            try:
                project_id = int(project_raw)
            except ValueError:
                errors.append("Please choose a valid project.")
            else:
                exists = conn.execute(
                    "SELECT 1 FROM projects WHERE id = ?", (project_id,)
                ).fetchone()
                if not exists:
                    errors.append("The selected project does not exist.")
                    project_id = None

        if errors:
            for error in errors:
                flash(error, "error")
            return redirect(url_for("public.donate"))

        reference = _generate_reference(conn)
        try:
            conn.execute(
                """
                INSERT INTO donations
                    (donor_name, phone, email, amount_pesewas, purpose,
                     payment_method, reference, status, project_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'Pending', ?, ?)
                """,
                (
                    name,
                    phone,
                    email,
                    amount_pesewas,
                    purpose,
                    payment_method,
                    reference,
                    project_id,
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                ),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            conn.rollback()
            flash("We could not record your donation. Please try again.", "error")
            return redirect(url_for("public.donate"))

        amount_text = "GHS " + format_pesewas(amount_pesewas)
        app = current_app._get_current_object()
        if payment_method == PAYSTACK_METHOD:
            send_email(
                app,
                app.config.get("ADMIN_EMAIL"),
                f"New online donation pledge - {reference}",
                (
                    f"Donor: {name}\nEmail: {email}\nPhone: {phone}\n"
                    f"Amount: {amount_text}\nPurpose: {purpose}\n"
                    "Method: Paystack (online checkout)\n"
                    f"Reference: {reference}\n"
                ),
            )
            donation = conn.execute(
                "SELECT * FROM donations WHERE reference = ?", (reference,)
            ).fetchone()
            authorization_url, error = _initialize_paystack(conn, donation)
            if error:
                flash(
                    f"Donation recorded successfully. Reference: {reference}. "
                    f"Online payment could not be started: {error}",
                    "error",
                )
                return redirect(url_for("public.donate", ref=reference))
            flash(
                f"Donation recorded successfully. Reference: {reference}. "
                "Redirecting you to Paystack to complete payment.",
                "success",
            )
            return redirect(authorization_url)

        if email:
            send_email(
                app,
                email,
                f"Donation received - {reference}",
                (
                    f"Dear {name},\n\n"
                    f"Thank you for supporting {app.config['SITE_NAME']}. "
                    f"We have recorded your pledge of {amount_text} (reference {reference}).\n\n"
                    "Your donation is Pending until our team confirms your payment.\n\n"
                    "Payment instructions:\n"
                    f"{_payment_instructions_text()}\n\n"
                    f"Please use {reference} as the payment reference.\n"
                ),
            )
        send_email(
            app,
            app.config.get("ADMIN_EMAIL"),
            f"New donation pledge - {reference}",
            (
                f"Donor: {name}\nEmail: {email}\nPhone: {phone}\n"
                f"Amount: {amount_text}\nPurpose: {purpose}\n"
                f"Method: {payment_method}\nReference: {reference}\n"
            ),
        )

        flash(
            f"Donation recorded successfully. Reference: {reference}. "
            "Follow the payment instructions below to complete it.",
            "success",
        )
        return redirect(url_for("public.donate", ref=reference))

    receipt_ref = request.args.get("ref", "")
    receipt = None
    if REFERENCE_RE.fullmatch(receipt_ref or ""):
        receipt = conn.execute(
            "SELECT * FROM donations WHERE reference = ?", (receipt_ref,)
        ).fetchone()
    if receipt is None:
        receipt_ref = None

    selected_project_id = request.args.get("project_id", type=int)

    return render_template(
        "donate.html",
        title="Donate",
        projects=project_rows,
        receipt_ref=receipt_ref,
        receipt=receipt,
        paid=request.args.get("paid") == "1",
        selected_project_id=selected_project_id,
        purposes=DONATION_PURPOSES,
        payment_methods=available_methods,
        paystack_enabled=paystack_enabled,
    )


@bp.route("/donate/pay", methods=["POST"])
def paystack_pay():
    """Start (or retry) a Paystack checkout for a pending online pledge."""
    reference = clean_text(request.form.get("reference"))
    conn = get_db()
    donation = conn.execute(
        "SELECT * FROM donations WHERE reference = ?", (reference,)
    ).fetchone()
    if donation is None:
        flash("Donation not found.", "error")
        return redirect(url_for("public.donate"))

    if not _paystack_enabled():
        flash("Online payment is not available right now.", "error")
        return _receipt_redirect(donation)

    if donation["payment_method"] != PAYSTACK_METHOD:
        flash("This donation is not set up for online payment.", "error")
        return _receipt_redirect(donation)

    if donation["status"] == "Confirmed":
        flash("This donation has already been paid and confirmed.", "info")
        return _receipt_redirect(donation, paid=True)

    if donation["status"] == "Rejected":
        flash(
            "This donation was rejected. Please contact us if this is a mistake.",
            "error",
        )
        return _receipt_redirect(donation)

    if not donation["email"]:
        flash("An email address is required for online payments.", "error")
        return _receipt_redirect(donation)

    authorization_url, error = _initialize_paystack(conn, donation)
    if error:
        flash(f"Online payment could not be started: {error}", "error")
        return _receipt_redirect(donation)
    return redirect(authorization_url)


@bp.route("/payments/paystack/callback")
def paystack_callback():
    """Handle the donor returning from Paystack and verify the transaction."""
    reference = clean_text(
        request.args.get("reference") or request.args.get("trxref")
    )
    if not reference:
        flash("Missing payment reference.", "error")
        return redirect(url_for("public.donate"))

    conn = get_db()
    donation = _find_donation_by_reference(conn, reference)
    if donation is None:
        flash("We could not find a donation for that payment reference.", "error")
        return redirect(url_for("public.donate"))

    app = current_app._get_current_object()
    try:
        data = payments.verify_transaction(app, reference)
    except payments.PaystackError as exc:
        conn.execute(
            "UPDATE donations SET paystack_status = 'verification_failed' "
            "WHERE id = ?",
            (donation["id"],),
        )
        conn.commit()
        app.logger.warning(
            "Paystack verify failed for %s: %s", donation["reference"], exc
        )
        flash(
            "We could not verify your payment yet. If you were charged, please "
            f"contact us quoting reference {donation['reference']}.",
            "error",
        )
        return _receipt_redirect(donation)

    returned_reference = clean_text(data.get("reference"))
    if returned_reference and returned_reference != reference:
        conn.execute(
            "UPDATE donations SET paystack_status = 'verification_failed' "
            "WHERE id = ?",
            (donation["id"],),
        )
        conn.commit()
        app.logger.error(
            "Paystack verify reference mismatch for %s: got %s",
            donation["reference"],
            returned_reference,
        )
        flash(
            "We could not verify your payment. Please contact us quoting "
            f"reference {donation['reference']}.",
            "error",
        )
        return _receipt_redirect(donation)

    result = _apply_paystack_payment(donation, data)
    if result == "confirmed":
        flash(
            f"Payment received. Thank you for supporting {app.config['SITE_NAME']}!",
            "success",
        )
        return _receipt_redirect(donation, paid=True)
    if result == "already":
        flash("This donation is already confirmed. Thank you!", "info")
        return _receipt_redirect(donation, paid=True)
    if result == "mismatch":
        flash(
            "The payment amount did not match this pledge. Please contact us "
            f"quoting reference {donation['reference']}.",
            "error",
        )
        return _receipt_redirect(donation)
    if result == "invalid":
        flash(
            "We could not apply that payment to this donation. Please contact "
            f"us quoting reference {donation['reference']}.",
            "error",
        )
        return _receipt_redirect(donation)

    flash(
        "Your payment was not completed. You can try again below or use the "
        "manual payment instructions.",
        "error",
    )
    return _receipt_redirect(donation)


@bp.route("/payments/paystack/webhook", methods=["POST"])
def paystack_webhook():
    """Receive Paystack events (CSRF-exempt; authenticated by HMAC signature)."""
    app = current_app._get_current_object()
    raw_body = request.get_data()
    signature = request.headers.get("x-paystack-signature", "")
    if not payments.verify_webhook_signature(app, raw_body, signature):
        app.logger.warning("Rejected Paystack webhook with an invalid signature.")
        return jsonify({"status": "invalid signature"}), 401

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"status": "invalid payload"}), 400

    event = str(payload.get("event") or "")
    data = payload.get("data") or {}
    reference = clean_text(data.get("reference"))
    if not reference:
        return jsonify({"status": "ok"})

    conn = get_db()
    donation = _find_donation_by_reference(conn, reference)
    if donation is None:
        app.logger.info("Paystack webhook for unknown reference %s", reference)
        return jsonify({"status": "ok"})

    if event == "charge.success":
        result = _apply_paystack_payment(donation, data)
        app.logger.info(
            "Paystack webhook charge.success for %s -> %s",
            donation["reference"],
            result,
        )
    elif event == "charge.failed":
        if donation["status"] == "Confirmed":
            app.logger.info(
                "Ignoring Paystack charge.failed for already confirmed donation %s",
                donation["reference"],
            )
        else:
            conn.execute(
                "UPDATE donations SET paystack_status = ?, gateway_response = ? "
                "WHERE id = ?",
                ("failed", payments.gateway_snapshot(data), donation["id"]),
            )
            conn.commit()
            app.logger.info(
                "Paystack webhook charge.failed for %s", donation["reference"]
            )
    else:
        app.logger.info("Ignoring Paystack webhook event %s", event)

    return jsonify({"status": "ok"})


@bp.route("/volunteer", methods=["GET", "POST"])
def volunteer():
    if request.method == "POST":
        errors = []

        name = clean_text(request.form.get("name"))
        phone = clean_text(request.form.get("phone"))
        email = clean_text(request.form.get("email"))
        skills = clean_text(request.form.get("skills"))
        availability = clean_text(request.form.get("availability")) or "Both"

        if not name:
            errors.append("Your name is required.")
        elif len(name) > 120:
            errors.append("Name must be 120 characters or fewer.")

        if len(phone) > 40:
            errors.append("Phone number is too long.")

        if email and (not is_valid_email(email) or len(email) > 254):
            errors.append("Please enter a valid email address.")

        if not is_valid_choice(availability, VOLUNTEER_AVAILABILITY):
            errors.append("Please choose a valid availability option.")

        if len(skills) > 1000:
            errors.append("Skills description is too long.")

        if errors:
            for error in errors:
                flash(error, "error")
            return redirect(url_for("public.volunteer"))

        conn = get_db()
        duplicate = None
        if email:
            duplicate = conn.execute(
                "SELECT id FROM volunteers WHERE lower(email) = lower(?)",
                (email,),
            ).fetchone()
        elif phone:
            duplicate = conn.execute(
                "SELECT id FROM volunteers WHERE lower(name) = lower(?) AND phone = ?",
                (name, phone),
            ).fetchone()
        else:
            duplicate = conn.execute(
                "SELECT id FROM volunteers WHERE lower(name) = lower(?) "
                "AND COALESCE(phone, '') = '' AND COALESCE(email, '') = ''",
                (name,),
            ).fetchone()

        if duplicate:
            flash(
                "You are already registered as a volunteer. We will be in touch.",
                "info",
            )
            return redirect(url_for("public.volunteer"))

        conn.execute(
            """
            INSERT INTO volunteers
                (name, phone, email, skills, availability, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                name,
                phone,
                email,
                skills,
                availability,
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )
        conn.commit()

        send_email(
            current_app._get_current_object(),
            current_app.config.get("ADMIN_EMAIL"),
            "New volunteer sign-up",
            (
                f"Name: {name}\nPhone: {phone}\nEmail: {email}\n"
                f"Availability: {availability}\nSkills: {skills}\n"
            ),
        )

        flash("Thank you for volunteering with KOFDOM Foundation!", "success")
        return redirect(url_for("public.volunteer"))

    return render_template(
        "volunteer.html",
        title="Volunteer",
        availability_options=VOLUNTEER_AVAILABILITY,
    )


@bp.route("/contact", methods=["GET", "POST"])
def contact():
    if request.method == "POST":
        errors = []

        name = clean_text(request.form.get("name"))
        email = clean_text(request.form.get("email"))
        phone = clean_text(request.form.get("phone"))
        subject = clean_text(request.form.get("subject"))
        body = clean_text(request.form.get("body"))

        if not name:
            errors.append("Your name is required.")
        elif len(name) > 120:
            errors.append("Name must be 120 characters or fewer.")

        if not email or not is_valid_email(email) or len(email) > 254:
            errors.append("Please enter a valid email address.")

        if len(phone) > 40:
            errors.append("Phone number is too long.")

        if len(subject) > 200:
            errors.append("Subject is too long.")

        if not body:
            errors.append("Please enter a message.")
        elif len(body) > 5000:
            errors.append("Message must be 5000 characters or fewer.")

        if errors:
            for error in errors:
                flash(error, "error")
            return redirect(url_for("public.contact"))

        conn = get_db()
        conn.execute(
            """
            INSERT INTO messages (name, email, phone, subject, body, handled, created_at)
            VALUES (?, ?, ?, ?, ?, 0, ?)
            """,
            (
                name,
                email,
                phone,
                subject or "General enquiry",
                body,
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )
        conn.commit()

        send_email(
            current_app._get_current_object(),
            current_app.config.get("ADMIN_EMAIL"),
            f"New contact message: {subject or 'General enquiry'}",
            f"From: {name} <{email}>\nPhone: {phone}\n\n{body}\n",
        )

        flash("Thank you for your message. We will get back to you shortly.", "success")
        return redirect(url_for("public.contact"))

    return render_template("contact.html", title="Contact")


@bp.route("/robots.txt")
def robots():
    lines = [
        "User-agent: *",
        "Disallow: /admin",
        f"Sitemap: {url_for('public.sitemap', _external=True)}",
    ]
    return Response("\n".join(lines) + "\n", mimetype="text/plain")


@bp.route("/sitemap.xml")
def sitemap():
    endpoints = [
        "public.home",
        "public.about",
        "public.projects",
        "public.events",
        "public.volunteer",
        "public.donate",
        "public.contact",
    ]
    entries = "".join(
        f"<url><loc>{url_for(endpoint, _external=True)}</loc></url>"
        for endpoint in endpoints
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{entries}</urlset>"
    )
    return Response(xml, mimetype="application/xml")


@bp.route("/favicon.ico")
def favicon():
    return current_app.send_static_file("favicon.ico")
