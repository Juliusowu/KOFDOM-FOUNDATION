"""Shared helpers for the unittest suite."""

import os
import re
import shutil
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from kofdom import create_app  # noqa: E402

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
REF_RE = re.compile(r"KFD-\d{14}(?:-[0-9A-F]{4})?")


class AppTestCase(unittest.TestCase):
    admin_username = "admin"
    admin_password = "testpass123"

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="kofdom-test-")
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)
        self.db_path = os.path.join(self.tmpdir, "test.db")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
                "ADMIN_USERNAME": self.admin_username,
                "ADMIN_PASSWORD": self.admin_password,
                "LOGIN_MAX_ATTEMPTS": 5,
                "LOGIN_LOCKOUT_SECONDS": 900,
                "MAIL_ENABLED": False,
                "PAYSTACK_ENABLED": False,
                "PAYSTACK_SECRET_KEY": "",
            }
        )
        self.client = self.app.test_client()

    # -- HTTP helpers -------------------------------------------------------

    def token(self, path="/donate"):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, f"GET {path} failed")
        match = CSRF_RE.search(response.get_data(as_text=True))
        self.assertIsNotNone(match, f"No CSRF token found on {path}")
        return match.group(1)

    def post(self, path, data=None, follow_redirects=False, token=None):
        payload = dict(data or {})
        if "csrf_token" not in payload:
            payload["csrf_token"] = token or self.token()
        return self.client.post(
            path, data=payload, follow_redirects=follow_redirects
        )

    def login(self, username=None, password=None):
        username = self.admin_username if username is None else username
        password = self.admin_password if password is None else password
        token = self.token("/admin/login")
        return self.client.post(
            "/admin/login",
            data={
                "username": username,
                "password": password,
                "csrf_token": token,
            },
        )

    def login_ok(self):
        response = self.login()
        self.assertEqual(response.status_code, 302, "Admin login failed")
        self.assertIn("/admin", response.headers["Location"])

    # -- DB helpers ---------------------------------------------------------

    def connect(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def query(self, sql, params=()):
        conn = self.connect()
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    def scalar(self, sql, params=()):
        rows = self.query(sql, params)
        return rows[0][0]

    def execute(self, sql, params=()):
        conn = self.connect()
        try:
            conn.execute(sql, params)
            conn.commit()
        finally:
            conn.close()

    def insert_donation(self, **overrides):
        data = {
            "donor_name": "Test Donor",
            "phone": "0244000000",
            "email": "donor@example.com",
            "amount_pesewas": 10000,
            "purpose": "General Support",
            "payment_method": "Mobile Money",
            "reference": f"KFD-TEST-{os.urandom(4).hex()}",
            "status": "Pending",
            "project_id": None,
            "created_at": "2026-01-01 10:00:00",
        }
        data.update(overrides)
        columns = ", ".join(data)
        placeholders = ", ".join("?" for _ in data)
        self.execute(
            f"INSERT INTO donations ({columns}) VALUES ({placeholders})",
            tuple(data.values()),
        )
        return self.scalar(
            "SELECT id FROM donations WHERE reference = ?", (data["reference"],)
        )

    def valid_donation(self, **overrides):
        data = {
            "name": "Ama Mensah",
            "phone": "0244000000",
            "email": "ama@example.com",
            "amount": "100",
            "purpose": "Education",
            "payment_method": "Mobile Money",
            "project_id": "",
        }
        data.update(overrides)
        return data


def make_legacy_db(path):
    """Create a database with the original single-file app's schema and data."""
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE donations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            donor_name TEXT NOT NULL,
            phone TEXT,
            email TEXT,
            amount REAL NOT NULL,
            purpose TEXT,
            payment_method TEXT,
            reference TEXT,
            status TEXT DEFAULT 'Pending',
            created_at TEXT NOT NULL
        );
        CREATE TABLE beneficiaries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            phone TEXT,
            location TEXT,
            category TEXT,
            assistance TEXT,
            notes TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE volunteers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            phone TEXT,
            email TEXT,
            skills TEXT,
            availability TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE projects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT,
            target REAL DEFAULT 0,
            raised REAL DEFAULT 0,
            beneficiaries INTEGER DEFAULT 0,
            status TEXT DEFAULT 'Active',
            created_at TEXT NOT NULL
        );
        CREATE TABLE events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT,
            event_date TEXT,
            location TEXT,
            created_at TEXT NOT NULL
        );

        INSERT INTO projects
            (name, description, target, raised, beneficiaries, status, created_at)
        VALUES
            ('Education Support Program', 'Supporting students.', 20000, 8500, 35, 'Active', '2026-01-01 00:00:00'),
            ('Community Health Outreach', 'Health outreach.', 15000, 6000, 120, 'Active', '2026-01-01 00:00:00');

        INSERT INTO donations
            (donor_name, phone, email, amount, purpose, payment_method, reference, status, created_at)
        VALUES
            ('OWUSU JULIUS OFORI', '0595378657', 'julius@example.com', 5000.0, 'General Support', 'Mobile Money', 'KFD-20261216211649', 'Pending', '2026-12-16 21:16:49'),
            ('Second Donor', '', '', 10.5, 'Education', 'Cash', 'KFD-DUPLICATE', 'Confirmed', '2026-12-16 21:16:49'),
            ('Third Donor', '', '', 25.75, 'Health', 'Cash', 'KFD-DUPLICATE', 'Confirmed', '2026-12-16 21:17:49');

        INSERT INTO volunteers (name, phone, email, skills, availability, created_at)
        VALUES ('Julius Ofori Owusu', '0595378657', 'julius@example.com', 'IT', 'Both', '2026-09-28 21:21:49');

        INSERT INTO beneficiaries (name, phone, location, category, assistance, notes, created_at)
        VALUES ('Existing Beneficiary', '0200000000', 'Accra', 'Student', 'School fees', 'Note', '2026-09-28 21:21:49');
        """
    )
    conn.commit()
    conn.close()
