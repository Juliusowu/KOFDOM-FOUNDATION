import re
import unittest

from helpers import AppTestCase, REF_RE

from kofdom.money import format_pesewas, parse_amount_to_pesewas


class MoneyParsingTests(unittest.TestCase):
    def test_valid_amounts(self):
        cases = {
            "100": 10000,
            "1500.50": 150050,
            "0.01": 1,
            " 42.5 ": 4250,
            "10.005": 1001,  # rounds half up to 10.01
        }
        for raw, expected in cases.items():
            pesewas, error = parse_amount_to_pesewas(raw)
            self.assertIsNone(error, raw)
            self.assertEqual(pesewas, expected, raw)

    def test_invalid_amounts(self):
        for raw in (None, "", "  ", "abc", "nan", "NaN", "inf", "-inf", "Infinity",
                    "0", "-5", "1e400", "0.001", "1,000", "12abc"):
            pesewas, error = parse_amount_to_pesewas(raw)
            self.assertIsNone(pesewas, raw)
            self.assertIsNotNone(error, raw)

    def test_formatting(self):
        self.assertEqual(format_pesewas(500000), "5,000.00")
        self.assertEqual(format_pesewas(150050), "1,500.50")
        self.assertEqual(format_pesewas(1), "0.01")
        self.assertEqual(format_pesewas(0), "0.00")
        self.assertEqual(format_pesewas(None), "0.00")


class DonationFormTests(AppTestCase):
    def test_valid_donation_is_recorded_as_pending(self):
        response = self.post("/donate", self.valid_donation())
        self.assertEqual(response.status_code, 302)
        location = response.headers["Location"]
        self.assertIn("/donate?ref=", location)

        reference = location.split("ref=")[1]
        self.assertRegex(reference, REF_RE)

        rows = self.query("SELECT * FROM donations")
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["donor_name"], "Ama Mensah")
        self.assertEqual(row["amount_pesewas"], 10000)
        self.assertEqual(row["status"], "Pending")
        self.assertEqual(row["reference"], reference)
        self.assertIsNone(row["project_id"])

    def test_receipt_page_shows_reference_and_payment_instructions(self):
        response = self.post("/donate", self.valid_donation())
        receipt = self.client.get(response.headers["Location"])
        self.assertEqual(receipt.status_code, 200)
        body = receipt.get_data(as_text=True)
        reference = response.headers["Location"].split("ref=")[1]
        self.assertIn(reference, body)
        self.assertIn("Pending", body)
        self.assertIn(self.app.config["MOMO_NUMBER"], body)
        self.assertIn(self.app.config["MOMO_NAME"], body)
        self.assertIn("recorded successfully", body)

    def test_invalid_receipt_reference_is_ignored(self):
        body = self.client.get("/donate?ref=<script>alert(1)</script>").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", body)
        self.assertNotIn("Your reference number", body)

    def test_donation_can_be_linked_to_a_project(self):
        project_id = self.scalar("SELECT id FROM projects ORDER BY id LIMIT 1")
        response = self.post("/donate", self.valid_donation(project_id=str(project_id)))
        self.assertEqual(response.status_code, 302)
        row = self.query("SELECT project_id FROM donations")[0]
        self.assertEqual(row["project_id"], project_id)

    def test_two_donations_in_same_second_get_unique_references(self):
        first = self.post("/donate", self.valid_donation(name="First Donor"))
        second = self.post("/donate", self.valid_donation(name="Second Donor"))
        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 302)
        refs = [r["reference"] for r in self.query("SELECT reference FROM donations")]
        self.assertEqual(len(refs), 2)
        self.assertEqual(len(set(refs)), 2)
        for ref in refs:
            self.assertRegex(ref, REF_RE)

    def test_invalid_submissions_are_rejected_without_saving(self):
        invalid_cases = [
            {"name": ""},
            {"name": "x" * 121},
            {"email": "not-an-email"},
            {"phone": "1" * 41},
            {"amount": ""},
            {"amount": "abc"},
            {"amount": "0"},
            {"amount": "-5"},
            {"amount": "nan"},
            {"amount": "inf"},
            {"amount": "-inf"},
            {"amount": "1e400"},
            {"amount": "0.001"},
            {"purpose": "Not A Purpose"},
            {"payment_method": "Bitcoin"},
            {"project_id": "abc"},
            {"project_id": "999999"},
        ]
        for case in invalid_cases:
            response = self.post("/donate", self.valid_donation(**case))
            self.assertEqual(response.status_code, 302, case)
            self.assertEqual(
                self.scalar("SELECT COUNT(*) FROM donations"), 0, case
            )

    def test_nan_amount_does_not_wedge_database(self):
        # Regression: posting amount=nan used to raise and leave the SQLite
        # write lock held, breaking every later request.
        bad = self.post("/donate", self.valid_donation(amount="nan"))
        self.assertEqual(bad.status_code, 302)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM donations"), 0)

        bad_inf = self.post("/donate", self.valid_donation(amount="inf"))
        self.assertEqual(bad_inf.status_code, 302)

        good = self.post("/donate", self.valid_donation())
        self.assertEqual(good.status_code, 302)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM donations"), 1)

    def test_amount_is_rounded_to_pesewas(self):
        response = self.post("/donate", self.valid_donation(amount="1500.50"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.scalar("SELECT amount_pesewas FROM donations"), 150050
        )


class AdminDonationManagementTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.project_id = self.scalar("SELECT id FROM projects ORDER BY id LIMIT 1")
        self.post(
            "/donate",
            self.valid_donation(amount="250", project_id=str(self.project_id)),
        )
        self.donation_id = self.scalar("SELECT id FROM donations")

    def test_confirm_donation_updates_project_total_and_homepage(self):
        self.login_ok()
        response = self.post(f"/admin/donations/{self.donation_id}/confirm")
        self.assertEqual(response.status_code, 302)

        self.assertEqual(
            self.scalar(
                "SELECT status FROM donations WHERE id = ?", (self.donation_id,)
            ),
            "Confirmed",
        )

        projects_page = self.client.get("/projects").get_data(as_text=True)
        self.assertIn("GHS 250.00", projects_page)
        self.assertIn("GHS 250.00", self.client.get("/").get_data(as_text=True))

        # Confirming again is harmless and keeps the donation counted once.
        response = self.post(
            f"/admin/donations/{self.donation_id}/confirm",
            follow_redirects=True,
        )
        self.assertIn("already confirmed", response.get_data(as_text=True))
        self.assertIn("GHS 250.00", self.client.get("/projects").get_data(as_text=True))

    def test_reject_donation_excludes_it_from_totals(self):
        self.login_ok()
        response = self.post(f"/admin/donations/{self.donation_id}/reject")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.scalar(
                "SELECT status FROM donations WHERE id = ?", (self.donation_id,)
            ),
            "Rejected",
        )
        self.assertNotIn("GHS 250.00", self.client.get("/projects").get_data(as_text=True))

        response = self.post(
            f"/admin/donations/{self.donation_id}/reject",
            follow_redirects=True,
        )
        self.assertIn("already rejected", response.get_data(as_text=True))

    def test_confirming_unknown_donation_reports_not_found(self):
        self.login_ok()
        response = self.post("/admin/donations/999999/confirm", follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Donation not found", response.get_data(as_text=True))

    def test_delete_donation(self):
        self.login_ok()
        response = self.post(f"/admin/donations/{self.donation_id}/delete")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM donations"), 0)

        response = self.post(
            f"/admin/donations/{self.donation_id}/delete", follow_redirects=True
        )
        self.assertIn("Donation not found", response.get_data(as_text=True))

    def test_admin_donations_search_and_status_filter(self):
        self.login_ok()
        self.insert_donation(donor_name="Alice Unique", status="Confirmed", amount_pesewas=12345)
        self.insert_donation(donor_name="Bob Different", status="Pending", amount_pesewas=54321)

        body = self.client.get("/admin/donations?q=Alice").get_data(as_text=True)
        self.assertIn("Alice Unique", body)
        self.assertNotIn("Bob Different", body)

        body = self.client.get("/admin/donations?status=Confirmed").get_data(as_text=True)
        self.assertIn("Alice Unique", body)
        self.assertNotIn("Bob Different", body)

        body = self.client.get("/admin/donations?status=Pending").get_data(as_text=True)
        self.assertNotIn("Alice Unique", body)
        self.assertIn("Bob Different", body)

    def test_admin_donations_show_project_and_amount(self):
        self.login_ok()
        body = self.client.get("/admin/donations").get_data(as_text=True)
        self.assertIn("Education Support Program", body)
        self.assertIn("GHS 250.00", body)
        self.assertIn("Confirm", body)

    def test_pagination_of_admin_donations(self):
        for i in range(12):
            self.insert_donation(
                donor_name=f"Paged Donor {i}",
                reference=f"PAGE-{i:02d}",
            )
        self.login_ok()

        page1 = self.client.get("/admin/donations").get_data(as_text=True)
        self.assertEqual(page1.count("PAGE-"), 10)
        self.assertIn("Page 1 of 2", page1)

        page2 = self.client.get("/admin/donations?page=2").get_data(as_text=True)
        self.assertEqual(page2.count("PAGE-"), 2)
        self.assertIn("Page 2 of 2", page2)


if __name__ == "__main__":
    unittest.main()
