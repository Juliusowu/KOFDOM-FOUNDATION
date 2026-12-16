"""Public facing routes."""

import re
import secrets
import sqlite3
from datetime import date, datetime

from flask import (
    Blueprint,
    Response,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)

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
    if not REFERENCE_RE.fullmatch(receipt_ref):
        receipt_ref = None

    selected_project_id = request.args.get("project_id", type=int)

    return render_template(
        "donate.html",
        title="Donate",
        projects=project_rows,
        receipt_ref=receipt_ref,
        selected_project_id=selected_project_id,
        purposes=DONATION_PURPOSES,
        payment_methods=PAYMENT_METHODS,
    )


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
