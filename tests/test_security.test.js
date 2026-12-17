import { afterEach, beforeEach, describe, test } from "node:test";
import assert from "node:assert/strict";

import { createTestContext } from "./helpers.js";
import { verifyPassword } from "../src/auth.js";

describe("Security headers and session cookies", () => {
  let ctx;
  beforeEach(async () => {
    ctx = await createTestContext();
  });
  afterEach(async () => {
    await ctx.close();
  });

  test("security headers are present", async () => {
    const response = await ctx.client.get("/");
    assert.equal(response.headers["x-content-type-options"], "nosniff");
    assert.equal(response.headers["x-frame-options"], "DENY");
    assert.ok(response.headers["referrer-policy"]);
    const csp = response.headers["content-security-policy"] || "";
    assert.ok(csp.includes("default-src 'self'"));
    assert.ok(csp.includes("frame-ancestors 'none'"));
    assert.ok(!response.headers["x-powered-by"]);
  });

  test("HSTS is sent over HTTPS only", async () => {
    const insecure = await ctx.client.get("/");
    assert.ok(!insecure.headers["strict-transport-security"]);
    const secure = await ctx.client.get("/").set("X-Forwarded-Proto", "https");
    assert.match(
      secure.headers["strict-transport-security"] || "",
      /max-age=31536000/
    );
  });

  test("session cookie configuration", async () => {
    const response = await ctx.client.get("/donate");
    const cookies = response.headers["set-cookie"] || [];
    const sessionCookie = cookies.find((cookie) => cookie.startsWith("kofdom.sid="));
    assert.ok(sessionCookie, "session cookie should be set");
    assert.match(sessionCookie, /HttpOnly/i);
    assert.match(sessionCookie, /SameSite=Lax/i);
    assert.ok(!/;\s*Secure/i.test(sessionCookie));
    assert.notEqual(ctx.config.secretKey, "kofdom-foundation-secret-key");

    const secureCtx = await createTestContext({ sessionCookieSecure: true });
    try {
      const secureResponse = await secureCtx.client
        .get("/donate")
        .set("X-Forwarded-Proto", "https");
      const secureCookies = secureResponse.headers["set-cookie"] || [];
      const secureCookie = secureCookies.find((cookie) =>
        cookie.startsWith("kofdom.sid=")
      );
      assert.match(secureCookie, /;\s*Secure/i);
    } finally {
      await secureCtx.close();
    }
  });
});

describe("CSRF protection", () => {
  let ctx;
  beforeEach(async () => {
    ctx = await createTestContext();
  });
  afterEach(async () => {
    await ctx.close();
  });

  test("post without CSRF token is rejected", async () => {
    const response = await ctx.postRaw("/donate", {
      name: "No Token",
      amount: "10",
      purpose: "Education",
      payment_method: "Cash",
    });
    assert.equal(response.status, 400);
    assert.ok(response.text.includes("security token"));
    assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM donations"), 0);
  });

  test("post with invalid CSRF token is rejected", async () => {
    await ctx.token();
    const response = await ctx.postRaw("/volunteer", {
      name: "Bad Token",
      csrf_token: "not-the-token",
    });
    assert.equal(response.status, 400);
    assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM volunteers"), 0);
  });

  test("login requires CSRF token", async () => {
    const response = await ctx.postRaw("/admin/login", {
      username: "admin",
      password: "testpass123",
    });
    assert.equal(response.status, 400);
  });

  test("donation confirm is POST only", async () => {
    const donationId = await ctx.insertDonation();
    await ctx.loginOk();
    const response = await ctx.client.get(
      `/admin/donations/${donationId}/confirm`
    );
    assert.equal(response.status, 405);
    assert.equal(
      await ctx.scalar("SELECT status FROM donations WHERE id = $1", [donationId]),
      "Pending"
    );
  });

  test("logout is POST only", async () => {
    await ctx.loginOk();
    assert.equal((await ctx.client.get("/admin/logout")).status, 405);
  });

  test("admin post without login is rejected even with CSRF", async () => {
    const donationId = await ctx.insertDonation();
    const response = await ctx.post(`/admin/donations/${donationId}/confirm`);
    assert.equal(response.status, 302);
    assert.ok(response.headers.location.includes("/admin/login"));
    assert.equal(
      await ctx.scalar("SELECT status FROM donations WHERE id = $1", [donationId]),
      "Pending"
    );
  });
});

describe("Authentication and login throttling", () => {
  let ctx;
  beforeEach(async () => {
    ctx = await createTestContext();
  });
  afterEach(async () => {
    await ctx.close();
  });

  test("admin pages require login", async () => {
    for (const pagePath of [
      "/admin",
      "/admin/donations",
      "/admin/beneficiaries",
      "/admin/volunteers",
      "/admin/projects",
      "/admin/events",
      "/admin/messages",
      "/admin/reports",
      "/admin/password",
    ]) {
      const response = await ctx.client.get(pagePath);
      assert.equal(response.status, 302, pagePath);
      assert.ok(response.headers.location.includes("/admin/login"), pagePath);
    }
  });

  test("login page does not leak credentials", async () => {
    const body = (await ctx.client.get("/admin/login")).text;
    assert.ok(!body.includes("admin123"));
    assert.ok(!body.includes("testpass123"));
    assert.ok(!body.includes("Demo login"));
  });

  test("admin password is hashed in the database", async () => {
    const row = (await ctx.query(
      "SELECT username, password_hash FROM admin_users"
    ))[0];
    assert.equal(row.username, "admin");
    assert.notEqual(row.password_hash, ctx.config.adminPassword);
    assert.ok(!row.password_hash.includes(ctx.config.adminPassword));
    assert.ok(verifyPassword(ctx.config.adminPassword, row.password_hash));
  });

  test("login rejects wrong credentials", async () => {
    const response = await ctx.login("admin", "wrong-password");
    assert.equal(response.status, 401);
    assert.ok(response.text.includes("Invalid username or password"));
    assert.equal((await ctx.client.get("/admin")).status, 302);
  });

  test("login and logout flow", async () => {
    await ctx.loginOk();
    assert.equal((await ctx.client.get("/admin")).status, 200);
    const logout = await ctx.post("/admin/logout");
    assert.equal(logout.status, 302);
    assert.equal((await ctx.client.get("/admin")).status, 302);
  });

  test("login rate limit blocks brute force and resets on success", async () => {
    const token = await ctx.token("/admin/login");
    for (let i = 0; i < 5; i += 1) {
      const response = await ctx.post(
        "/admin/login",
        { username: "admin", password: "wrong" },
        { token }
      );
      assert.equal(response.status, 401);
    }
    const locked = await ctx.post(
      "/admin/login",
      { username: "admin", password: "testpass123" },
      { token }
    );
    assert.equal(locked.status, 429);
    assert.ok(locked.text.includes("Too many failed login attempts"));
    assert.equal((await ctx.client.get("/admin")).status, 302);
  });

  test("successful login resets failed attempts", async () => {
    const token = await ctx.token("/admin/login");
    for (let i = 0; i < 3; i += 1) {
      await ctx.post(
        "/admin/login",
        { username: "admin", password: "wrong" },
        { token }
      );
    }
    assert.equal(ctx.app.locals.loginLimiter.failures.size, 1);
    const ok = await ctx.post(
      "/admin/login",
      { username: "admin", password: "testpass123" },
      { token }
    );
    assert.equal(ok.status, 302);
    assert.equal(ctx.app.locals.loginLimiter.failures.size, 0);
  });

  test("change password flow validates and persists new password", async () => {
    await ctx.loginOk();
    const token = await ctx.token("/admin/password");

    let response = await ctx.post(
      "/admin/password",
      {
        current_password: "nope",
        new_password: "newpass456",
        confirm_password: "newpass456",
      },
      { token, follow: true }
    );
    assert.ok(response.text.includes("Current password is incorrect"));

    response = await ctx.post(
      "/admin/password",
      {
        current_password: "testpass123",
        new_password: "short",
        confirm_password: "short",
      },
      { token, follow: true }
    );
    assert.ok(response.text.includes("at least 8 characters"));

    response = await ctx.post(
      "/admin/password",
      {
        current_password: "testpass123",
        new_password: "newpass456",
        confirm_password: "different789",
      },
      { token, follow: true }
    );
    assert.ok(response.text.includes("do not match"));

    response = await ctx.post(
      "/admin/password",
      {
        current_password: "testpass123",
        new_password: "newpass456",
        confirm_password: "newpass456",
      },
      { token, follow: true }
    );
    assert.ok(response.text.includes("Password updated successfully"));

    await ctx.post("/admin/logout", {}, { token });
    assert.equal((await ctx.login("admin", "testpass123")).status, 401);
    assert.equal((await ctx.login("admin", "newpass456")).status, 302);
  });

  test("search parameters are parameterised", async () => {
    await ctx.loginOk();
    const response = await ctx.client
      .get("/admin/donations")
      .query({ q: "' OR 1=1 --" });
    assert.equal(response.status, 200);
    assert.ok(response.text.includes("No donations found"));
  });
});
