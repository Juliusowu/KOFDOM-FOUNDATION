import unittest
from datetime import date, timedelta

from helpers import AppTestCase


class PublicPagesTests(AppTestCase):
    def test_public_pages_render(self):
        for path, marker in (
            ("/", "Changing Lives"),
            ("/about", "Our Mission"),
            ("/projects", "Our Projects"),
            ("/events", "Upcoming Events"),
            ("/donate", "Support Our Work"),
            ("/volunteer", "Become a Volunteer"),
            ("/contact", "Send Us a Message"),
        ):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            body = response.get_data(as_text=True)
            self.assertIn(marker, body, path)
            self.assertIn("KOFDOM", body, path)
            self.assertIn('name="viewport"', body, path)

    def test_meta_description_and_open_graph_tags_present(self):
        body = self.client.get("/").get_data(as_text=True)
        self.assertIn('<meta name="description"', body)
        self.assertIn('property="og:title"', body)
        self.assertIn('property="og:description"', body)
        self.assertIn('rel="icon"', body)

    def test_accessibility_basics(self):
        body = self.client.get("/donate").get_data(as_text=True)
        self.assertIn('class="skip-link"', body)
        self.assertIn('for="donor-name"', body)
        self.assertIn('id="donor-name"', body)
        self.assertIn('aria-label="Main navigation"', body)

    def test_footer_quick_links_are_real_links(self):
        body = self.client.get("/").get_data(as_text=True)
        for href in ('href="/about"', 'href="/projects"', 'href="/volunteer"', 'href="/donate"', 'href="/contact"'):
            self.assertIn(href, body)

    def test_contact_details_are_consistent_everywhere(self):
        email = self.app.config["CONTACT_EMAIL"]
        phone = self.app.config["CONTACT_PHONE"]
        for path in ("/contact", "/"):
            body = self.client.get(path).get_data(as_text=True)
            self.assertIn(email, body, path)
            self.assertIn(phone, body, path)
        contact_body = self.client.get("/contact").get_data(as_text=True)
        self.assertGreaterEqual(contact_body.count(email), 2)
        self.assertGreaterEqual(contact_body.count(phone), 2)
        self.assertNotIn("+233 XX XXX XXXX", self.client.get("/").get_data(as_text=True))
        self.assertNotIn("+233 XX XXX XXXX", self.client.get("/contact").get_data(as_text=True))

    def test_favicon_robots_and_sitemap(self):
        with self.client.get("/favicon.ico") as favicon:
            self.assertEqual(favicon.status_code, 200)
            self.assertGreater(len(favicon.data), 0)

        robots = self.client.get("/robots.txt")
        self.assertEqual(robots.status_code, 200)
        text = robots.get_data(as_text=True)
        self.assertIn("Disallow: /admin", text)
        self.assertIn("Sitemap:", text)

        sitemap = self.client.get("/sitemap.xml")
        self.assertEqual(sitemap.status_code, 200)
        xml = sitemap.get_data(as_text=True)
        self.assertIn("<urlset", xml)
        self.assertIn("/projects", xml)
        self.assertIn("/donate", xml)

    def test_custom_404_and_405_pages(self):
        response = self.client.get("/this-page-does-not-exist")
        self.assertEqual(response.status_code, 404)
        body = response.get_data(as_text=True)
        self.assertIn("Page Not Found", body)
        self.assertIn("Return to Home", body)

        response = self.client.get("/admin/logout")
        self.assertEqual(response.status_code, 405)
        self.assertIn("Method Not Allowed", response.get_data(as_text=True))

    def test_donate_page_preselects_project(self):
        project_id = self.scalar("SELECT id FROM projects ORDER BY id LIMIT 1")
        body = self.client.get(f"/donate?project_id={project_id}").get_data(as_text=True)
        self.assertRegex(body, rf'<option value="{project_id}" selected>')


class PublicDataTests(AppTestCase):
    def test_home_stats_use_single_beneficiary_definition(self):
        # Default seed projects claim 35 + 120 beneficiaries.
        body = self.client.get("/").get_data(as_text=True)
        self.assertIn("155", body)
        self.assertIn("Beneficiaries Reached", body)
        self.assertIn("GHS 0.00", body)

    def test_home_confirmed_total_only_counts_confirmed_donations(self):
        self.insert_donation(amount_pesewas=500000, status="Confirmed")
        self.insert_donation(amount_pesewas=250000, status="Pending")
        self.insert_donation(amount_pesewas=9900, status="Rejected")
        body = self.client.get("/").get_data(as_text=True)
        self.assertIn("GHS 5,000.00", body)
        self.assertNotIn("GHS 2,500.00", body)

    def test_project_progress_uses_offline_plus_confirmed_linked_donations(self):
        project_id = self.scalar("SELECT id FROM projects ORDER BY id LIMIT 1")
        self.insert_donation(
            amount_pesewas=500000, status="Confirmed", project_id=project_id
        )
        self.insert_donation(
            amount_pesewas=250000, status="Pending", project_id=project_id
        )
        self.insert_donation(
            amount_pesewas=100000, status="Rejected", project_id=project_id
        )

        body = self.client.get("/projects").get_data(as_text=True)
        # Seed project target is GHS 20,000.00; only the confirmed GHS 5,000 counts.
        self.assertIn("GHS 5,000.00", body)
        self.assertIn("GHS 20,000.00", body)
        self.assertNotIn("GHS 2,500.00", body)
        self.assertNotIn("GHS 7,500.00", body)

    def test_upcoming_and_past_events_are_separated(self):
        today = date.today()
        future = (today + timedelta(days=10)).isoformat()
        past = (today - timedelta(days=10)).isoformat()
        self.execute(
            "INSERT INTO events (title, description, event_date, location, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            ("Future Community Day", "desc", future, "Accra", "2026-01-01 00:00:00"),
        )
        self.execute(
            "INSERT INTO events (title, description, event_date, location, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            ("Past Fundraiser", "desc", past, "Kumasi", "2026-01-01 00:00:00"),
        )

        body = self.client.get("/events").get_data(as_text=True)
        upcoming_part, past_part = body.split("Past Events", 1)
        self.assertIn("Future Community Day", upcoming_part)
        self.assertNotIn("Past Fundraiser", upcoming_part)
        self.assertIn("Past Fundraiser", past_part)
        self.assertNotIn("Future Community Day", past_part)


if __name__ == "__main__":
    unittest.main()
