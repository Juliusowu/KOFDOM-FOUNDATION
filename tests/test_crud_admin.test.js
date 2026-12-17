import { afterEach, beforeEach, describe, test } from "node:test";
import assert from "node:assert/strict";

import { createTestContext } from "./helpers.js";

describe("Admin CRUD", () => {
  let ctx;
  beforeEach(async () => {
    ctx = await createTestContext();
    await ctx.loginOk();
  });
  afterEach(async () => {
    await ctx.close();
  });

  test("beneficiary add, edit, delete and search", async () => {
    let response = await ctx.post("/admin/beneficiaries", { name: "" });
    assert.equal(response.status, 302);
    assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM beneficiaries"), 0);

    response = await ctx.post("/admin/beneficiaries", {
      name: "Kofi Mensah",
      phone: "0200000000",
      location: "Accra",
      category: "Student",
      assistance: "School fees",
      notes: "Term 1",
    });
    assert.equal(response.status, 302);
    assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM beneficiaries"), 1);
    let row = (await ctx.query("SELECT * FROM beneficiaries"))[0];
    assert.equal(row.name, "Kofi Mensah");
    assert.equal(row.location, "Accra");
    let body = (await ctx.client.get("/admin/beneficiaries")).text;
    assert.ok(body.includes("Kofi Mensah"));
    assert.ok(body.includes("School fees"));

    const itemId = row.id;
    const editPage = await ctx.client.get(`/admin/beneficiaries/${itemId}/edit`);
    assert.equal(editPage.status, 200);
    assert.ok(editPage.text.includes("Kofi Mensah"));

    await ctx.post(`/admin/beneficiaries/${itemId}/edit`, {
      name: "",
      location: "Accra",
    });
    assert.equal(
      await ctx.scalar("SELECT name FROM beneficiaries WHERE id = $1", [itemId]),
      "Kofi Mensah"
    );

    await ctx.post(`/admin/beneficiaries/${itemId}/edit`, {
      name: "Updated Name",
      phone: "0244123456",
      location: "Kumasi",
      category: "Elderly",
      assistance: "Medical support",
      notes: "Updated",
    });
    row = (
      await ctx.query("SELECT * FROM beneficiaries WHERE id = $1", [itemId])
    )[0];
    assert.equal(row.name, "Updated Name");
    assert.equal(row.location, "Kumasi");

    await ctx.post(`/admin/beneficiaries/${itemId}/delete`);
    assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM beneficiaries"), 0);
    response = await ctx.post(
      `/admin/beneficiaries/${itemId}/delete`,
      {},
      { follow: true }
    );
    assert.ok(response.text.includes("Beneficiary not found"));

    // Search.
    await ctx.post("/admin/beneficiaries", {
      name: "Ama Serwaa",
      location: "Tamale",
    });
    await ctx.post("/admin/beneficiaries", {
      name: "Kwame Boateng",
      location: "Accra",
    });
    body = (await ctx.client.get("/admin/beneficiaries?q=Tamale")).text;
    assert.ok(body.includes("Ama Serwaa"));
    assert.ok(!body.includes("Kwame Boateng"));

    // Not found redirect.
    const missing = await ctx.client.get("/admin/beneficiaries/999999/edit");
    assert.equal(missing.status, 302);
  });
});

describe("Project CRUD", () => {
  let ctx;
  beforeEach(async () => {
    ctx = await createTestContext();
    await ctx.loginOk();
  });
  afterEach(async () => {
    await ctx.close();
  });

  test("invalid project input is rejected without crashing", async () => {
    const before = await ctx.scalar("SELECT COUNT(*) AS c FROM projects");
    const badPayloads = [
      { name: "Bad 1", target: "abc", beneficiaries: "0", status: "Active" },
      { name: "Bad 2", target: "1000", beneficiaries: "abc", status: "Active" },
      {
        name: "Bad 3",
        target: "-50",
        beneficiaries: "-3",
        raised: "-1",
        status: "Active",
      },
      { name: "Bad 4", target: "inf", beneficiaries: "0", status: "Active" },
      { name: "Bad 5", target: "1000", beneficiaries: "0", status: "Weird" },
      { name: "", target: "1000", beneficiaries: "0", status: "Active" },
    ];
    for (const payload of badPayloads) {
      const response = await ctx.post("/admin/projects", payload);
      assert.equal(response.status, 302, JSON.stringify(payload));
      assert.equal(
        await ctx.scalar("SELECT COUNT(*) AS c FROM projects"),
        before,
        JSON.stringify(payload)
      );
    }
    assert.equal((await ctx.client.get("/admin/projects")).status, 200);
  });

  test("add, edit and delete project", async () => {
    let response = await ctx.post("/admin/projects", {
      name: "Clean Water Initiative",
      description: "Boreholes for rural communities.",
      target: "1500.50",
      raised: "200",
      beneficiaries: "10",
      status: "Upcoming",
    });
    assert.equal(response.status, 302);
    let row = (
      await ctx.query("SELECT * FROM projects WHERE name = $1", [
        "Clean Water Initiative",
      ])
    )[0];
    assert.equal(row.target_pesewas, 150050);
    assert.equal(row.raised_pesewas, 20000);
    assert.equal(row.beneficiaries, 10);
    assert.equal(row.status, "Upcoming");
    const projectId = row.id;

    let body = (await ctx.client.get("/admin/projects")).text;
    assert.ok(body.includes("Clean Water Initiative"));
    assert.ok(body.includes("GHS 1,500.50"));

    const editPage = await ctx.client.get(`/admin/projects/${projectId}/edit`);
    assert.equal(editPage.status, 200);
    assert.ok(editPage.text.includes("Clean Water Initiative"));
    assert.ok(editPage.text.includes('value="1500.50"'));
    assert.ok(editPage.text.includes('value="200.00"'));

    await ctx.post(`/admin/projects/${projectId}/edit`, {
      name: "Renamed",
      target: "oops",
      beneficiaries: "5",
      status: "Active",
    });
    assert.equal(
      await ctx.scalar("SELECT name FROM projects WHERE id = $1", [projectId]),
      "Clean Water Initiative"
    );

    await ctx.post(`/admin/projects/${projectId}/edit`, {
      name: "Clean Water Initiative Phase 2",
      description: "Expanded.",
      target: "3000",
      raised: "500.25",
      beneficiaries: "25",
      status: "Active",
    });
    row = (await ctx.query("SELECT * FROM projects WHERE id = $1", [projectId]))[0];
    assert.equal(row.name, "Clean Water Initiative Phase 2");
    assert.equal(row.target_pesewas, 300000);
    assert.equal(row.raised_pesewas, 50025);
    assert.equal(row.beneficiaries, 25);
    assert.equal(row.status, "Active");

    await ctx.post(`/admin/projects/${projectId}/delete`);
    assert.equal(
      await ctx.scalar("SELECT COUNT(*) AS c FROM projects WHERE id = $1", [
        projectId,
      ]),
      0
    );
  });

  test("deleting project unassigns donations without deleting them", async () => {
    const projectId = await ctx.scalar("SELECT id FROM projects ORDER BY id LIMIT 1");
    await ctx.post(
      "/donate",
      ctx.validDonation({ project_id: String(projectId), amount: "50" })
    );
    const donationId = await ctx.scalar("SELECT id FROM donations");
    await ctx.post(`/admin/projects/${projectId}/delete`);
    const row = (
      await ctx.query("SELECT * FROM donations WHERE id = $1", [donationId])
    )[0];
    assert.equal(row.project_id, null);
    assert.equal(row.amount_pesewas, 5000);
  });
});

describe("Event CRUD", () => {
  let ctx;
  let future;
  let past;
  beforeEach(async () => {
    ctx = await createTestContext();
    const fmt = (d) => {
      const pad = (n) => String(n).padStart(2, "0");
      return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
    };
    const today = new Date();
    future = fmt(new Date(today.getTime() + 14 * 86400000));
    past = fmt(new Date(today.getTime() - 14 * 86400000));
    await ctx.loginOk();
  });
  afterEach(async () => {
    await ctx.close();
  });

  test("invalid event dates are rejected", async () => {
    for (const payload of [
      { title: "No Date", event_date: "" },
      { title: "Bad Date", event_date: "2026-13-40" },
      { title: "Bad Format", event_date: "tomorrow" },
      { title: "", event_date: future },
    ]) {
      const response = await ctx.post("/admin/events", payload);
      assert.equal(response.status, 302, JSON.stringify(payload));
      assert.equal(
        await ctx.scalar("SELECT COUNT(*) AS c FROM events"),
        0,
        JSON.stringify(payload)
      );
    }
  });

  test("add, edit, delete event and public filtering", async () => {
    await ctx.post("/admin/events", {
      title: "Community Health Fair",
      description: "Free screenings.",
      event_date: future,
      location: "Accra",
    });
    await ctx.post("/admin/events", {
      title: "Old Fundraiser",
      description: "Already happened.",
      event_date: past,
      location: "Kumasi",
    });
    assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM events"), 2);

    const publicBody = (await ctx.client.get("/events")).text;
    const [upcomingPart, pastPart] = publicBody.split("Past Events");
    assert.ok(upcomingPart.includes("Community Health Fair"));
    assert.ok(!upcomingPart.includes("Old Fundraiser"));
    assert.ok(pastPart.includes("Old Fundraiser"));

    const eventId = await ctx.scalar(
      "SELECT id FROM events WHERE title = $1",
      ["Community Health Fair"]
    );
    const editPage = await ctx.client.get(`/admin/events/${eventId}/edit`);
    assert.equal(editPage.status, 200);
    assert.ok(editPage.text.includes("Community Health Fair"));

    await ctx.post(`/admin/events/${eventId}/edit`, {
      title: "Edited",
      event_date: "bad-date",
    });
    assert.equal(
      await ctx.scalar("SELECT title FROM events WHERE id = $1", [eventId]),
      "Community Health Fair"
    );

    await ctx.post(`/admin/events/${eventId}/edit`, {
      title: "Community Health Fair 2026",
      description: "Updated description.",
      event_date: future,
      location: "Tema",
    });
    let row = (await ctx.query("SELECT * FROM events WHERE id = $1", [eventId]))[0];
    assert.equal(row.title, "Community Health Fair 2026");
    assert.equal(row.location, "Tema");

    await ctx.post(`/admin/events/${eventId}/delete`);
    assert.equal(
      await ctx.scalar("SELECT COUNT(*) AS c FROM events WHERE id = $1", [eventId]),
      0
    );
  });
});

describe("Admin volunteers and messages", () => {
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

  test("admin volunteer edit, delete and search", async () => {
    await ctx.post("/volunteer", volunteerData());
    await ctx.post(
      "/volunteer",
      volunteerData({ name: "Other", email: "other@example.com" })
    );
    await ctx.loginOk();

    let body = (await ctx.client.get("/admin/volunteers")).text;
    assert.ok(body.includes("Efua Volunteer"));

    body = (
      await ctx.client.get("/admin/volunteers?q=other@example.com")
    ).text;
    assert.ok(body.includes("Other"));
    assert.ok(!body.includes("Efua Volunteer"));

    const volunteerId = await ctx.scalar(
      "SELECT id FROM volunteers WHERE email = $1",
      ["efua@example.com"]
    );
    const editPage = await ctx.client.get(`/admin/volunteers/${volunteerId}/edit`);
    assert.equal(editPage.status, 200);

    await ctx.post(
      `/admin/volunteers/${volunteerId}/edit`,
      volunteerData({ email: "bad-email" })
    );
    assert.equal(
      await ctx.scalar("SELECT email FROM volunteers WHERE id = $1", [volunteerId]),
      "efua@example.com"
    );

    await ctx.post(`/admin/volunteers/${volunteerId}/edit`, {
      ...volunteerData(),
      name: "Efua Updated",
      availability: "Weekdays",
    });
    const row = (
      await ctx.query("SELECT * FROM volunteers WHERE id = $1", [volunteerId])
    )[0];
    assert.equal(row.name, "Efua Updated");
    assert.equal(row.availability, "Weekdays");

    await ctx.post(`/admin/volunteers/${volunteerId}/delete`);
    assert.equal(
      await ctx.scalar("SELECT COUNT(*) AS c FROM volunteers WHERE id = $1", [
        volunteerId,
      ]),
      0
    );
  });

  const messageData = (overrides = {}) => ({
    name: "Yaw Mensah",
    email: "yaw@example.com",
    phone: "0202222222",
    subject: "Partnership enquiry",
    body: "Hello, I would like to partner with your foundation.",
    ...overrides,
  });

  test("contact messages are managed by admin and counted on dashboard", async () => {
    await ctx.post("/contact", messageData());
    await ctx.loginOk();
    let body = (await ctx.client.get("/admin/messages")).text;
    assert.ok(body.includes("Partnership enquiry"));
    assert.ok(body.includes("Yaw Mensah"));

    body = (await ctx.client.get("/admin/messages?q=partnership")).text;
    assert.ok(body.includes("Yaw Mensah"));

    const messageId = await ctx.scalar("SELECT id FROM messages");
    await ctx.post(`/admin/messages/${messageId}/toggle`);
    assert.equal(
      await ctx.scalar("SELECT handled FROM messages WHERE id = $1", [messageId]),
      1
    );
    await ctx.post(`/admin/messages/${messageId}/toggle`);
    assert.equal(
      await ctx.scalar("SELECT handled FROM messages WHERE id = $1", [messageId]),
      0
    );

    body = (await ctx.client.get("/admin")).text;
    assert.ok(body.includes("Unread Messages"));

    await ctx.post(`/admin/messages/${messageId}/delete`);
    assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM messages"), 0);
  });
});
