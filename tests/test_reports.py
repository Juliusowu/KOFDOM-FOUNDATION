import unittest

from helpers import AppTestCase


class ReportsAndExportTests(AppTestCase):
    def setUp(self):
        super().setUp()
        project_id = self.scalar("SELECT id FROM projects ORDER BY id LIMIT 1")
        self.project_id = project_id
        self.insert_donation(
            donor_name="Confirmed Donor",
            amount_pesewas=150000,
            purpose="Education",
            status="Confirmed",
            project_id=project_id,
            created_at="2026-01-15 09:00:00",
        )
        self.insert_donation(
            donor_name="Pending Donor",
            amount_pesewas=50000,
            purpose="Health",
            status="Pending",
            created_at="2026-02-10 10:00:00",
        )
        self.insert_donation(
            donor_name="Rejected Donor",
            amount_pesewas=10000,
            purpose="Other",
            status="Rejected",
            created_at="2026-02-11 11:00:00",
        )

    def test_reports_and_exports_require_login(self):
        self.assertEqual(self.client.get("/admin/reports").status_code, 302)
        for kind in ("donations", "beneficiaries", "volunteers", "projects", "events", "messages"):
            response = self.client.get(f"/admin/export/{kind}.csv")
            self.assertEqual(response.status_code, 302, kind)
            self.assertIn("/admin/login", response.headers["Location"], kind)

    def test_reports_page_shows_status_month_purpose_and_project_totals(self):
        self.login_ok()
        response = self.client.get("/admin/reports")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)

        self.assertIn("Donation Reports", body)
        self.assertIn("GHS 1,500.00", body)  # confirmed total
        self.assertIn("GHS 500.00", body)   # pending total
        self.assertIn("GHS 100.00", body)   # rejected total
        self.assertIn("2026-01", body)
        self.assertIn("2026-02", body)
        self.assertIn("Education", body)
        self.assertIn("Education Support Program", body)

    def test_reports_page_handles_empty_database(self):
        self.execute("DELETE FROM donations")
        self.login_ok()
        response = self.client.get("/admin/reports")
        self.assertEqual(response.status_code, 200)
        self.assertIn("No donations recorded yet", response.get_data(as_text=True))

    def test_donations_csv_export(self):
        self.login_ok()
        response = self.client.get("/admin/export/donations.csv")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/csv", response.headers["Content-Type"])
        self.assertIn(
            'attachment; filename="kofdom-donations.csv"',
            response.headers["Content-Disposition"],
        )
        text = response.get_data(as_text=True)
        lines = text.strip().splitlines()
        self.assertEqual(
            lines[0],
            "id,donor_name,phone,email,amount_pesewas,purpose,payment_method,reference,status,project_id,created_at,paystack_reference,paystack_status,paystack_paid_at,gateway_response",
        )
        self.assertIn("Confirmed Donor", text)
        self.assertIn("150000", text)
        self.assertEqual(len(lines), 4)  # header + 3 rows

    def test_other_csv_exports(self):
        self.execute(
            "INSERT INTO beneficiaries (name, phone, location, category, assistance, notes, created_at) "
            "VALUES ('CSV Beneficiary', '0200000000', 'Accra', 'Student', 'Fees', 'n', '2026-01-01 00:00:00')"
        )
        self.execute(
            "INSERT INTO volunteers (name, phone, email, skills, availability, created_at) "
            "VALUES ('CSV Volunteer', '0200000001', 'csv@example.com', 'IT', 'Both', '2026-01-01 00:00:00')"
        )
        self.execute(
            "INSERT INTO events (title, description, event_date, location, created_at) "
            "VALUES ('CSV Event', 'd', '2026-12-31', 'Accra', '2026-01-01 00:00:00')"
        )
        self.execute(
            "INSERT INTO messages (name, email, phone, subject, body, handled, created_at) "
            "VALUES ('CSV Message', 'csv@example.com', '0200000002', 'Hi', 'Body', 0, '2026-01-01 00:00:00')"
        )
        self.login_ok()

        expectations = {
            "beneficiaries": "CSV Beneficiary",
            "volunteers": "CSV Volunteer",
            "projects": "Education Support Program",
            "events": "CSV Event",
            "messages": "CSV Message",
        }
        for kind, marker in expectations.items():
            response = self.client.get(f"/admin/export/{kind}.csv")
            self.assertEqual(response.status_code, 200, kind)
            self.assertIn(marker, response.get_data(as_text=True), kind)

    def test_unknown_export_kind_returns_404(self):
        self.login_ok()
        response = self.client.get("/admin/export/secrets.csv")
        self.assertEqual(response.status_code, 404)

    def test_csv_export_escapes_formula_like_values_safely(self):
        # Values containing commas/quotes are quoted by the csv module.
        self.insert_donation(
            donor_name='Doe, "Johnny"',
            reference="KFD-CSV-QUOTE",
            status="Pending",
        )
        self.login_ok()
        text = self.client.get("/admin/export/donations.csv").get_data(as_text=True)
        self.assertIn('"Doe, ""Johnny"""', text)


if __name__ == "__main__":
    unittest.main()
