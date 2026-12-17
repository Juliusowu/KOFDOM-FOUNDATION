import { afterEach, beforeEach, describe, test } from "node:test";
import assert from "node:assert/strict";

import { createTestContext } from "./helpers.js";

describe("Admin donation management", () => {
  let ctx;
  let projectId;
  let donationId;

  beforeEach(async () => {
    ctx = await createTestContext();
    projectId = await ctx.scalar("SELECT id FROM projects ORDER BY id LIMIT 1");
    await ctx.post(
      "/donate",
      ctx.validDonation({ amount: "250", project_id: String(projectId) })
    );
    donationId = await ctx.scalar("SELECT id FROM donations");
  });

  afterEach(async () => {
    await ctx.close();
  });

  test("confirm updates project total and homepage", async () => {
    await ctx.loginOk();
    const response = await ctx.post(`/admin/donations/${donationId}/confirm`);
    assert.equal(response.status, 302);
    assert.equal(
      await ctx.scalar("SELECT status FROM donations WHERE id = $1", [donationId]),
      "Confirmed"
    );
    const projectsPage = (await ctx.client.get("/projects")).text;
    assert.ok(projectsPage.includes("GHS 250.00"));
    assert.ok((await ctx.client.get("/")).text.includes("GHS 250.00"));

    const again = await ctx.post(
      `/admin/donations/${donationId}/confirm`,
      {},
      { follow: true }
    );
    assert.ok(again.text.includes("already confirmed"));
    assert.ok((await ctx.client.get("/projects")).text.includes("GHS 250.00"));
  });

  test("reject excludes donation from totals", async () => {
    await ctx.loginOk();
    const response = await ctx.post(`/admin/donations/${donationId}/reject`);
    assert.equal(response.status, 302);
    assert.equal(
      await ctx.scalar("SELECT status FROM donations WHERE id = $1", [donationId]),
      "Rejected"
    );
    assert.ok(
      !(await ctx.client.get("/projects")).text.includes("GHS 250.00")
    );
    const again = await ctx.post(
      `/admin/donations/${donationId}/reject`,
      {},
      { follow: true }
    );
    assert.ok(again.text.includes("already rejected"));
  });

  test("confirming unknown donation reports not found", async () => {
    await ctx.loginOk();
    const response = await ctx.post("/admin/donations/999999/confirm", {}, {
      follow: true,
    });
    assert.equal(response.status, 200);
    assert.ok(response.text.includes("Donation not found"));
  });

  test("delete donation", async () => {
    await ctx.loginOk();
    const response = await ctx.post(`/admin/donations/${donationId}/delete`);
    assert.equal(response.status, 302);
    assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM donations"), 0);
    const again = await ctx.post(
      `/admin/donations/${donationId}/delete`,
      {},
      { follow: true }
    );
    assert.ok(again.text.includes("Donation not found"));
  });

  test("admin donations search and status filter", async () => {
    await ctx.loginOk();
    await ctx.insertDonation({
      donor_name: "Alice Unique",
      status: "Confirmed",
      amount_pesewas: 12345,
    });
    await ctx.insertDonation({
      donor_name: "Bob Different",
      status: "Pending",
      amount_pesewas: 54321,
    });

    let body = (await ctx.client.get("/admin/donations?q=Alice")).text;
    assert.ok(body.includes("Alice Unique"));
    assert.ok(!body.includes("Bob Different"));

    body = (await ctx.client.get("/admin/donations?status=Confirmed")).text;
    assert.ok(body.includes("Alice Unique"));
    assert.ok(!body.includes("Bob Different"));

    body = (await ctx.client.get("/admin/donations?status=Pending")).text;
    assert.ok(!body.includes("Alice Unique"));
    assert.ok(body.includes("Bob Different"));
  });

  test("admin donations show project and amount", async () => {
    await ctx.loginOk();
    const body = (await ctx.client.get("/admin/donations")).text;
    assert.ok(body.includes("Education Support Program"));
    assert.ok(body.includes("GHS 250.00"));
    assert.ok(body.includes("Confirm"));
  });

  test("pagination of admin donations", async () => {
    for (let i = 0; i < 12; i += 1) {
      await ctx.insertDonation({
        donor_name: `Paged Donor ${i}`,
        reference: `PAGE-${String(i).padStart(2, "0")}`,
      });
    }
    await ctx.loginOk();
    const page1 = (await ctx.client.get("/admin/donations")).text;
    assert.equal(page1.split("PAGE-").length - 1, 10);
    assert.ok(page1.includes("Page 1 of 2"));

    const page2 = (await ctx.client.get("/admin/donations?page=2")).text;
    assert.equal(page2.split("PAGE-").length - 1, 2);
    assert.ok(page2.includes("Page 2 of 2"));
  });

  test("user content is escaped in admin views", async () => {
    const payload = "<script>alert(1)</script>";
    await ctx.post("/volunteer", {
      name: payload,
      email: "xss@example.com",
      availability: "Both",
    });
    await ctx.post("/contact", {
      name: payload,
      email: "xss@example.com",
      subject: payload,
      body: payload,
    });
    await ctx.loginOk();

    let body = (await ctx.client.get("/admin/volunteers")).text;
    assert.ok(!body.includes(payload));
    assert.ok(body.includes("&lt;script&gt;alert(1)&lt;/script&gt;"));

    body = (await ctx.client.get("/admin/messages")).text;
    assert.ok(!body.includes(payload));
    assert.ok(body.includes("&lt;script&gt;alert(1)&lt;/script&gt;"));
  });
});
