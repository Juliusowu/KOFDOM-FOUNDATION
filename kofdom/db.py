"""SQLite data access, schema initialisation and migrations."""

import os
import sqlite3
from datetime import datetime

from flask import current_app, g
from werkzeug.security import generate_password_hash

DEFAULT_ADMIN_USERNAME = "admin"
DEFAULT_ADMIN_PASSWORD = "admin123"


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def connect(database):
    conn = sqlite3.connect(database, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def get_db():
    """Return the request-scoped database connection."""
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(exc=None):
    """Close the request-scoped connection, rolling back any open transaction."""
    db = g.pop("db", None)
    if db is not None:
        try:
            if db.in_transaction:
                db.rollback()
        finally:
            db.close()


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

PROJECTS_TABLE = """
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT,
    target_pesewas INTEGER NOT NULL DEFAULT 0 CHECK (target_pesewas >= 0),
    raised_pesewas INTEGER NOT NULL DEFAULT 0 CHECK (raised_pesewas >= 0),
    beneficiaries INTEGER NOT NULL DEFAULT 0 CHECK (beneficiaries >= 0),
    status TEXT NOT NULL DEFAULT 'Active',
    created_at TEXT NOT NULL
)
"""

DONATIONS_TABLE = """
CREATE TABLE IF NOT EXISTS donations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    donor_name TEXT NOT NULL,
    phone TEXT,
    email TEXT,
    amount_pesewas INTEGER NOT NULL CHECK (amount_pesewas > 0),
    purpose TEXT,
    payment_method TEXT,
    reference TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'Pending'
        CHECK (status IN ('Pending', 'Confirmed', 'Rejected')),
    project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    paystack_reference TEXT,
    paystack_status TEXT,
    paystack_paid_at TEXT,
    gateway_response TEXT
)
"""

PAYSTACK_COLUMNS = (
    "paystack_reference",
    "paystack_status",
    "paystack_paid_at",
    "gateway_response",
)

OTHER_TABLES = [
    """
    CREATE TABLE IF NOT EXISTS beneficiaries (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        phone TEXT,
        location TEXT,
        category TEXT,
        assistance TEXT,
        notes TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS volunteers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        phone TEXT,
        email TEXT,
        skills TEXT,
        availability TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        description TEXT,
        event_date TEXT,
        location TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        email TEXT,
        phone TEXT,
        subject TEXT,
        body TEXT NOT NULL,
        handled INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS admin_users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
]

INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_donations_status ON donations(status)",
    "CREATE INDEX IF NOT EXISTS idx_donations_project ON donations(project_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_donations_paystack_reference "
    "ON donations(paystack_reference) WHERE paystack_reference IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS idx_events_date ON events(event_date)",
    "CREATE INDEX IF NOT EXISTS idx_messages_handled ON messages(handled)",
]

DEMO_PROJECTS = [
    (
        "Education Support Program",
        "Supporting students and children with educational materials and scholarships.",
        2_000_000,
        0,
        35,
        "Active",
    ),
    (
        "Community Health Outreach",
        "Providing health education and basic support to underserved communities.",
        1_500_000,
        0,
        120,
        "Active",
    ),
]


def _table_exists(conn, table):
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


def _columns(conn, table):
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


def _migrate_projects(conn):
    """Convert the legacy projects table (target/raised REAL) to pesewas."""
    conn.execute("DROP TABLE IF EXISTS projects__new")
    conn.execute(
        """
        CREATE TABLE projects__new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT,
            target_pesewas INTEGER NOT NULL DEFAULT 0 CHECK (target_pesewas >= 0),
            raised_pesewas INTEGER NOT NULL DEFAULT 0 CHECK (raised_pesewas >= 0),
            beneficiaries INTEGER NOT NULL DEFAULT 0 CHECK (beneficiaries >= 0),
            status TEXT NOT NULL DEFAULT 'Active',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        INSERT INTO projects__new
            (id, name, description, target_pesewas, raised_pesewas,
             beneficiaries, status, created_at)
        SELECT
            id,
            name,
            description,
            MAX(0, CAST(ROUND(COALESCE(target, 0) * 100) AS INTEGER)),
            MAX(0, CAST(ROUND(COALESCE(raised, 0) * 100) AS INTEGER)),
            MAX(0, CAST(COALESCE(beneficiaries, 0) AS INTEGER)),
            COALESCE(status, 'Active'),
            COALESCE(created_at, datetime('now'))
        FROM projects
        """
    )
    conn.execute("DROP TABLE projects")
    conn.execute("ALTER TABLE projects__new RENAME TO projects")


def _sanitise_references(conn, columns):
    """Make references unique and non-empty before adding the UNIQUE index."""
    if "reference" not in columns:
        conn.execute("ALTER TABLE donations ADD COLUMN reference TEXT")
    conn.execute(
        "UPDATE donations SET reference = 'KFD-MIGRATED-' || id "
        "WHERE reference IS NULL OR TRIM(reference) = ''"
    )
    conn.execute(
        """
        UPDATE donations
        SET reference = reference || '-' || id
        WHERE id NOT IN (SELECT MIN(id) FROM donations GROUP BY reference)
        """
    )


def _migrate_donations(conn):
    """Rebuild the legacy donations table in pesewas with project linking."""
    cols = _columns(conn, "donations")
    has_pesewas = "amount_pesewas" in cols
    has_project = "project_id" in cols

    _sanitise_references(conn, cols)

    amount_sql = (
        "amount_pesewas"
        if has_pesewas
        else "CAST(ROUND(COALESCE(amount, 0) * 100) AS INTEGER)"
    )
    project_sql = (
        "CASE WHEN project_id IN (SELECT id FROM projects) THEN project_id ELSE NULL END"
        if has_project
        else "NULL"
    )
    paystack_sql = {
        column: (column if column in cols else "NULL")
        for column in PAYSTACK_COLUMNS
    }

    conn.execute("DROP TABLE IF EXISTS donations__new")
    conn.execute(
        """
        CREATE TABLE donations__new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            donor_name TEXT NOT NULL,
            phone TEXT,
            email TEXT,
            amount_pesewas INTEGER NOT NULL CHECK (amount_pesewas > 0),
            purpose TEXT,
            payment_method TEXT,
            reference TEXT NOT NULL UNIQUE,
            status TEXT NOT NULL DEFAULT 'Pending'
                CHECK (status IN ('Pending', 'Confirmed', 'Rejected')),
            project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL,
            paystack_reference TEXT,
            paystack_status TEXT,
            paystack_paid_at TEXT,
            gateway_response TEXT
        )
        """
    )
    conn.execute(
        f"""
        INSERT INTO donations__new
            (id, donor_name, phone, email, amount_pesewas, purpose,
             payment_method, reference, status, project_id, created_at,
             paystack_reference, paystack_status, paystack_paid_at,
             gateway_response)
        SELECT
            id,
            COALESCE(donor_name, 'Unknown donor'),
            phone,
            email,
            CASE WHEN ({amount_sql}) > 0 THEN ({amount_sql}) ELSE 1 END,
            purpose,
            payment_method,
            reference,
            CASE WHEN status IN ('Pending', 'Confirmed', 'Rejected')
                 THEN status ELSE 'Pending' END,
            {project_sql},
            COALESCE(created_at, datetime('now')),
            {paystack_sql['paystack_reference']},
            {paystack_sql['paystack_status']},
            {paystack_sql['paystack_paid_at']},
            {paystack_sql['gateway_response']}
        FROM donations
        """
    )
    conn.execute("DROP TABLE donations")
    conn.execute("ALTER TABLE donations__new RENAME TO donations")


def _ensure_donation_columns(conn):
    """Add Paystack columns to databases created before the integration."""
    columns = _columns(conn, "donations")
    for column in PAYSTACK_COLUMNS:
        if column not in columns:
            conn.execute(f"ALTER TABLE donations ADD COLUMN {column} TEXT")


def _sanitise_paystack_references(conn):
    """Keep the Paystack reference index unique if a row was duplicated."""
    conn.execute(
        """
        UPDATE donations
        SET paystack_reference = paystack_reference || '-' || id
        WHERE paystack_reference IS NOT NULL
          AND id NOT IN (
              SELECT MIN(id) FROM donations
              WHERE paystack_reference IS NOT NULL
              GROUP BY paystack_reference
          )
        """
    )


def _seed_projects(conn):
    if conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0] != 0:
        return
    for name, description, target_pesewas, raised_pesewas, beneficiaries, status in DEMO_PROJECTS:
        conn.execute(
            """
            INSERT INTO projects
                (name, description, target_pesewas, raised_pesewas,
                 beneficiaries, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (name, description, target_pesewas, raised_pesewas,
             beneficiaries, status, now()),
        )


def _seed_admin(conn, username, password):
    if conn.execute("SELECT COUNT(*) FROM admin_users").fetchone()[0] != 0:
        return False
    username = (username or DEFAULT_ADMIN_USERNAME).strip() or DEFAULT_ADMIN_USERNAME
    using_default = not password
    password = password or DEFAULT_ADMIN_PASSWORD
    conn.execute(
        "INSERT INTO admin_users (username, password_hash, created_at) VALUES (?, ?, ?)",
        (username, generate_password_hash(password), now()),
    )
    return using_default


def init_db(database, admin_username=None, admin_password=None):
    """Create or migrate the database.

    Safe to call on every application start. Returns ``True`` when a brand new
    admin account had to be seeded with the insecure default password.
    """
    folder = os.path.dirname(os.path.abspath(database))
    if folder:
        os.makedirs(folder, exist_ok=True)

    # A dedicated connection with foreign_keys OFF allows table rebuilds.
    conn = sqlite3.connect(database, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        if not _table_exists(conn, "projects"):
            conn.execute(PROJECTS_TABLE)
        elif "target_pesewas" not in _columns(conn, "projects"):
            _migrate_projects(conn)

        if not _table_exists(conn, "donations"):
            conn.execute(DONATIONS_TABLE)
        else:
            cols = _columns(conn, "donations")
            if "amount_pesewas" not in cols or "project_id" not in cols:
                _migrate_donations(conn)

        _ensure_donation_columns(conn)
        _sanitise_paystack_references(conn)

        for statement in OTHER_TABLES:
            conn.execute(statement)

        for statement in INDEXES:
            conn.execute(statement)

        # Guarantee references are unique even for a pre-existing new schema.
        _sanitise_references(conn, _columns(conn, "donations"))
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_donations_reference "
            "ON donations(reference)"
        )

        _seed_projects(conn)
        used_default_admin = _seed_admin(conn, admin_username, admin_password)
        conn.commit()
        return used_default_admin
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------

PROJECT_TOTAL_SQL = """
SELECT p.*,
       p.raised_pesewas + COALESCE((
           SELECT SUM(d.amount_pesewas)
           FROM donations d
           WHERE d.project_id = p.id AND d.status = 'Confirmed'
       ), 0) AS total_raised_pesewas
FROM projects p
"""


def fetch_projects_with_totals(conn, limit=None):
    sql = PROJECT_TOTAL_SQL + " ORDER BY p.id DESC"
    params = ()
    if limit is not None:
        sql += " LIMIT ?"
        params = (limit,)
    return conn.execute(sql, params).fetchall()


def fetch_project_with_total(conn, project_id):
    return conn.execute(
        PROJECT_TOTAL_SQL + " WHERE p.id = ?", (project_id,)
    ).fetchone()


def fetch_page(conn, select_sql, count_sql, params, page, per_page=10):
    """Run a paginated query.

    ``select_sql`` must not include LIMIT/OFFSET; ``count_sql`` must return a
    single integer. Returns ``(rows, page, pages, total)``.
    """
    total = conn.execute(count_sql, params).fetchone()[0]
    pages = max(1, (total + per_page - 1) // per_page)
    page = max(1, min(page or 1, pages))
    offset = (page - 1) * per_page
    rows = conn.execute(
        select_sql + " LIMIT ? OFFSET ?", (*params, per_page, offset)
    ).fetchall()
    return rows, page, pages, total
