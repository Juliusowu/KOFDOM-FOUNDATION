import os
import sqlite3
import unittest
from unittest.mock import patch

from helpers import AppTestCase, ROOT, make_legacy_db

from kofdom import create_app
from kofdom.db import init_db


class FreshDatabaseTests(AppTestCase):
    def test_fresh_app_has_expected_schema_and_seed_data(self):
        tables = {
            row[0]
            for row in self.query(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        for expected in (
            "donations",
            "beneficiaries",
            "volunteers",
            "projects",
            "events",
            "messages",
            "admin_users",
        ):
            self.assertIn(expected, tables)

        self.assertEqual(self.scalar("SELECT COUNT(*) FROM projects"), 2)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM admin_users"), 1)

    def test_app_works_without_running_as_main(self):
        # create_app() alone must initialise the schema (flask run / gunicorn).
        other_path = os.path.join(self.tmpdir, "factory.db")
        app = create_app(
            {"TESTING": True, "DATABASE": other_path, "SECRET_KEY": "k"}
        )
        client = app.test_client()
        response = client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"KOFDOM", response.data)

    def test_init_db_is_idempotent(self):
        used_default = init_db(
            self.db_path, admin_username="admin", admin_password="anotherpass1"
        )
        self.assertFalse(used_default)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM projects"), 2)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM admin_users"), 1)

    def test_default_admin_password_is_hashed_and_not_reseeded(self):
        path = os.path.join(self.tmpdir, "default-admin.db")
        used_default = init_db(path)
        self.assertTrue(used_default)

        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        user = conn.execute("SELECT * FROM admin_users").fetchone()
        conn.close()

        from werkzeug.security import check_password_hash

        self.assertNotEqual(user["password_hash"], "admin123")
        self.assertNotIn("admin123", user["password_hash"])
        self.assertTrue(check_password_hash(user["password_hash"], "admin123"))

        # A second call must not reset an existing admin account.
        self.assertFalse(init_db(path))

    def test_secret_key_fallback_is_random_not_hardcoded(self):
        keys = []
        env = {k: v for k, v in os.environ.items() if k != "SECRET_KEY"}
        with patch.dict(os.environ, env, clear=True):
            for name in ("a.db", "b.db"):
                app = create_app(
                    {"TESTING": False, "DATABASE": os.path.join(self.tmpdir, name)}
                )
                keys.append(app.config["SECRET_KEY"])
        self.assertNotEqual(keys[0], keys[1])
        self.assertNotIn("kofdom-foundation-secret-key", keys)
        self.assertGreaterEqual(len(keys[0]), 32)

    def test_debug_mode_is_off_by_default(self):
        env = {k: v for k, v in os.environ.items() if k != "FLASK_DEBUG"}
        with patch.dict(os.environ, env, clear=True):
            app = create_app(
                {
                    "TESTING": False,
                    "SECRET_KEY": "x",
                    "DATABASE": os.path.join(self.tmpdir, "debug.db"),
                }
            )
        self.assertFalse(app.debug)


class LegacyMigrationTests(unittest.TestCase):
    def setUp(self):
        import shutil
        import tempfile

        self.tmpdir = tempfile.mkdtemp(prefix="kofdom-legacy-")
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)
        self.db_path = os.path.join(self.tmpdir, "legacy.db")
        make_legacy_db(self.db_path)

    def test_legacy_database_is_migrated_without_losing_data(self):
        init_db(self.db_path, admin_username="admin", admin_password="migratedpass")

        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            donations = conn.execute(
                "SELECT * FROM donations ORDER BY id"
            ).fetchall()
            projects = conn.execute("SELECT * FROM projects ORDER BY id").fetchall()

            self.assertEqual(len(donations), 3)
            self.assertEqual(donations[0]["amount_pesewas"], 500000)
            self.assertEqual(donations[1]["amount_pesewas"], 1050)
            self.assertEqual(donations[2]["amount_pesewas"], 2575)
            self.assertEqual(donations[0]["status"], "Pending")
            self.assertEqual(donations[1]["status"], "Confirmed")

            references = [d["reference"] for d in donations]
            self.assertEqual(len(set(references)), 3, "Duplicate references must be deduplicated")
            self.assertIsNone(donations[0]["project_id"])

            self.assertEqual(projects[0]["target_pesewas"], 2000000)
            self.assertEqual(projects[0]["raised_pesewas"], 850000)
            self.assertEqual(projects[0]["beneficiaries"], 35)
            self.assertEqual(projects[1]["target_pesewas"], 1500000)
            self.assertEqual(projects[1]["raised_pesewas"], 600000)

            tables = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            self.assertIn("messages", tables)
            self.assertIn("admin_users", tables)
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM volunteers").fetchone()[0], 1
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM beneficiaries").fetchone()[0], 1
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM admin_users").fetchone()[0], 1
            )

            # Unique index on references exists.
            unique_ref = False
            for index in conn.execute("PRAGMA index_list(donations)"):
                if index["unique"]:
                    cols = [
                        c["name"]
                        for c in conn.execute(
                            f"PRAGMA index_info({index['name']})"
                        )
                    ]
                    if cols == ["reference"]:
                        unique_ref = True
            self.assertTrue(unique_ref)
        finally:
            conn.close()

        # Running init_db again must be a no-op and new rows keep incrementing ids.
        init_db(self.db_path)
        conn = sqlite3.connect(self.db_path)
        try:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM donations").fetchone()[0], 3
            )
            conn.execute(
                "INSERT INTO donations (donor_name, amount_pesewas, reference, status, created_at) "
                "VALUES ('Post Migration', 100, 'KFD-POST-MIGRATION', 'Pending', '2026-01-01 00:00:00')"
            )
            new_id = conn.execute(
                "SELECT id FROM donations WHERE reference = 'KFD-POST-MIGRATION'"
            ).fetchone()[0]
            self.assertGreater(new_id, 3)
        finally:
            conn.close()

    def test_migrated_app_serves_pages(self):
        app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "k",
                "ADMIN_PASSWORD": "migratedpass",
            }
        )
        client = app.test_client()
        self.assertEqual(client.get("/").status_code, 200)
        body = client.get("/projects").get_data(as_text=True)
        self.assertIn("Education Support Program", body)


class ProjectFileTests(unittest.TestCase):
    def test_required_project_files_exist(self):
        for relative in (
            "app.py",
            "requirements.txt",
            "README.md",
            "kofdom/__init__.py",
            "templates/base.html",
            "templates/admin/base.html",
            "static/style.css",
            "static/app.js",
            "static/favicon.svg",
            "static/favicon.ico",
        ):
            self.assertTrue(
                os.path.exists(os.path.join(ROOT, relative)),
                f"Missing {relative}",
            )


if __name__ == "__main__":
    unittest.main()
