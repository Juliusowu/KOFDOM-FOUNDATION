"""Administration routes: authentication, dashboard and CRUD screens."""

import csv
import io
from datetime import datetime

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from .auth import admin_required
from .db import fetch_page, get_db
from .mail import send_email
from .money import format_pesewas, parse_non_negative_pesewas
from .validation import (
    PROJECT_STATUSES,
    VOLUNTEER_AVAILABILITY,
    clean_text,
    is_valid_choice,
    is_valid_email,
    parse_iso_date,
    parse_non_negative_int,
)

bp = Blueprint("admin", __name__, url_prefix="/admin")

DONATION_STATUSES = ["Pending", "Confirmed", "Rejected"]


def _limiter():
    return current_app.extensions["login_limiter"]


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------


@bp.route("/login", methods=["GET", "POST"])
def login():
    if session.get("admin"):
        return redirect(url_for("admin.dashboard"))

    if request.method == "POST":
        username = clean_text(request.form.get("username"))
        password = request.form.get("password") or ""
        limiter = _limiter()
        client_key = request.remote_addr or "unknown"

        retry_after = limiter.retry_after(client_key)
        if retry_after > 0:
            minutes = max(1, (retry_after + 59) // 60)
            flash(
                f"Too many failed login attempts. Please try again in about {minutes} minute(s).",
                "error",
            )
            return render_template("admin/login.html", title="Admin Login"), 429

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM admin_users WHERE username = ?", (username,)
        ).fetchone()

        if user and check_password_hash(user["password_hash"], password):
            limiter.reset(client_key)
            session.clear()
            session["admin"] = True
            session["admin_username"] = user["username"]
            session.permanent = True
            flash("Welcome back, {}.".format(user["username"]), "success")
            return redirect(url_for("admin.dashboard"))

        limiter.record_failure(client_key)
        flash("Invalid username or password.", "error")

    return render_template("admin/login.html", title="Admin Login")


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("public.home"))


@bp.route("/password", methods=["GET", "POST"])
@admin_required
def change_password():
    if request.method == "POST":
        current_password = request.form.get("current_password") or ""
        new_password = request.form.get("new_password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM admin_users WHERE username = ?",
            (session.get("admin_username"),),
        ).fetchone()

        errors = []
        if not user or not check_password_hash(user["password_hash"], current_password):
            errors.append("Current password is incorrect.")
        if len(new_password) < 8:
            errors.append("New password must be at least 8 characters long.")
        if new_password != confirm_password:
            errors.append("New password and confirmation do not match.")

        if errors:
            for error in errors:
                flash(error, "error")
            return redirect(url_for("admin.change_password"))

        conn.execute(
            "UPDATE admin_users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(new_password), user["id"]),
        )
        conn.commit()
        flash("Password updated successfully.", "success")
        return redirect(url_for("admin.change_password"))

    return render_template("admin/password.html", title="Change Password")


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------


@bp.route("")
@admin_required
def dashboard():
    conn = get_db()

    confirmed_total = conn.execute(
        "SELECT COALESCE(SUM(amount_pesewas), 0) FROM donations WHERE status = 'Confirmed'"
    ).fetchone()[0]
    pending_total = conn.execute(
        "SELECT COALESCE(SUM(amount_pesewas), 0) FROM donations WHERE status = 'Pending'"
    ).fetchone()[0]
    beneficiary_records = conn.execute(
        "SELECT COUNT(*) FROM beneficiaries"
    ).fetchone()[0]
    project_beneficiaries = conn.execute(
        "SELECT COALESCE(SUM(beneficiaries), 0) FROM projects"
    ).fetchone()[0]
    volunteer_count = conn.execute("SELECT COUNT(*) FROM volunteers").fetchone()[0]
    project_count = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
    event_count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    unread_messages = conn.execute(
        "SELECT COUNT(*) FROM messages WHERE handled = 0"
    ).fetchone()[0]

    recent_donations = conn.execute(
        """
        SELECT d.*, p.name AS project_name
        FROM donations d
        LEFT JOIN projects p ON p.id = d.project_id
        ORDER BY d.id DESC
        LIMIT 8
        """
    ).fetchall()

    return render_template(
        "admin/dashboard.html",
        title="Admin Dashboard",
        confirmed_total=confirmed_total,
        pending_total=pending_total,
        beneficiary_records=beneficiary_records,
        project_beneficiaries=project_beneficiaries,
        volunteer_count=volunteer_count,
        project_count=project_count,
        event_count=event_count,
        unread_messages=unread_messages,
        recent_donations=recent_donations,
    )


# ---------------------------------------------------------------------------
# Donations
# ---------------------------------------------------------------------------


@bp.route("/donations")
@admin_required
def donations():
    conn = get_db()
    q = clean_text(request.args.get("q"))
    status = clean_text(request.args.get("status"))
    if status not in DONATION_STATUSES:
        status = ""

    where = []
    params = []
    if q:
        like = f"%{q}%"
        where.append(
            "(d.donor_name LIKE ? OR d.reference LIKE ? "
            "OR COALESCE(d.email, '') LIKE ? OR COALESCE(d.phone, '') LIKE ?)"
        )
        params.extend([like, like, like, like])
    if status:
        where.append("d.status = ?")
        params.append(status)

    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    select_sql = (
        "SELECT d.*, p.name AS project_name FROM donations d "
        "LEFT JOIN projects p ON p.id = d.project_id"
        + where_sql
        + " ORDER BY d.id DESC"
    )
    count_sql = "SELECT COUNT(*) FROM donations d" + where_sql
    page = request.args.get("page", 1, type=int)
    rows, page, pages, total = fetch_page(
        conn, select_sql, count_sql, tuple(params), page, per_page=10
    )

    return render_template(
        "admin/donations.html",
        title="Donations",
        donations=rows,
        page=page,
        pages=pages,
        total=total,
        q=q,
        status=status,
    )


def _get_donation_or_redirect(donation_id):
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM donations WHERE id = ?", (donation_id,)
    ).fetchone()
    if row is None:
        flash("Donation not found.", "error")
        return None
    return row


@bp.route("/donations/<int:donation_id>/confirm", methods=["POST"])
@admin_required
def confirm_donation(donation_id):
    row = _get_donation_or_redirect(donation_id)
    if row is None:
        return redirect(url_for("admin.donations"))

    if row["status"] == "Confirmed":
        flash("Donation is already confirmed.", "info")
        return redirect(url_for("admin.donations"))

    conn = get_db()
    conn.execute(
        "UPDATE donations SET status = 'Confirmed' WHERE id = ?", (donation_id,)
    )
    conn.commit()
    flash("Donation confirmed.", "success")

    app = current_app._get_current_object()
    if row["email"]:
        send_email(
            app,
            row["email"],
            f"Donation confirmed - {row['reference']}",
            (
                f"Dear {row['donor_name']},\n\n"
                f"Thank you! Your donation of GHS {format_pesewas(row['amount_pesewas'])} "
                f"(reference {row['reference']}) has been confirmed.\n\n"
                f"With gratitude,\n{app.config['SITE_NAME']}"
            ),
        )
    return redirect(url_for("admin.donations"))


@bp.route("/donations/<int:donation_id>/reject", methods=["POST"])
@admin_required
def reject_donation(donation_id):
    row = _get_donation_or_redirect(donation_id)
    if row is None:
        return redirect(url_for("admin.donations"))

    if row["status"] == "Rejected":
        flash("Donation is already rejected.", "info")
        return redirect(url_for("admin.donations"))

    conn = get_db()
    conn.execute(
        "UPDATE donations SET status = 'Rejected' WHERE id = ?", (donation_id,)
    )
    conn.commit()
    flash("Donation rejected.", "success")
    return redirect(url_for("admin.donations"))


@bp.route("/donations/<int:donation_id>/delete", methods=["POST"])
@admin_required
def delete_donation(donation_id):
    conn = get_db()
    cursor = conn.execute("DELETE FROM donations WHERE id = ?", (donation_id,))
    conn.commit()
    if cursor.rowcount == 0:
        flash("Donation not found.", "error")
    else:
        flash("Donation deleted.", "success")
    return redirect(url_for("admin.donations"))


# ---------------------------------------------------------------------------
# Beneficiaries
# ---------------------------------------------------------------------------


def _validate_beneficiary(form):
    data = {
        "name": clean_text(form.get("name")),
        "phone": clean_text(form.get("phone")),
        "location": clean_text(form.get("location")),
        "category": clean_text(form.get("category")),
        "assistance": clean_text(form.get("assistance")),
        "notes": clean_text(form.get("notes")),
    }
    errors = []
    if not data["name"]:
        errors.append("Name is required.")
    elif len(data["name"]) > 120:
        errors.append("Name must be 120 characters or fewer.")
    limits = {
        "phone": (40, "Phone number is too long."),
        "location": (120, "Location is too long."),
        "category": (80, "Category is too long."),
        "assistance": (2000, "Assistance description is too long."),
        "notes": (2000, "Notes are too long."),
    }
    for field, (limit, message) in limits.items():
        if len(data[field]) > limit:
            errors.append(message)
    return data, errors


@bp.route("/beneficiaries", methods=["GET", "POST"])
@admin_required
def beneficiaries():
    conn = get_db()

    if request.method == "POST":
        data, errors = _validate_beneficiary(request.form)
        if errors:
            for error in errors:
                flash(error, "error")
            return redirect(url_for("admin.beneficiaries"))
        conn.execute(
            """
            INSERT INTO beneficiaries
                (name, phone, location, category, assistance, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["name"],
                data["phone"],
                data["location"],
                data["category"],
                data["assistance"],
                data["notes"],
                _now(),
            ),
        )
        conn.commit()
        flash("Beneficiary added successfully.", "success")
        return redirect(url_for("admin.beneficiaries"))

    q = clean_text(request.args.get("q"))
    where = ""
    params = ()
    if q:
        like = f"%{q}%"
        where = (
            " WHERE (name LIKE ? OR COALESCE(location, '') LIKE ? "
            "OR COALESCE(category, '') LIKE ? OR COALESCE(phone, '') LIKE ?)"
        )
        params = (like, like, like, like)

    page = request.args.get("page", 1, type=int)
    select_sql = "SELECT * FROM beneficiaries" + where + " ORDER BY id DESC"
    count_sql = "SELECT COUNT(*) FROM beneficiaries" + where
    rows, page, pages, total = fetch_page(
        conn, select_sql, count_sql, params, page, per_page=10
    )

    return render_template(
        "admin/beneficiaries.html",
        title="Beneficiaries",
        beneficiaries=rows,
        page=page,
        pages=pages,
        total=total,
        q=q,
    )


@bp.route("/beneficiaries/<int:item_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_beneficiary(item_id):
    conn = get_db()
    item = conn.execute(
        "SELECT * FROM beneficiaries WHERE id = ?", (item_id,)
    ).fetchone()
    if item is None:
        flash("Beneficiary not found.", "error")
        return redirect(url_for("admin.beneficiaries"))

    if request.method == "POST":
        data, errors = _validate_beneficiary(request.form)
        if errors:
            for error in errors:
                flash(error, "error")
            return redirect(url_for("admin.edit_beneficiary", item_id=item_id))
        conn.execute(
            """
            UPDATE beneficiaries
            SET name = ?, phone = ?, location = ?, category = ?,
                assistance = ?, notes = ?
            WHERE id = ?
            """,
            (
                data["name"],
                data["phone"],
                data["location"],
                data["category"],
                data["assistance"],
                data["notes"],
                item_id,
            ),
        )
        conn.commit()
        flash("Beneficiary updated successfully.", "success")
        return redirect(url_for("admin.beneficiaries"))

    return render_template(
        "admin/beneficiary_edit.html", title="Edit Beneficiary", item=item
    )


@bp.route("/beneficiaries/<int:item_id>/delete", methods=["POST"])
@admin_required
def delete_beneficiary(item_id):
    conn = get_db()
    cursor = conn.execute("DELETE FROM beneficiaries WHERE id = ?", (item_id,))
    conn.commit()
    if cursor.rowcount == 0:
        flash("Beneficiary not found.", "error")
    else:
        flash("Beneficiary deleted.", "success")
    return redirect(url_for("admin.beneficiaries"))


# ---------------------------------------------------------------------------
# Volunteers
# ---------------------------------------------------------------------------


@bp.route("/volunteers")
@admin_required
def volunteers():
    conn = get_db()
    q = clean_text(request.args.get("q"))
    where = ""
    params = ()
    if q:
        like = f"%{q}%"
        where = (
            " WHERE (name LIKE ? OR COALESCE(email, '') LIKE ? "
            "OR COALESCE(phone, '') LIKE ? OR COALESCE(skills, '') LIKE ?)"
        )
        params = (like, like, like, like)

    page = request.args.get("page", 1, type=int)
    select_sql = "SELECT * FROM volunteers" + where + " ORDER BY id DESC"
    count_sql = "SELECT COUNT(*) FROM volunteers" + where
    rows, page, pages, total = fetch_page(
        conn, select_sql, count_sql, params, page, per_page=10
    )

    return render_template(
        "admin/volunteers.html",
        title="Volunteers",
        volunteers=rows,
        page=page,
        pages=pages,
        total=total,
        q=q,
    )


def _validate_volunteer_admin(form):
    data = {
        "name": clean_text(form.get("name")),
        "phone": clean_text(form.get("phone")),
        "email": clean_text(form.get("email")),
        "skills": clean_text(form.get("skills")),
        "availability": clean_text(form.get("availability")),
    }
    errors = []
    if not data["name"]:
        errors.append("Name is required.")
    elif len(data["name"]) > 120:
        errors.append("Name must be 120 characters or fewer.")
    if len(data["phone"]) > 40:
        errors.append("Phone number is too long.")
    if data["email"] and (not is_valid_email(data["email"]) or len(data["email"]) > 254):
        errors.append("Please enter a valid email address.")
    if len(data["skills"]) > 1000:
        errors.append("Skills description is too long.")
    if not is_valid_choice(data["availability"], VOLUNTEER_AVAILABILITY):
        errors.append("Please choose a valid availability option.")
    return data, errors


@bp.route("/volunteers/<int:item_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_volunteer(item_id):
    conn = get_db()
    item = conn.execute("SELECT * FROM volunteers WHERE id = ?", (item_id,)).fetchone()
    if item is None:
        flash("Volunteer not found.", "error")
        return redirect(url_for("admin.volunteers"))

    if request.method == "POST":
        data, errors = _validate_volunteer_admin(request.form)
        if errors:
            for error in errors:
                flash(error, "error")
            return redirect(url_for("admin.edit_volunteer", item_id=item_id))
        conn.execute(
            """
            UPDATE volunteers
            SET name = ?, phone = ?, email = ?, skills = ?, availability = ?
            WHERE id = ?
            """,
            (
                data["name"],
                data["phone"],
                data["email"],
                data["skills"],
                data["availability"],
                item_id,
            ),
        )
        conn.commit()
        flash("Volunteer updated successfully.", "success")
        return redirect(url_for("admin.volunteers"))

    return render_template(
        "admin/volunteer_edit.html",
        title="Edit Volunteer",
        item=item,
        availability_options=VOLUNTEER_AVAILABILITY,
    )


@bp.route("/volunteers/<int:item_id>/delete", methods=["POST"])
@admin_required
def delete_volunteer(item_id):
    conn = get_db()
    cursor = conn.execute("DELETE FROM volunteers WHERE id = ?", (item_id,))
    conn.commit()
    if cursor.rowcount == 0:
        flash("Volunteer not found.", "error")
    else:
        flash("Volunteer deleted.", "success")
    return redirect(url_for("admin.volunteers"))


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------


def _validate_project(form):
    name = clean_text(form.get("name"))
    description = clean_text(form.get("description"))
    status = clean_text(form.get("status")) or "Active"

    errors = []
    if not name:
        errors.append("Project name is required.")
    elif len(name) > 150:
        errors.append("Project name must be 150 characters or fewer.")
    if len(description) > 5000:
        errors.append("Description is too long.")

    target_pesewas, error = parse_non_negative_pesewas(
        form.get("target"), field="Funding target"
    )
    if error:
        errors.append(error)

    raised_pesewas, error = parse_non_negative_pesewas(
        form.get("raised"), field="Offline funds received"
    )
    if error:
        errors.append(error)

    beneficiaries, error = parse_non_negative_int(
        form.get("beneficiaries"), field="Number of beneficiaries"
    )
    if error:
        errors.append(error)

    if not is_valid_choice(status, PROJECT_STATUSES):
        errors.append("Please choose a valid project status.")

    data = {
        "name": name,
        "description": description,
        "target_pesewas": target_pesewas,
        "raised_pesewas": raised_pesewas,
        "beneficiaries": beneficiaries,
        "status": status,
    }
    return data, errors


@bp.route("/projects", methods=["GET", "POST"])
@admin_required
def projects():
    conn = get_db()

    if request.method == "POST":
        data, errors = _validate_project(request.form)
        if errors:
            for error in errors:
                flash(error, "error")
            return redirect(url_for("admin.projects"))
        conn.execute(
            """
            INSERT INTO projects
                (name, description, target_pesewas, raised_pesewas,
                 beneficiaries, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["name"],
                data["description"],
                data["target_pesewas"],
                data["raised_pesewas"],
                data["beneficiaries"],
                data["status"],
                _now(),
            ),
        )
        conn.commit()
        flash("Project added successfully.", "success")
        return redirect(url_for("admin.projects"))

    page = request.args.get("page", 1, type=int)
    rows, page, pages, total = fetch_page(
        conn,
        "SELECT * FROM projects ORDER BY id DESC",
        "SELECT COUNT(*) FROM projects",
        (),
        page,
        per_page=10,
    )
    return render_template(
        "admin/projects.html",
        title="Projects",
        projects=rows,
        page=page,
        pages=pages,
        total=total,
    )


@bp.route("/projects/<int:item_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_project(item_id):
    conn = get_db()
    item = conn.execute("SELECT * FROM projects WHERE id = ?", (item_id,)).fetchone()
    if item is None:
        flash("Project not found.", "error")
        return redirect(url_for("admin.projects"))

    if request.method == "POST":
        data, errors = _validate_project(request.form)
        if errors:
            for error in errors:
                flash(error, "error")
            return redirect(url_for("admin.edit_project", item_id=item_id))
        conn.execute(
            """
            UPDATE projects
            SET name = ?, description = ?, target_pesewas = ?,
                raised_pesewas = ?, beneficiaries = ?, status = ?
            WHERE id = ?
            """,
            (
                data["name"],
                data["description"],
                data["target_pesewas"],
                data["raised_pesewas"],
                data["beneficiaries"],
                data["status"],
                item_id,
            ),
        )
        conn.commit()
        flash("Project updated successfully.", "success")
        return redirect(url_for("admin.projects"))

    return render_template(
        "admin/project_edit.html",
        title="Edit Project",
        item=item,
        status_options=PROJECT_STATUSES,
    )


@bp.route("/projects/<int:item_id>/delete", methods=["POST"])
@admin_required
def delete_project(item_id):
    conn = get_db()
    cursor = conn.execute("DELETE FROM projects WHERE id = ?", (item_id,))
    conn.commit()
    if cursor.rowcount == 0:
        flash("Project not found.", "error")
    else:
        flash("Project deleted. Linked donations were kept and unassigned.", "success")
    return redirect(url_for("admin.projects"))


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------


def _validate_event(form):
    title = clean_text(form.get("title"))
    description = clean_text(form.get("description"))
    location = clean_text(form.get("location"))
    event_date, date_error = parse_iso_date(form.get("event_date"), field="Event date")

    errors = []
    if not title:
        errors.append("Event title is required.")
    elif len(title) > 150:
        errors.append("Event title must be 150 characters or fewer.")
    if len(description) > 5000:
        errors.append("Description is too long.")
    if len(location) > 150:
        errors.append("Location is too long.")
    if date_error:
        errors.append(date_error)

    return (
        {
            "title": title,
            "description": description,
            "location": location,
            "event_date": event_date,
        },
        errors,
    )


@bp.route("/events", methods=["GET", "POST"])
@admin_required
def events():
    conn = get_db()

    if request.method == "POST":
        data, errors = _validate_event(request.form)
        if errors:
            for error in errors:
                flash(error, "error")
            return redirect(url_for("admin.events"))
        conn.execute(
            """
            INSERT INTO events (title, description, event_date, location, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                data["title"],
                data["description"],
                data["event_date"],
                data["location"],
                _now(),
            ),
        )
        conn.commit()
        flash("Event added successfully.", "success")
        return redirect(url_for("admin.events"))

    page = request.args.get("page", 1, type=int)
    rows, page, pages, total = fetch_page(
        conn,
        "SELECT * FROM events ORDER BY event_date DESC, id DESC",
        "SELECT COUNT(*) FROM events",
        (),
        page,
        per_page=10,
    )
    return render_template(
        "admin/events.html",
        title="Events",
        events=rows,
        page=page,
        pages=pages,
        total=total,
    )


@bp.route("/events/<int:item_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_event(item_id):
    conn = get_db()
    item = conn.execute("SELECT * FROM events WHERE id = ?", (item_id,)).fetchone()
    if item is None:
        flash("Event not found.", "error")
        return redirect(url_for("admin.events"))

    if request.method == "POST":
        data, errors = _validate_event(request.form)
        if errors:
            for error in errors:
                flash(error, "error")
            return redirect(url_for("admin.edit_event", item_id=item_id))
        conn.execute(
            """
            UPDATE events
            SET title = ?, description = ?, event_date = ?, location = ?
            WHERE id = ?
            """,
            (
                data["title"],
                data["description"],
                data["event_date"],
                data["location"],
                item_id,
            ),
        )
        conn.commit()
        flash("Event updated successfully.", "success")
        return redirect(url_for("admin.events"))

    return render_template("admin/event_edit.html", title="Edit Event", item=item)


@bp.route("/events/<int:item_id>/delete", methods=["POST"])
@admin_required
def delete_event(item_id):
    conn = get_db()
    cursor = conn.execute("DELETE FROM events WHERE id = ?", (item_id,))
    conn.commit()
    if cursor.rowcount == 0:
        flash("Event not found.", "error")
    else:
        flash("Event deleted.", "success")
    return redirect(url_for("admin.events"))


# ---------------------------------------------------------------------------
# Contact messages
# ---------------------------------------------------------------------------


@bp.route("/messages")
@admin_required
def messages():
    conn = get_db()
    q = clean_text(request.args.get("q"))
    where = ""
    params = ()
    if q:
        like = f"%{q}%"
        where = (
            " WHERE (name LIKE ? OR COALESCE(email, '') LIKE ? "
            "OR COALESCE(subject, '') LIKE ? OR body LIKE ?)"
        )
        params = (like, like, like, like)

    page = request.args.get("page", 1, type=int)
    select_sql = "SELECT * FROM messages" + where + " ORDER BY handled ASC, id DESC"
    count_sql = "SELECT COUNT(*) FROM messages" + where
    rows, page, pages, total = fetch_page(
        conn, select_sql, count_sql, params, page, per_page=10
    )

    return render_template(
        "admin/messages.html",
        title="Messages",
        messages=rows,
        page=page,
        pages=pages,
        total=total,
        q=q,
    )


# ---------------------------------------------------------------------------
# Reports and CSV exports
# ---------------------------------------------------------------------------

EXPORTS = {
    "donations": (
        [
            "id", "donor_name", "phone", "email", "amount_pesewas",
            "purpose", "payment_method", "reference", "status",
            "project_id", "created_at", "paystack_reference",
            "paystack_status", "paystack_paid_at", "gateway_response",
        ],
        """
        SELECT id, donor_name, phone, email, amount_pesewas, purpose,
               payment_method, reference, status, project_id, created_at,
               paystack_reference, paystack_status, paystack_paid_at,
               gateway_response
        FROM donations ORDER BY id DESC
        """,
    ),
    "beneficiaries": (
        [
            "id", "name", "phone", "location", "category",
            "assistance", "notes", "created_at",
        ],
        """
        SELECT id, name, phone, location, category, assistance, notes, created_at
        FROM beneficiaries ORDER BY id DESC
        """,
    ),
    "volunteers": (
        ["id", "name", "phone", "email", "skills", "availability", "created_at"],
        """
        SELECT id, name, phone, email, skills, availability, created_at
        FROM volunteers ORDER BY id DESC
        """,
    ),
    "projects": (
        [
            "id", "name", "description", "target_pesewas", "raised_pesewas",
            "beneficiaries", "status", "created_at",
        ],
        """
        SELECT id, name, description, target_pesewas, raised_pesewas,
               beneficiaries, status, created_at
        FROM projects ORDER BY id DESC
        """,
    ),
    "events": (
        ["id", "title", "description", "event_date", "location", "created_at"],
        """
        SELECT id, title, description, event_date, location, created_at
        FROM events ORDER BY id DESC
        """,
    ),
    "messages": (
        [
            "id", "name", "email", "phone", "subject", "body",
            "handled", "created_at",
        ],
        """
        SELECT id, name, email, phone, subject, body, handled, created_at
        FROM messages ORDER BY id DESC
        """,
    ),
}


@bp.route("/export/<kind>.csv")
@admin_required
def export_csv(kind):
    if kind not in EXPORTS:
        abort(404)
    headers, sql = EXPORTS[kind]
    rows = get_db().execute(sql).fetchall()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([row[column] for column in headers])

    response = Response(output.getvalue(), mimetype="text/csv")
    response.headers["Content-Disposition"] = (
        f'attachment; filename="kofdom-{kind}.csv"'
    )
    return response


@bp.route("/reports")
@admin_required
def reports():
    conn = get_db()

    status_rows = conn.execute(
        """
        SELECT status, COUNT(*) AS count, COALESCE(SUM(amount_pesewas), 0) AS total
        FROM donations GROUP BY status
        """
    ).fetchall()
    status_totals = {row["status"]: row for row in status_rows}
    statuses = [
        {
            "status": status,
            "count": status_totals[status]["count"] if status in status_totals else 0,
            "total": status_totals[status]["total"] if status in status_totals else 0,
        }
        for status in DONATION_STATUSES
    ]

    monthly = conn.execute(
        """
        SELECT substr(created_at, 1, 7) AS month,
               COUNT(*) AS pledge_count,
               COALESCE(SUM(CASE WHEN status = 'Confirmed' THEN amount_pesewas END), 0) AS confirmed_total,
               COALESCE(SUM(CASE WHEN status = 'Pending' THEN amount_pesewas END), 0) AS pending_total
        FROM donations
        GROUP BY month
        ORDER BY month DESC
        """
    ).fetchall()

    by_purpose = conn.execute(
        """
        SELECT COALESCE(purpose, '(none)') AS purpose,
               COALESCE(SUM(CASE WHEN status = 'Confirmed' THEN amount_pesewas END), 0) AS confirmed_total,
               COALESCE(SUM(CASE WHEN status = 'Pending' THEN amount_pesewas END), 0) AS pending_total
        FROM donations
        GROUP BY purpose
        ORDER BY confirmed_total DESC
        """
    ).fetchall()

    by_project = conn.execute(
        """
        SELECT COALESCE(p.name, 'General Fund') AS project_name,
               COALESCE(p.target_pesewas, 0) AS target_pesewas,
               COALESCE(SUM(CASE WHEN d.status = 'Confirmed' THEN d.amount_pesewas END), 0) AS confirmed_total
        FROM donations d
        LEFT JOIN projects p ON p.id = d.project_id
        GROUP BY d.project_id
        ORDER BY confirmed_total DESC
        """
    ).fetchall()

    by_method = conn.execute(
        """
        SELECT COALESCE(payment_method, '(none)') AS payment_method,
               COALESCE(SUM(CASE WHEN status = 'Confirmed' THEN amount_pesewas END), 0) AS confirmed_total,
               COALESCE(SUM(CASE WHEN status = 'Pending' THEN amount_pesewas END), 0) AS pending_total
        FROM donations
        GROUP BY payment_method
        ORDER BY confirmed_total DESC
        """
    ).fetchall()

    return render_template(
        "admin/reports.html",
        statuses=statuses,
        monthly=monthly,
        by_purpose=by_purpose,
        by_project=by_project,
        by_method=by_method,
    )


@bp.route("/messages/<int:item_id>/toggle", methods=["POST"])
@admin_required
def toggle_message(item_id):
    conn = get_db()
    cursor = conn.execute(
        "UPDATE messages SET handled = CASE WHEN handled = 0 THEN 1 ELSE 0 END WHERE id = ?",
        (item_id,),
    )
    conn.commit()
    if cursor.rowcount == 0:
        flash("Message not found.", "error")
    else:
        flash("Message status updated.", "success")
    return redirect(url_for("admin.messages"))


@bp.route("/messages/<int:item_id>/delete", methods=["POST"])
@admin_required
def delete_message(item_id):
    conn = get_db()
    cursor = conn.execute("DELETE FROM messages WHERE id = ?", (item_id,))
    conn.commit()
    if cursor.rowcount == 0:
        flash("Message not found.", "error")
    else:
        flash("Message deleted.", "success")
    return redirect(url_for("admin.messages"))
