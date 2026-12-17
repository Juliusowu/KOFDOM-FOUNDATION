import { afterEach, beforeEach, describe, test } from "node:test";
import assert from "node:assert/strict";

import { createTestContext, REF_RE } from "./helpers.js";

describe("Public pages and data", () => {
  let ctx;
  beforeEach(async () => {
    ctx = await createTestContext();
  });
  afterEach(async () => {
    await ctx.close();
  });

  test("public pages render expected content", async () => {
    const pages = [
      ["/", "Changing Lives"],
      ["/about", "Our Mission"],
      ["/projects", "Our Projects"],
      ["/events", "Upcoming Events"],
      ["/donate", "Support Our Work"],
      ["/volunteer", "Become a Volunteer"],
      ["/contact", "Send Us a Message"],
    ];
    for (const [pagePath, marker] of pages) {
      const response = await ctx.client.get(pagePath);
      assert.equal(response.status, 200, pagePath);
      assert.ok(response.text.includes(marker), pagePath);
      assert.ok(response.text.includes("KOFDOM"), pagePath);
      assert.ok(response.text.includes('name="viewport"'), pagePath);
    }
  });

  test("meta description, open graph tags and favicon present", async () => {
    const response = await ctx.client.get("/");
    assert.ok(response.text.includes('<meta name="description"'));
    assert.ok(response.text.includes('property="og:title"'));
    assert.ok(response.text.includes('property="og:description"'));
    assert.ok(response.text.includes('rel="icon"'));
  });

  test("accessibility basics on donate page", async () => {
    const response = await ctx.client.get("/donate");
    assert.ok(response.text.includes('class="skip-link"'));
    assert.ok(response.text.includes('for="donor-name"'));
    assert.ok(response.text.includes('id="donor-name"'));
    assert.ok(response.text.includes('aria-label="Main navigation"'));
  });

  test("footer quick links are real links", async () => {
    const body = (await ctx.client.get("/")).text;
    for (const href of [
      'href="/about"',
      'href="/projects"',
      'href="/volunteer"',
      'href="/donate"',
      'href="/contact"',
    ]) {
      assert.ok(body.includes(href), href);
    }
  });

  test("contact details are consistent", async () => {
    const email = ctx.config.contactEmail;
    const phone = ctx.config.contactPhone;
    for (const pagePath of ["/contact", "/"]) {
      const body = (await ctx.client.get(pagePath)).text;
      assert.ok(body.includes(email), pagePath);
      assert.ok(body.includes(phone), pagePath);
    }
    const contactBody = (await ctx.client.get("/contact")).text;
    assert.ok(contactBody.split(email).length - 1 >= 2);
    assert.ok(contactBody.split(phone).length - 1 >= 2);
    const homeBody = (await ctx.client.get("/")).text;
    for (const body of [homeBody, contactBody]) {
      assert.ok(!body.includes("+233 XX XXX XXXX"));
    }
  });

  test("favicon, robots.txt and sitemap.xml", async () => {
    const favicon = await ctx.client.get("/favicon.ico").buffer(true).parse((res, cb) => {
      const chunks = [];
      res.on("data", (chunk) => chunks.push(chunk));
      res.on("end", () => cb(null, Buffer.concat(chunks)));
    });
    assert.equal(favicon.status, 200);
    assert.ok(favicon.body.length > 0);

    const robots = await ctx.client.get("/robots.txt");
    assert.equal(robots.status, 200);
    assert.ok(robots.text.includes("Disallow: /admin"));
    assert.ok(robots.text.includes("Sitemap:"));

    const sitemap = await ctx.client.get("/sitemap.xml");
    assert.equal(sitemap.status, 200);
    assert.ok(sitemap.text.includes("<urlset"));
    assert.ok(sitemap.text.includes("/projects"));
    assert.ok(sitemap.text.includes("/donate"));
  });

  test("custom 404 and 405 pages", async () => {
    const notFound = await ctx.client.get("/this-page-does-not-exist");
    assert.equal(notFound.status, 404);
    assert.ok(notFound.text.includes("Page Not Found"));
    assert.ok(notFound.text.includes("Return to Home"));

    const methodNotAllowed = await ctx.client.get("/admin/logout");
    assert.equal(methodNotAllowed.status, 405);
    assert.ok(methodNotAllowed.text.includes("Method Not Allowed"));
  });

  test("donate page preselects project", async () => {
    const projectId = await ctx.scalar("SELECT id FROM projects ORDER BY id LIMIT 1");
    const body = (await ctx.client.get(`/donate?project_id=${projectId}`)).text;
    assert.ok(body.includes(`<option value="${projectId}" selected>`));
  });

  test("home stats use beneficiary definition and only confirmed donations", async () => {
    let body = (await ctx.client.get("/")).text;
    assert.ok(body.includes("155"));
    assert.ok(body.includes("Beneficiaries Reached"));
    assert.ok(body.includes("GHS 0.00"));

    await ctx.insertDonation({ amount_pesewas: 500000, status: "Confirmed" });
    await ctx.insertDonation({ amount_pesewas: 250000, status: "Pending" });
    await ctx.insertDonation({ amount_pesewas: 9900, status: "Rejected" });
    body = (await ctx.client.get("/")).text;
    assert.ok(body.includes("GHS 5,000.00"));
    assert.ok(!body.includes("GHS 2,500.00"));
  });

  test("project progress uses offline plus confirmed linked donations", async () => {
    const projectId = await ctx.scalar("SELECT id FROM projects ORDER BY id LIMIT 1");
    await ctx.insertDonation({
      amount_pesewas: 500000,
      status: "Confirmed",
      project_id: projectId,
    });
    await ctx.insertDonation({
      amount_pesewas: 250000,
      status: "Pending",
      project_id: projectId,
    });
    await ctx.insertDonation({
      amount_pesewas: 100000,
      status: "Rejected",
      project_id: projectId,
    });
    const body = (await ctx.client.get("/projects")).text;
    assert.ok(body.includes("GHS 5,000.00"));
    assert.ok(body.includes("GHS 20,000.00"));
    assert.ok(!body.includes("GHS 2,500.00"));
    assert.ok(!body.includes("GHS 7,500.00"));
    // 25% of GHS 20,000 target.
    assert.ok(body.includes('aria-valuenow="25"'));
    assert.ok(body.includes("width: 25.0%"));
  });

  test("upcoming and past events are separated", async () => {
    const today = new Date();
    const fmt = (d) => {
      const pad = (n) => String(n).padStart(2, "0");
      return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
    };
    const future = new Date(today.getTime() + 10 * 86400000);
    const past = new Date(today.getTime() - 10 * 86400000);
    await ctx.execute(
      `INSERT INTO events (title, description, event_date, location, created_at)
       VALUES ($1, $2, $3, $4, $5)`,
      ["Future Community Day", "desc", fmt(future), "Accra", "2026-01-01 00:00:00"]
    );
    await ctx.execute(
      `INSERT INTO events (title, description, event_date, location, created_at)
       VALUES ($1, $2, $3, $4, $5)`,
      ["Past Fundraiser", "desc", fmt(past), "Kumasi", "2026-01-01 00:00:00"]
    );
    const body = (await ctx.client.get("/events")).text;
    const [upcomingPart, pastPart] = body.split("Past Events");
    assert.ok(upcomingPart.includes("Future Community Day"));
    assert.ok(!upcomingPart.includes("Past Fundraiser"));
    assert.ok(pastPart.includes("Past Fundraiser"));
    assert.ok(!pastPart.includes("Future Community Day"));
  });
});

describe("Public forms", () => {
  let ctx;
  beforeEach(async () => {
    ctx = await createTestContext();
  });
  afterEach(async () => {
    await ctx.close();
  });

  test("donation is recorded as pending with reference and receipt", async () => {
    const response = await ctx.post("/donate", ctx.validDonation());
    assert.equal(response.status, 302);
    assert.ok(response.headers.location.includes("/donate?ref="));
    const reference = decodeURIComponent(
      response.headers.location.split("ref=")[1]
    );
    assert.match(reference, /^KFD-\d{14}(-[0-9A-F]{4})?$/);
    const refs = await ctx.query("SELECT * FROM donations");
    assert.equal(refs.length, 1);
    assert.equal(refs[0].donor_name, "Ama Mensah");
    assert.equal(refs[0].amount_pesewas, 10000);
    assert.equal(refs[0].status, "Pending");
    assert.equal(refs[0].reference, reference);
    assert.equal(refs[0].project_id, null);

    const receipt = await ctx.client.get(response.headers.location);
    assert.equal(receipt.status, 200);
    assert.ok(receipt.text.includes(reference));
    assert.ok(receipt.text.includes("Pending"));
    assert.ok(receipt.text.includes(ctx.config.momoNumber));
    assert.ok(receipt.text.includes(ctx.config.momoName));
    assert.ok(receipt.text.includes("recorded successfully"));
  });

  test("invalid receipt reference is ignored and escaped", async () => {
    const body = (await ctx.client.get("/donate?ref=<script>alert(1)</script>")).text;
    assert.ok(!body.includes("<script>alert(1)</script>"));
    assert.ok(!body.includes("Your reference number"));
  });

  test("donation can be linked to a project", async () => {
    const projectId = await ctx.scalar("SELECT id FROM projects ORDER BY id LIMIT 1");
    const response = await ctx.post(
      "/donate",
      ctx.validDonation({ project_id: String(projectId) })
    );
    assert.equal(response.status, 302);
    const row = (await ctx.query("SELECT project_id FROM donations"))[0];
    assert.equal(row.project_id, projectId);
  });

  test("two donations in same second get unique references", async () => {
    const first = await ctx.post("/donate", ctx.validDonation({ name: "First Donor" }));
    const second = await ctx.post("/donate", ctx.validDonation({ name: "Second Donor" }));
    assert.equal(first.status, 302);
    assert.equal(second.status, 302);
    const refs = (await ctx.query("SELECT reference FROM donations")).map(
      (r) => r.reference
    );
    assert.equal(refs.length, 2);
    assert.equal(new Set(refs).size, 2);
    for (const ref of refs) {
      assert.match(ref, /^KFD-\d{14}(-[0-9A-F]{4})?$/);
    }
  });

  test("invalid donations are rejected without saving", async () => {
    const invalidCases = [
      { name: "" },
      { name: "x".repeat(121) },
      { email: "not-an-email" },
      { phone: "1".repeat(41) },
      { amount: "" },
      { amount: "abc" },
      { amount: "0" },
      { amount: "-5" },
      { amount: "nan" },
      { amount: "inf" },
      { amount: "-inf" },
      { amount: "1e400" },
      { amount: "0.001" },
      { purpose: "Not A Purpose" },
      { payment_method: "Bitcoin" },
      { project_id: "abc" },
      { project_id: "999999" },
    ];
    for (const invalid of invalidCases) {
      const token = await ctx.token();
      const response = await ctx.post(
        "/donate",
        ctx.validDonation(invalid),
        { token }
      );
      assert.equal(response.status, 302, JSON.stringify(invalid));
      assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM donations"), 0,
        JSON.stringify(invalid));
    }
  });

  test("nan and inf do not wedge the database", async () => {
    const bad = await ctx.post("/donate", ctx.validDonation({ amount: "nan" }));
    assert.equal(bad.status, 302);
    assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM donations"), 0);
    const badInf = await ctx.post("/donate", ctx.validDonation({ amount: "inf" }));
    assert.equal(badInf.status, 302);
    const good = await ctx.post("/donate", ctx.validDonation());
    assert.equal(good.status, 302);
    assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM donations"), 1);
  });

  test("amount is rounded to pesewas", async () => {
    const response = await ctx.post(
      "/donate",
      ctx.validDonation({ amount: "1500.50" })
    );
    assert.equal(response.status, 302);
    assert.equal(
      await ctx.scalar("SELECT amount_pesewas FROM donations"),
      150050
    );
  });
});

describe("Volunteer and contact forms", () => {
  let ctx;
  beforeEach(async () => {
    ctx = await createTestContext();
  });
  afterEach(async () => {
    await ctx.close();
  });

  const volunteerData = (overrides = {}) => ({
    name: "Efua Volunteer",
    phone: "0201111111",
    email: "efua@example.com",
    skills: "Teaching",
    availability: "Weekends",
    ...overrides,
  });

  test("public volunteer validation", async () => {
    for (const invalid of [
      { name: "" },
      { email: "not-an-email" },
      { name: "x".repeat(121) },
      { availability: "Never" },
    ]) {
      const response = await ctx.post("/volunteer", volunteerData(invalid));
      assert.equal(response.status, 302, JSON.stringify(invalid));
      assert.equal(
        await ctx.scalar("SELECT COUNT(*) AS c FROM volunteers"),
        0,
        JSON.stringify(invalid)
      );
    }
  });

  test("public volunteer signup prevents duplicates", async () => {
    let response = await ctx.post("/volunteer", volunteerData(), { follow: true });
    assert.equal(response.status, 200);
    assert.ok(response.text.includes("Thank you for volunteering"));
    assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM volunteers"), 1);

    response = await ctx.post(
      "/volunteer",
      volunteerData({ name: "Different Name", email: "EFUA@EXAMPLE.COM" }),
      { follow: true }
    );
    assert.ok(response.text.includes("already registered"));
    assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM volunteers"), 1);

    await ctx.post(
      "/volunteer",
      volunteerData({ name: "Another Person", email: "other@example.com" })
    );
    assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM volunteers"), 2);
  });

  test("volunteer duplicate without email uses name and phone", async () => {
    const data = volunteerData({
      email: "",
      name: "No Email Person",
      phone: "0209999999",
    });
    await ctx.post("/volunteer", data);
    await ctx.post("/volunteer", data);
    assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM volunteers"), 1);
  });

  const messageData = (overrides = {}) => ({
    name: "Yaw Mensah",
    email: "yaw@example.com",
    phone: "0202222222",
    subject: "Partnership enquiry",
    body: "Hello, I would like to partner with your foundation.",
    ...overrides,
  });

  test("contact form validation", async () => {
    for (const invalid of [
      { name: "" },
      { email: "" },
      { email: "bad" },
      { body: "" },
      { name: "x".repeat(121) },
      { body: "x".repeat(5001) },
    ]) {
      const response = await ctx.post("/contact", messageData(invalid));
      assert.equal(response.status, 302, JSON.stringify(invalid));
      assert.equal(
        await ctx.scalar("SELECT COUNT(*) AS c FROM messages"),
        0,
        JSON.stringify(invalid)
      );
    }
  });

  test("contact message saved and acknowledged", async () => {
    const response = await ctx.post("/contact", messageData(), { follow: true });
    assert.equal(response.status, 200);
    assert.ok(response.text.includes("Thank you for your message"));
    assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM messages"), 1);
  });
});
