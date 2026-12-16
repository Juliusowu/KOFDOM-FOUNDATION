import unittest
from datetime import date, timedelta

from helpers import AppTestCase


class BeneficiaryCrudTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.login_ok()

    def test_add_beneficiary_valid_and_invalid(self):
        # Missing name is rejected server-side.
        response = self.post("/admin/beneficiaries", {"name": ""})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM beneficiaries"), 0)

        data = {
            "name": "Kofi Mensah",
            "phone": "0200000000",
            "location": "Accra",
            "category": "Student",
            "assistance": "School fees",
            "notes": "Term 1",
        }
        response = self.post("/admin/beneficiaries", data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM beneficiaries"), 1)
        row = self.query("SELECT * FROM beneficiaries")[0]
        self.assertEqual(row["name"], "Kofi Mensah")
        self.assertEqual(row["location"], "Accra")

        body = self.client.get("/admin/beneficiaries").get_data(as_text=True)
        self.assertIn("Kofi Mensah", body)
        self.assertIn("School fees", body)

    def test_edit_and_delete_beneficiary(self):
        self.post(
            "/admin/beneficiaries",
            {"name": "Original Name", "location": "Accra", "category": "Family"},
        )
        item_id = self.scalar("SELECT id FROM beneficiaries")

        edit_page = self.client.get(f"/admin/beneficiaries/{item_id}/edit")
        self.assertEqual(edit_page.status_code, 200)
        self.assertIn("Original Name", edit_page.get_data(as_text=True))

        self.post(
            f"/admin/beneficiaries/{item_id}/edit",
            {"name": "", "location": "Accra"},
        )
        self.assertEqual(
            self.scalar("SELECT name FROM beneficiaries"), "Original Name"
        )

        self.post(
            f"/admin/beneficiaries/{item_id}/edit",
            {
                "name": "Updated Name",
                "phone": "0244123456",
                "location": "Kumasi",
                "category": "Elderly",
                "assistance": "Medical support",
                "notes": "Updated",
            },
        )
        row = self.query("SELECT * FROM beneficiaries WHERE id = ?", (item_id,))[0]
        self.assertEqual(row["name"], "Updated Name")
        self.assertEqual(row["location"], "Kumasi")

        self.post(f"/admin/beneficiaries/{item_id}/delete")
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM beneficiaries"), 0)

        response = self.post(
            f"/admin/beneficiaries/{item_id}/delete", follow_redirects=True
        )
        self.assertIn("Beneficiary not found", response.get_data(as_text=True))

    def test_beneficiary_search(self):
        self.post("/admin/beneficiaries", {"name": "Ama Serwaa", "location": "Tamale"})
        self.post("/admin/beneficiaries", {"name": "Kwame Boateng", "location": "Accra"})
        body = self.client.get("/admin/beneficiaries?q=Tamale").get_data(as_text=True)
        self.assertIn("Ama Serwaa", body)
        self.assertNotIn("Kwame Boateng", body)

    def test_beneficiary_not_found_redirect(self):
        response = self.client.get("/admin/beneficiaries/999999/edit")
        self.assertEqual(response.status_code, 302)


class ProjectCrudTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.login_ok()

    def test_invalid_project_input_does_not_crash(self):
        before = self.scalar("SELECT COUNT(*) FROM projects")
        bad_payloads = [
            {"name": "Bad 1", "target": "abc", "beneficiaries": "0", "status": "Active"},
            {"name": "Bad 2", "target": "1000", "beneficiaries": "abc", "status": "Active"},
            {"name": "Bad 3", "target": "-50", "beneficiaries": "-3", "raised": "-1", "status": "Active"},
            {"name": "Bad 4", "target": "inf", "beneficiaries": "0", "status": "Active"},
            {"name": "Bad 5", "target": "1000", "beneficiaries": "0", "status": "Weird"},
            {"name": "", "target": "1000", "beneficiaries": "0", "status": "Active"},
        ]
        for payload in bad_payloads:
            response = self.post("/admin/projects", payload)
            self.assertEqual(response.status_code, 302, payload)
            self.assertEqual(
                self.scalar("SELECT COUNT(*) FROM projects"), before, payload
            )
        # The database connection must still work afterwards.
        self.assertEqual(self.client.get("/admin/projects").status_code, 200)

    def test_add_edit_and_delete_project(self):
        response = self.post(
            "/admin/projects",
            {
                "name": "Clean Water Initiative",
                "description": "Boreholes for rural communities.",
                "target": "1500.50",
                "raised": "200",
                "beneficiaries": "10",
                "status": "Upcoming",
            },
        )
        self.assertEqual(response.status_code, 302)
        row = self.query("SELECT * FROM projects WHERE name = ?", ("Clean Water Initiative",))[0]
        self.assertEqual(row["target_pesewas"], 150050)
        self.assertEqual(row["raised_pesewas"], 20000)
        self.assertEqual(row["beneficiaries"], 10)
        self.assertEqual(row["status"], "Upcoming")
        project_id = row["id"]

        body = self.client.get("/admin/projects").get_data(as_text=True)
        self.assertIn("Clean Water Initiative", body)
        self.assertIn("GHS 1,500.50", body)

        edit_page = self.client.get(f"/admin/projects/{project_id}/edit")
        self.assertEqual(edit_page.status_code, 200)
        self.assertIn("Clean Water Initiative", edit_page.get_data(as_text=True))

        # Invalid edit leaves the record unchanged.
        self.post(
            f"/admin/projects/{project_id}/edit",
            {"name": "Renamed", "target": "oops", "beneficiaries": "5", "status": "Active"},
        )
        self.assertEqual(
            self.scalar("SELECT name FROM projects WHERE id = ?", (project_id,)),
            "Clean Water Initiative",
        )

        self.post(
            f"/admin/projects/{project_id}/edit",
            {
                "name": "Clean Water Initiative Phase 2",
                "description": "Expanded.",
                "target": "3000",
                "raised": "500.25",
                "beneficiaries": "25",
                "status": "Active",
            },
        )
        row = self.query("SELECT * FROM projects WHERE id = ?", (project_id,))[0]
        self.assertEqual(row["name"], "Clean Water Initiative Phase 2")
        self.assertEqual(row["target_pesewas"], 300000)
        self.assertEqual(row["raised_pesewas"], 50025)
        self.assertEqual(row["beneficiaries"], 25)
        self.assertEqual(row["status"], "Active")

        self.post(f"/admin/projects/{project_id}/delete")
        self.assertEqual(
            self.scalar("SELECT COUNT(*) FROM projects WHERE id = ?", (project_id,)), 0
        )

    def test_deleting_project_unassigns_donations_without_deleting_them(self):
        project_id = self.scalar("SELECT id FROM projects ORDER BY id LIMIT 1")
        self.post(
            "/donate", self.valid_donation(project_id=str(project_id), amount="50")
        )
        donation_id = self.scalar("SELECT id FROM donations")

        self.post(f"/admin/projects/{project_id}/delete")
        row = self.query("SELECT * FROM donations WHERE id = ?", (donation_id,))[0]
        self.assertIsNone(row["project_id"])
        self.assertEqual(row["amount_pesewas"], 5000)


class EventCrudTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.login_ok()
        today = date.today()
        self.future = (today + timedelta(days=14)).isoformat()
        self.past = (today - timedelta(days=14)).isoformat()

    def test_invalid_event_dates_are_rejected(self):
        for payload in (
            {"title": "No Date", "event_date": ""},
            {"title": "Bad Date", "event_date": "2026-13-40"},
            {"title": "Bad Format", "event_date": "tomorrow"},
            {"title": "", "event_date": self.future},
        ):
            response = self.post("/admin/events", payload)
            self.assertEqual(response.status_code, 302, payload)
            self.assertEqual(self.scalar("SELECT COUNT(*) FROM events"), 0, payload)

    def test_add_edit_delete_event_and_public_filtering(self):
        self.post(
            "/admin/events",
            {
                "title": "Community Health Fair",
                "description": "Free screenings.",
                "event_date": self.future,
                "location": "Accra",
            },
        )
        self.post(
            "/admin/events",
            {
                "title": "Old Fundraiser",
                "description": "Already happened.",
                "event_date": self.past,
                "location": "Kumasi",
            },
        )
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM events"), 2)

        public_body = self.client.get("/events").get_data(as_text=True)
        upcoming_part, past_part = public_body.split("Past Events", 1)
        self.assertIn("Community Health Fair", upcoming_part)
        self.assertNotIn("Old Fundraiser", upcoming_part)
        self.assertIn("Old Fundraiser", past_part)

        event_id = self.scalar(
            "SELECT id FROM events WHERE title = ?", ("Community Health Fair",)
        )
        edit_page = self.client.get(f"/admin/events/{event_id}/edit")
        self.assertEqual(edit_page.status_code, 200)
        self.assertIn("Community Health Fair", edit_page.get_data(as_text=True))

        # Invalid edit is rejected.
        self.post(
            f"/admin/events/{event_id}/edit",
            {"title": "Edited", "event_date": "bad-date"},
        )
        self.assertEqual(
            self.scalar("SELECT title FROM events WHERE id = ?", (event_id,)),
            "Community Health Fair",
        )

        self.post(
            f"/admin/events/{event_id}/edit",
            {
                "title": "Community Health Fair 2026",
                "description": "Updated description.",
                "event_date": self.future,
                "location": "Tema",
            },
        )
        row = self.query("SELECT * FROM events WHERE id = ?", (event_id,))[0]
        self.assertEqual(row["title"], "Community Health Fair 2026")
        self.assertEqual(row["location"], "Tema")

        self.post(f"/admin/events/{event_id}/delete")
        self.assertEqual(
            self.scalar("SELECT COUNT(*) FROM events WHERE id = ?", (event_id,)), 0
        )


class VolunteerTests(AppTestCase):
    def volunteer_data(self, **overrides):
        data = {
            "name": "Efua Volunteer",
            "phone": "0201111111",
            "email": "efua@example.com",
            "skills": "Teaching",
            "availability": "Weekends",
        }
        data.update(overrides)
        return data

    def test_public_volunteer_validation(self):
        for case in (
            {"name": ""},
            {"email": "not-an-email"},
            {"name": "x" * 121},
            {"availability": "Never"},
        ):
            response = self.post("/volunteer", self.volunteer_data(**case))
            self.assertEqual(response.status_code, 302, case)
            self.assertEqual(self.scalar("SELECT COUNT(*) FROM volunteers"), 0, case)

    def test_public_volunteer_signup_and_duplicate_prevention(self):
        response = self.post("/volunteer", self.volunteer_data(), follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "Thank you for volunteering", response.get_data(as_text=True)
        )
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM volunteers"), 1)

        # Same email in different case is a duplicate.
        response = self.post(
            "/volunteer",
            self.volunteer_data(name="Different Name", email="EFUA@EXAMPLE.COM"),
            follow_redirects=True,
        )
        self.assertIn("already registered", response.get_data(as_text=True))
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM volunteers"), 1)

        # A different email is accepted.
        self.post(
            "/volunteer",
            self.volunteer_data(name="Another Person", email="other@example.com"),
        )
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM volunteers"), 2)

    def test_volunteer_duplicate_without_email_by_name_and_phone(self):
        data = self.volunteer_data(email="", name="No Email Person", phone="0209999999")
        self.post("/volunteer", data)
        self.post("/volunteer", data)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM volunteers"), 1)

    def test_admin_volunteer_edit_delete_and_search(self):
        self.post("/volunteer", self.volunteer_data())
        self.post("/volunteer", self.volunteer_data(name="Other", email="other@example.com"))
        self.login_ok()

        body = self.client.get("/admin/volunteers").get_data(as_text=True)
        self.assertIn("Efua Volunteer", body)

        body = self.client.get("/admin/volunteers?q=other@example.com").get_data(as_text=True)
        self.assertIn("Other", body)
        self.assertNotIn("Efua Volunteer", body)

        volunteer_id = self.scalar(
            "SELECT id FROM volunteers WHERE email = ?", ("efua@example.com",)
        )
        edit_page = self.client.get(f"/admin/volunteers/{volunteer_id}/edit")
        self.assertEqual(edit_page.status_code, 200)

        # Invalid email on edit is rejected.
        self.post(
            f"/admin/volunteers/{volunteer_id}/edit",
            self.volunteer_data(email="bad-email"),
        )
        self.assertEqual(
            self.scalar("SELECT email FROM volunteers WHERE id = ?", (volunteer_id,)),
            "efua@example.com",
        )

        self.post(
            f"/admin/volunteers/{volunteer_id}/edit",
            self.volunteer_data(name="Efua Updated", availability="Weekdays"),
        )
        row = self.query("SELECT * FROM volunteers WHERE id = ?", (volunteer_id,))[0]
        self.assertEqual(row["name"], "Efua Updated")
        self.assertEqual(row["availability"], "Weekdays")

        self.post(f"/admin/volunteers/{volunteer_id}/delete")
        self.assertEqual(
            self.scalar("SELECT COUNT(*) FROM volunteers WHERE id = ?", (volunteer_id,)),
            0,
        )


class ContactMessageTests(AppTestCase):
    def message_data(self, **overrides):
        data = {
            "name": "Yaw Mensah",
            "email": "yaw@example.com",
            "phone": "0202222222",
            "subject": "Partnership enquiry",
            "body": "Hello, I would like to partner with your foundation.",
        }
        data.update(overrides)
        return data

    def test_contact_form_validation(self):
        for case in (
            {"name": ""},
            {"email": ""},
            {"email": "bad"},
            {"body": ""},
            {"name": "x" * 121},
            {"body": "x" * 5001},
        ):
            response = self.post("/contact", self.message_data(**case))
            self.assertEqual(response.status_code, 302, case)
            self.assertEqual(self.scalar("SELECT COUNT(*) FROM messages"), 0, case)

    def test_contact_message_saved_and_managed_by_admin(self):
        response = self.post("/contact", self.message_data(), follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Thank you for your message", response.get_data(as_text=True))
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM messages"), 1)

        self.login_ok()
        body = self.client.get("/admin/messages").get_data(as_text=True)
        self.assertIn("Partnership enquiry", body)
        self.assertIn("Yaw Mensah", body)

        body = self.client.get("/admin/messages?q=partnership").get_data(as_text=True)
        self.assertIn("Yaw Mensah", body)

        message_id = self.scalar("SELECT id FROM messages")
        self.post(f"/admin/messages/{message_id}/toggle")
        self.assertEqual(
            self.scalar("SELECT handled FROM messages WHERE id = ?", (message_id,)), 1
        )
        self.post(f"/admin/messages/{message_id}/toggle")
        self.assertEqual(
            self.scalar("SELECT handled FROM messages WHERE id = ?", (message_id,)), 0
        )

        self.post(f"/admin/messages/{message_id}/delete")
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM messages"), 0)

    def test_dashboard_shows_unread_message_count(self):
        self.post("/contact", self.message_data())
        self.login_ok()
        body = self.client.get("/admin").get_data(as_text=True)
        self.assertIn("Unread Messages", body)


class XssEscapingTests(AppTestCase):
    def test_user_content_is_escaped_in_admin_views(self):
        payload = "<script>alert(1)</script>"
        self.post(
            "/volunteer",
            {
                "name": payload,
                "email": "xss@example.com",
                "availability": "Both",
            },
        )
        self.login_ok()

        body = self.client.get("/admin/volunteers").get_data(as_text=True)
        self.assertNotIn(payload, body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", body)

    def test_message_content_is_escaped_in_admin_view(self):
        payload = "<script>alert(1)</script>"
        self.post(
            "/contact",
            {
                "name": payload,
                "email": "xss@example.com",
                "subject": payload,
                "body": payload,
            },
        )
        self.login_ok()
        body = self.client.get("/admin/messages").get_data(as_text=True)
        self.assertNotIn(payload, body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", body)


if __name__ == "__main__":
    unittest.main()
