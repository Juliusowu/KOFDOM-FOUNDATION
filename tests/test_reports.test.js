import { afterEach, beforeEach, describe, test } from "node:test";
import assert from "node:assert/strict";

import { createTestContext } from "./helpers.js";

describe("Reports and CSV exports", () => {
  let ctx;
  let projectId;

  beforeEach(async () => {
    ctx = await createTestContext();
    projectId = await ctx.scalar("SELECT id FROM projects ORDER BY id LIMIT 1");
    await ctx.insertDonation({
      donor_name: "Confirmed Donor",
      amount_pesewas: 150000,
      purpose: "Education",
      status: "Confirmed",
      project_id: projectId,
      created_at: "2026-01-15 09:00:00",
    });
    await ctx.insertDonation({
      donor_name: "Pending Donor",
      amount_pesewas: 50000,
      purpose: "Health",
      status: "Pending",
      created_at: "2026-02-10 10:00:00",
    });
    await ctx.insertDonation({
      donor_name: "Rejected Donor",
      amount_pesewas: 10000,
      purpose: "Other",
      status: "Rejected",
      created_at: "2026-02-11 11:00:00",
    });
  });

  afterEach(async () => {
    await ctx.close();
  });

  test("reports and exports require login", async () => {
    assert.equal((await ctx.client.get("/admin/reports")).status, 302);
    for (const kind of [
      "donations",
      "beneficiaries",
      "volunteers",
      "projects",
      "events",
      "messages",
    ]) {
      const response = await ctx.client.get(`/admin/export/${kind}.csv`);
      assert.equal(response.status, 302, kind);
      assert.ok(response.headers.location.includes("/admin/login"), kind);
    }
  });

  test("reports page shows status, month, purpose and project totals", async () => {
    await ctx.loginOk();
    const response = await ctx.client.get("/admin/reports");
    assert.equal(response.status, 200);
    const body = response.text;
    assert.ok(body.includes("Donation Reports"));
    assert.ok(body.includes("GHS 1,500.00"));
    assert.ok(body.includes("GHS 500.00"));
    assert.ok(body.includes("GHS 100.00"));
    assert.ok(body.includes("2026-01"));
    assert.ok(body.includes("2026-02"));
    assert.ok(body.includes("Education"));
    assert.ok(body.includes("Education Support Program"));
  });

  test("reports page handles empty database", async () => {
    await ctx.execute("DELETE FROM donations");
    await ctx.loginOk();
    const response = await ctx.client.get("/admin/reports");
    assert.equal(response.status, 200);
    assert.ok(response.text.includes("No donations recorded yet"));
  });

  test("donations CSV export", async () => {
    await ctx.loginOk();
    const response = await ctx.client.get("/admin/export/donations.csv");
    assert.equal(response.status, 200);
    assert.match(response.headers["content-type"], /text\/csv/);
    assert.ok(
      response.headers["content-disposition"].includes(
        'attachment; filename="kofdom-donations.csv"'
      )
    );
    const lines = response.text.trim().split(/\r?\n/);
    assert.equal(
      lines[0],
      "id,donor_name,phone,email,amount_pesewas,purpose,payment_method,reference,status,project_id,created_at,paystack_reference,paystack_status,paystack_paid_at,gateway_response"
    );
    assert.ok(response.text.includes("Confirmed Donor"));
    assert.ok(response.text.includes("150000"));
    assert.equal(lines.length, 4);
  });

  test("other CSV exports", async () => {
    await ctx.execute(
      `INSERT INTO beneficiaries (name, phone, location, category, assistance, notes, created_at)
       VALUES ($1, $2, $3, $4, $5, $6, $7)`,
      [
        "CSV Beneficiary",
        "0200000000",
        "Accra",
        "Student",
        "Fees",
        "n",
        "2026-01-01 00:00:00",
      ]
    );
    await ctx.execute(
      `INSERT INTO volunteers (name, phone, email, skills, availability, created_at)
       VALUES ($1, $2, $3, $4, $5, $6)`,
      [
        "CSV Volunteer",
        "0200000001",
        "csv@example.com",
        "IT",
        "Both",
        "2026-01-01 00:00:00",
      ]
    );
    await ctx.execute(
      `INSERT INTO events (title, description, event_date, location, created_at)
       VALUES ($1, $2, $3, $4, $5)`,
      ["CSV Event", "d", "2026-12-31", "Accra", "2026-01-01 00:00:00"]
    );
    await ctx.execute(
      `INSERT INTO messages (name, email, phone, subject, body, handled, created_at)
       VALUES ($1, $2, $3, $4, $5, 0, $6)`,
      [
        "CSV Message",
        "csv@example.com",
        "0200000002",
        "Hi",
        "Body",
        "2026-01-01 00:00:00",
      ]
    );
    await ctx.loginOk();
    const expectations = {
      beneficiaries: "CSV Beneficiary",
      volunteers: "CSV Volunteer",
      projects: "Education Support Program",
      events: "CSV Event",
      messages: "CSV Message",
    };
    for (const [kind, marker] of Object.entries(expectations)) {
      const response = await ctx.client.get(`/admin/export/${kind}.csv`);
      assert.equal(response.status, 200, kind);
      assert.ok(response.text.includes(marker), kind);
    }
  });

  test("unknown export kind returns 404", async () => {
    await ctx.loginOk();
    const response = await ctx.client.get("/admin/export/secrets.csv");
    assert.equal(response.status, 404);
  });

  test("CSV export escapes commas and quotes", async () => {
    await ctx.insertDonation({
      donor_name: 'Doe, "Johnny"',
      reference: "KFD-CSV-QUOTE",
      status: "Pending",
    });
    await ctx.loginOk();
    const text = (await ctx.client.get("/admin/export/donations.csv")).text;
    assert.ok(text.includes('"Doe, ""Johnny"""'));
  });
});
