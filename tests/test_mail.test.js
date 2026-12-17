import { afterEach, describe, test } from "node:test";
import assert from "node:assert/strict";

import { createTestContext } from "./helpers.js";
import { mailTransport, sendEmail } from "../src/mail.js";

function installFakeTransport() {
  const instances = [];
  const original = mailTransport.createTransport;
  mailTransport.createTransport = (options) => {
    const transport = {
      options,
      sent: [],
      async sendMail(message) {
        this.sent.push(message);
        return { messageId: "test" };
      },
    };
    instances.push(transport);
    return transport;
  };
  return {
    instances,
    restore() {
      mailTransport.createTransport = original;
    },
  };
}

describe("Mail helpers and notifications", () => {
  let ctx;
  let fake;
  const logger = {
    info: () => {},
    warn: () => {},
    error: () => {},
  };

  const baseConfig = () => ({
    mailEnabled: true,
    smtpHost: "smtp.test.local",
    smtpPort: 587,
    smtpUser: "mailer",
    smtpPassword: "secret",
    smtpUseTls: true,
    mailFrom: "no-reply@kofdomfoundation.org",
    adminEmail: "admin@kofdomfoundation.org",
    siteName: "KOFDOM Foundation",
  });

  afterEach(async () => {
    fake?.restore();
    fake = null;
    if (ctx) await ctx.close();
    ctx = null;
  });

  test("disabled mail returns false and logs", async () => {
    const calls = { info: [], warn: [], error: [] };
    const captureLogger = {
      info: (...args) => calls.info.push(args.join(" ")),
      warn: (...args) => calls.warn.push(args.join(" ")),
      error: (...args) => calls.error.push(args.join(" ")),
    };
    const sent = await sendEmail(
      { ...baseConfig(), mailEnabled: false },
      captureLogger,
      "donor@example.com",
      "Subject",
      "Body"
    );
    assert.equal(sent, false);
    assert.ok(calls.info.some((line) => line.includes("MAIL_ENABLED is off")));
  });

  test("missing SMTP host returns false and logs warning", async () => {
    const warnings = [];
    const sent = await sendEmail(
      { ...baseConfig(), smtpHost: "" },
      { info: () => {}, warn: (...args) => warnings.push(args.join(" ")), error: () => {} },
      "donor@example.com",
      "Hello",
      "Body"
    );
    assert.equal(sent, false);
    assert.ok(warnings.some((line) => line.includes("SMTP_HOST")));
  });

  test("enabled mail sends through SMTP", async () => {
    fake = installFakeTransport();
    const sent = await sendEmail(
      baseConfig(),
      logger,
      "donor@example.com",
      "Hello",
      "Message body"
    );
    assert.equal(sent, true);
    assert.equal(fake.instances.length, 1);
    const transport = fake.instances[0];
    assert.equal(transport.options.host, "smtp.test.local");
    assert.equal(transport.options.port, 587);
    assert.equal(transport.options.requireTLS, true);
    assert.deepEqual(transport.options.auth, { user: "mailer", pass: "secret" });
    assert.equal(transport.sent.length, 1);
    assert.equal(transport.sent[0].to, "donor@example.com");
    assert.equal(transport.sent[0].subject, "Hello");
    assert.ok(transport.sent[0].text.includes("Message body"));
    assert.equal(transport.sent[0].from, "no-reply@kofdomfoundation.org");
  });

  test("SMTP failure does not throw", async () => {
    const original = mailTransport.createTransport;
    mailTransport.createTransport = () => {
      throw new Error("connection refused");
    };
    try {
      const errors = [];
      const sent = await sendEmail(
        baseConfig(),
        { info: () => {}, warn: () => {}, error: (...args) => errors.push(args.join(" ")) },
        "donor@example.com",
        "Hello",
        "Body"
      );
      assert.equal(sent, false);
      assert.ok(errors.length > 0);
    } finally {
      mailTransport.createTransport = original;
    }
  });

  test("donation sends receipt and admin notification", async () => {
    fake = installFakeTransport();
    ctx = await createTestContext({
      mailEnabled: true,
      smtpHost: "smtp.test.local",
      adminEmail: "admin@kofdomfoundation.org",
      contactEmail: "juliusowusuofori@gmail.com",
    });
    const projectId = await ctx.scalar("SELECT id FROM projects ORDER BY id LIMIT 1");
    const response = await ctx.post(
      "/donate",
      ctx.validDonation({
        email: "donor@example.com",
        amount: "75",
        project_id: String(projectId),
      })
    );
    assert.equal(response.status, 302);
    assert.equal(fake.instances.length, 2);
    const recipients = fake.instances.map((t) => t.sent[0].to);
    assert.ok(recipients.includes("donor@example.com"));
    assert.ok(recipients.includes("admin@kofdomfoundation.org"));
    const bodies = fake.instances.map((t) => t.sent[0].text);
    assert.ok(bodies.some((body) => body.includes("GHS 75.00")));
  });

  test("confirming donation sends one confirmation email", async () => {
    fake = installFakeTransport();
    ctx = await createTestContext({
      mailEnabled: true,
      smtpHost: "smtp.test.local",
      adminEmail: "admin@kofdomfoundation.org",
    });
    await ctx.post(
      "/donate",
      ctx.validDonation({ email: "donor@example.com", amount: "60" })
    );
    const donationId = await ctx.scalar("SELECT id FROM donations");
    await ctx.loginOk();
    fake.instances.length = 0;
    const response = await ctx.post(`/admin/donations/${donationId}/confirm`);
    assert.equal(response.status, 302);
    assert.equal(fake.instances.length, 1);
    assert.equal(fake.instances[0].sent[0].to, "donor@example.com");
    assert.ok(fake.instances[0].sent[0].text.includes("has been confirmed"));
  });
});
