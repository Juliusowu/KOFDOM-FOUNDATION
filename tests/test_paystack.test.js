import crypto from "node:crypto";
import { afterEach, beforeEach, describe, test } from "node:test";
import assert from "node:assert/strict";

import { createTestContext } from "./helpers.js";
import { http } from "../src/http.js";
import * as payments from "../src/payments.js";
import { createConfig } from "../src/config.js";
import { applyPaystackPayment } from "../src/routes/public.js";

const TEST_SECRET = "sk_test_kofdom_secret_key_123";
const ORIGINAL_FETCH = globalThis.fetch;

function successData(reference, overrides = {}) {
  return {
    id: 4242,
    status: "success",
    reference,
    amount: 10000,
    currency: "GHS",
    paid_at: "2026-12-16T12:05:00.000Z",
    channel: "card",
    gateway_response: "Successful",
    ...overrides,
  };
}

function jsonResponse(body, status = 200) {
  const text = typeof body === "string" ? body : JSON.stringify(body);
  return {
    ok: status >= 200 && status < 300,
    status,
    async text() {
      return text;
    },
  };
}

function installFetch(handler) {
  const calls = [];
  http.fetch = async (url, options = {}) => {
    calls.push({ url, options });
    return handler(url, options, calls);
  };
  return calls;
}

function paystackErrorResponse(message, status = 200) {
  return jsonResponse({ status: false, message }, status);
}

const moduleConfig = (overrides = {}) => ({
  paystackEnabled: true,
  paystackSecretKey: TEST_SECRET,
  paystackBaseUrl: "https://api.paystack.co",
  paystackCurrency: "GHS",
  paystackTimeout: 7,
  ...overrides,
});

describe("Paystack module", () => {
  afterEach(() => {
    http.fetch = ORIGINAL_FETCH;
  });

  test("isConfigured requires enabled and secret key", () => {
    assert.equal(payments.isConfigured(moduleConfig()), true);
    assert.equal(
      payments.isConfigured(moduleConfig({ paystackEnabled: false })),
      false
    );
    assert.equal(
      payments.isConfigured(moduleConfig({ paystackSecretKey: "" })),
      false
    );
  });

  test("initializeTransaction sends expected request", async () => {
    const calls = installFetch(() =>
      jsonResponse({
        status: true,
        data: { authorization_url: "https://checkout.paystack.com/abc" },
      })
    );
    const data = await payments.initializeTransaction(moduleConfig(), {
      email: "donor@example.com",
      amountPesewas: 150050,
      reference: "KFD-20261216120000-ABCD",
      callbackUrl: "https://example.org/payments/paystack/callback",
      metadata: { donation_reference: "KFD-20261216120000-ABCD" },
    });
    assert.equal(data.authorization_url, "https://checkout.paystack.com/abc");
    assert.equal(calls.length, 1);
    const { url, options } = calls[0];
    assert.equal(url, "https://api.paystack.co/transaction/initialize");
    assert.equal(options.method, "POST");
    assert.equal(options.headers.Authorization, `Bearer ${TEST_SECRET}`);
    assert.equal(options.headers["Content-Type"], "application/json");
    assert.ok(options.signal);
    const payload = JSON.parse(options.body);
    assert.equal(payload.email, "donor@example.com");
    assert.equal(payload.amount, 150050);
    assert.equal(payload.currency, "GHS");
    assert.equal(payload.reference, "KFD-20261216120000-ABCD");
    assert.equal(
      payload.callback_url,
      "https://example.org/payments/paystack/callback"
    );
    assert.deepEqual(payload.metadata, {
      donation_reference: "KFD-20261216120000-ABCD",
    });
  });

  test("verifyTransaction quotes reference and uses GET", async () => {
    const calls = installFetch(() =>
      jsonResponse({ status: true, data: { status: "success" } })
    );
    await payments.verifyTransaction(moduleConfig(), "KFD-1/abc x");
    assert.equal(calls.length, 1);
    assert.equal(
      calls[0].url,
      "https://api.paystack.co/transaction/verify/KFD-1%2Fabc%20x"
    );
    assert.equal(calls[0].options.method, "GET");
    assert.equal(calls[0].options.body, undefined);
  });

  test("HTTP error message is surfaced", async () => {
    installFetch(() =>
      paystackErrorResponse("Invalid amount", 400)
    );
    await assert.rejects(
      () =>
        payments.initializeTransaction(moduleConfig(), {
          email: "a@example.com",
          amountPesewas: 100,
          reference: "REF",
          callbackUrl: "https://example.org/cb",
        }),
      (error) =>
        error instanceof payments.PaystackError &&
        error.message.includes("Invalid amount")
    );
  });

  test("network error raises friendly error", async () => {
    installFetch(() => {
      throw new Error("dns failure");
    });
    await assert.rejects(
      () => payments.verifyTransaction(moduleConfig(), "REF"),
      (error) =>
        error instanceof payments.PaystackError &&
        error.message.includes("Could not reach Paystack") &&
        !error.message.includes("dns failure")
    );
  });

  test("status false response raises error", async () => {
    installFetch(() =>
      jsonResponse({ status: false, message: "Duplicate transaction reference" })
    );
    await assert.rejects(
      () =>
        payments.initializeTransaction(moduleConfig(), {
          email: "a@example.com",
          amountPesewas: 100,
          reference: "REF",
          callbackUrl: "https://example.org/cb",
        }),
      (error) =>
        error instanceof payments.PaystackError &&
        error.message.includes("Duplicate transaction reference")
    );
  });

  test("invalid JSON and non-object bodies are rejected safely", async () => {
    installFetch(() => jsonResponse("<html>oops</html>"));
    await assert.rejects(
      () => payments.verifyTransaction(moduleConfig(), "REF"),
      payments.PaystackError
    );

    for (const body of ["[]", '"text"']) {
      installFetch(() => jsonResponse(body));
      await assert.rejects(
        () => payments.verifyTransaction(moduleConfig(), "REF"),
        payments.PaystackError
      );
    }

    installFetch(() =>
      jsonResponse({ status: true, data: ["unexpected"] })
    );
    assert.deepEqual(
      await payments.verifyTransaction(moduleConfig(), "REF"),
      {}
    );
  });

  test("transport exception is wrapped", async () => {
    installFetch(() => {
      throw new TypeError("bad status line");
    });
    await assert.rejects(
      () => payments.verifyTransaction(moduleConfig(), "REF"),
      (error) =>
        error instanceof payments.PaystackError &&
        error.message.includes("Could not reach Paystack")
    );
  });

  test("webhook signature validation", () => {
    const body = Buffer.from(
      '{"event": "charge.success", "data": {"reference": "KFD-1"}}'
    );
    const signature = crypto
      .createHmac("sha512", TEST_SECRET)
      .update(body)
      .digest("hex");
    assert.equal(
      payments.verifyWebhookSignature(moduleConfig(), body, signature),
      true
    );
    assert.equal(
      payments.verifyWebhookSignature(moduleConfig(), body, signature.toUpperCase()),
      true
    );
    assert.equal(
      payments.verifyWebhookSignature(moduleConfig(), body, `  ${signature}  `),
      true
    );
    assert.equal(
      payments.verifyWebhookSignature(
        moduleConfig(),
        Buffer.concat([body, Buffer.from(" ")]),
        signature
      ),
      false
    );
    assert.equal(
      payments.verifyWebhookSignature(moduleConfig(), body, "0".repeat(128)),
      false
    );
    assert.equal(
      payments.verifyWebhookSignature(moduleConfig(), body, ""),
      false
    );
    assert.equal(
      payments.verifyWebhookSignature(moduleConfig(), body, null),
      false
    );
    assert.equal(
      payments.verifyWebhookSignature(
        moduleConfig({ paystackSecretKey: "" }),
        body,
        signature
      ),
      false
    );
  });

  test("gateway snapshot is small JSON", () => {
    const snapshot = payments.gatewaySnapshot(successData("KFD-1"));
    const parsed = JSON.parse(snapshot);
    assert.equal(parsed.reference, "KFD-1");
    assert.equal(parsed.status, "success");
    assert.equal(parsed.amount, 10000);
    assert.equal(parsed.authorization_url, undefined);
    const huge = successData("KFD-2", { gateway_response: "x".repeat(10000) });
    assert.ok(payments.gatewaySnapshot(huge).length <= 4000);
  });

  test("environment config enables Paystack when secret key exists", () => {
    const enabled = createConfig(
      { PAYSTACK_SECRET_KEY: TEST_SECRET },
      { testing: true }
    );
    assert.equal(enabled.paystackEnabled, true);
    assert.equal(payments.isConfigured(enabled), true);

    const disabled = createConfig(
      { PAYSTACK_SECRET_KEY: TEST_SECRET, PAYSTACK_ENABLED: "0" },
      { testing: true }
    );
    assert.equal(disabled.paystackEnabled, false);
    assert.equal(payments.isConfigured(disabled), false);

    const noKey = createConfig(
      { PAYSTACK_ENABLED: "1" },
      { testing: true }
    );
    assert.equal(noKey.paystackEnabled, true);
    assert.equal(payments.isConfigured(noKey), false);
  });
});

describe("Paystack donation flow", () => {
  let ctx;
  let projectId;

  beforeEach(async () => {
    ctx = await createTestContext({
      paystackEnabled: true,
      paystackSecretKey: TEST_SECRET,
      paystackPublicKey: "pk_test_public_key",
      paystackBaseUrl: "https://api.paystack.co",
      paystackCurrency: "GHS",
      paystackTimeout: 5,
      paystackCallbackUrl: "",
    });
    projectId = await ctx.scalar("SELECT id FROM projects ORDER BY id LIMIT 1");
    http.fetch = async () => {
      throw new Error("Unexpected Paystack network call");
    };
  });

  afterEach(async () => {
    http.fetch = ORIGINAL_FETCH;
    await ctx.close();
  });

  const paystackForm = (overrides = {}) =>
    ctx.validDonation({
      payment_method: "Paystack",
      email: "ama@example.com",
      ...overrides,
    });

  async function makePaystackDonation(overrides = {}) {
    const ref = `KFD-20261216120000-${crypto
      .randomBytes(2)
      .toString("hex")
      .toUpperCase()}`;
    const data = {
      donor_name: "Ama Mensah",
      phone: "0244000000",
      email: "ama@example.com",
      amount_pesewas: 10000,
      purpose: "Education",
      payment_method: "Paystack",
      reference: ref,
      status: "Pending",
      created_at: "2026-12-16 12:00:00",
      ...overrides,
    };
    await ctx.insertDonation(data);
    return data;
  }

  function referenceFromLocation(location) {
    return new URL(location, "http://localhost").searchParams.get("ref");
  }

  async function postWebhook(payload, options = {}) {
    const { signature, raw, secret = TEST_SECRET, omit = false } = options;
    const body = raw !== undefined ? Buffer.from(raw) : Buffer.from(JSON.stringify(payload));
    const computed =
      signature !== undefined
        ? signature
        : crypto.createHmac("sha512", secret).update(body).digest("hex");
    const req = ctx.client
      .post("/payments/paystack/webhook")
      .set("Content-Type", "application/json");
    if (!omit) req.set("x-paystack-signature", computed);
    // Send the exact raw bytes; superagent otherwise JSON-encodes a Buffer.
    return req.send(body.toString("utf8"));
  }

  // -- Donate page ---------------------------------------------------------

  test("donate page offers Paystack when configured", async () => {
    const body = (await ctx.client.get("/donate")).text;
    assert.ok(body.includes("Pay Online with Paystack"));
    assert.ok(body.includes('value="Paystack"'));
    assert.ok(body.includes("Paystack (card / mobile money online)"));
    assert.ok(!body.includes(TEST_SECRET));
    assert.ok(!body.includes("pk_test_public_key"));
  });

  test("donate page hides Paystack when disabled or missing secret", async () => {
    ctx.config.paystackEnabled = false;
    let body = (await ctx.client.get("/donate")).text;
    assert.ok(!body.includes("Pay Online with Paystack"));
    assert.ok(!body.includes('value="Paystack"'));
    assert.ok(body.includes('value="Mobile Money"'));

    ctx.config.paystackEnabled = true;
    ctx.config.paystackSecretKey = "";
    body = (await ctx.client.get("/donate")).text;
    assert.ok(!body.includes('value="Paystack"'));
  });

  test("Paystack rejected when disabled, missing or invalid email", async () => {
    ctx.config.paystackEnabled = false;
    let response = await ctx.post("/donate", paystackForm(), { follow: true });
    assert.equal(response.status, 200);
    assert.ok(response.text.includes("Online payment is not available right now"));
    assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM donations"), 0);

    ctx.config.paystackEnabled = true;
    response = await ctx.post("/donate", paystackForm({ email: "" }), {
      follow: true,
    });
    assert.ok(response.text.includes("email address is required for online payments"));
    assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM donations"), 0);

    response = await ctx.post("/donate", paystackForm({ email: "not-an-email" }), {
      follow: true,
    });
    assert.ok(response.text.includes("valid email address"));
    assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM donations"), 0);
  });

  test("initialize redirects to checkout and stores Paystack status", async () => {
    const captured = {};
    installFetch((url, options) => {
      const payload = JSON.parse(options.body);
      Object.assign(captured, {
        email: payload.email,
        amount: payload.amount,
        reference: payload.reference,
        callbackUrl: payload.callback_url,
        metadata: payload.metadata,
      });
      return jsonResponse({
        status: true,
        data: {
          authorization_url: "https://checkout.paystack.com/unit-test",
          access_code: "acc_test",
          reference: payload.reference,
        },
      });
    });
    const response = await ctx.post(
      "/donate",
      paystackForm({ amount: "100", project_id: "" })
    );
    assert.equal(response.status, 302);
    assert.equal(
      response.headers.location,
      "https://checkout.paystack.com/unit-test"
    );
    const row = (await ctx.query("SELECT * FROM donations"))[0];
    assert.equal(row.status, "Pending");
    assert.equal(row.payment_method, "Paystack");
    assert.equal(row.amount_pesewas, 10000);
    assert.equal(row.paystack_status, "initialized");
    assert.equal(row.paystack_reference, row.reference);
    assert.ok(row.gateway_response.includes(row.reference));
    assert.equal(captured.email, "ama@example.com");
    assert.equal(captured.amount, 10000);
    assert.equal(captured.reference, row.reference);
    assert.ok(captured.callbackUrl.endsWith("/payments/paystack/callback"));
    assert.ok(captured.callbackUrl.startsWith("http"));
    assert.equal(captured.metadata.donation_reference, row.reference);
  });

  test("callback URL override is used", async () => {
    ctx.config.paystackCallbackUrl =
      "https://kofdomfoundation.org/payments/paystack/callback";
    let captured;
    installFetch((url, options) => {
      const payload = JSON.parse(options.body);
      captured = payload.callback_url;
      return jsonResponse({
        status: true,
        data: {
          authorization_url: "https://checkout.paystack.com/override",
          reference: payload.reference,
        },
      });
    });
    const response = await ctx.post("/donate", paystackForm());
    assert.equal(response.status, 302);
    assert.equal(
      captured,
      "https://kofdomfoundation.org/payments/paystack/callback"
    );
  });

  test("initialize error keeps pledge and shows manual fallback", async () => {
    installFetch(() => paystackErrorResponse("Merchant is unavailable."));
    const response = await ctx.post("/donate", paystackForm());
    assert.equal(response.status, 302);
    const location = response.headers.location;
    assert.ok(location.includes("/donate?"));
    const ref = referenceFromLocation(location);
    const row = (
      await ctx.query("SELECT * FROM donations WHERE reference = $1", [ref])
    )[0];
    assert.equal(row.status, "Pending");
    assert.equal(row.paystack_status, "error");
    assert.equal(row.paystack_reference, null);
    const receipt = (await ctx.client.get(location)).text;
    assert.ok(receipt.includes("Online payment could not be started"));
    assert.ok(receipt.includes("Merchant is unavailable."));
    assert.ok(receipt.includes(ctx.config.momoNumber));
    assert.ok(receipt.includes("Pay now with Paystack"));
  });

  test("non-HTTPS checkout URLs are not followed", async () => {
    for (const badUrl of [
      "http://checkout.paystack.com/insecure",
      "javascript:alert(1)",
      "//evil.example/checkout",
      "",
      null,
    ]) {
      installFetch(() =>
        jsonResponse({
          status: true,
          data: { authorization_url: badUrl, reference: "x" },
        })
      );
      const response = await ctx.post("/donate", paystackForm());
      assert.equal(response.status, 302, String(badUrl));
      assert.ok(response.headers.location.includes("/donate?"), String(badUrl));
      assert.ok(!response.headers.location.includes("evil.example"));
    }
  });

  test("full flow through HTTP layer", async () => {
    const calls = installFetch((url, options) => {
      if (url.endsWith("/transaction/initialize")) {
        const payload = JSON.parse(options.body);
        return jsonResponse({
          status: true,
          data: {
            authorization_url: "https://checkout.paystack.com/full",
            access_code: "acc_full",
            reference: payload.reference,
          },
        });
      }
      if (url.includes("/transaction/verify/")) {
        const ref = decodeURIComponent(url.split("/").pop());
        return jsonResponse({
          status: true,
          data: successData(ref, {
            amount: 12500,
            gateway_response: "Approved",
          }),
        });
      }
      throw new Error(`Unexpected Paystack URL ${url}`);
    });

    const response = await ctx.post(
      "/donate",
      paystackForm({ amount: "125", project_id: String(projectId) })
    );
    assert.equal(response.status, 302);
    assert.equal(
      response.headers.location,
      "https://checkout.paystack.com/full"
    );
    const ref = await ctx.scalar("SELECT reference FROM donations");

    const callback = await ctx.client
      .get("/payments/paystack/callback")
      .query({ reference: ref, trxref: ref });
    assert.equal(callback.status, 302);
    assert.ok(callback.headers.location.includes("paid=1"));

    assert.equal(calls.length, 2);
    const init = calls[0];
    assert.equal(init.options.method, "POST");
    assert.equal(init.options.headers.Authorization, `Bearer ${TEST_SECRET}`);
    const initPayload = JSON.parse(init.options.body);
    assert.equal(initPayload.amount, 12500);
    assert.equal(initPayload.currency, "GHS");
    assert.equal(initPayload.email, "ama@example.com");
    assert.equal(initPayload.reference, ref);

    const verify = calls[1];
    assert.equal(verify.options.method, "GET");
    assert.equal(
      verify.url,
      `https://api.paystack.co/transaction/verify/${ref}`
    );
    assert.equal(verify.options.headers.Authorization, `Bearer ${TEST_SECRET}`);

    const row = (await ctx.query("SELECT * FROM donations"))[0];
    assert.equal(row.status, "Confirmed");
    assert.equal(row.paystack_status, "success");
    assert.equal(row.paystack_paid_at, "2026-12-16T12:05:00.000Z");
    assert.ok(row.gateway_response.includes("Approved"));

    const receipt = (await ctx.client.get(callback.headers.location)).text;
    assert.ok(receipt.includes("Payment received"));
    assert.ok(receipt.includes("Confirmed"));
    assert.ok(receipt.includes("GHS 125.00"));
    assert.ok((await ctx.client.get("/")).text.includes("GHS 125.00"));
    assert.ok((await ctx.client.get("/projects")).text.includes("GHS 125.00"));
  });

  // -- Callback verification ----------------------------------------------

  function verifyFetcher(data) {
    return installFetch(() =>
      jsonResponse({ status: true, data })
    );
  }

  test("callback success confirms donation and credits project", async () => {
    const donation = await makePaystackDonation({
      project_id: projectId,
    });
    await ctx.execute(
      "UPDATE donations SET paystack_reference = $1, paystack_status = 'initialized' WHERE reference = $2",
      [donation.reference, donation.reference]
    );
    verifyFetcher(successData(donation.reference));

    const response = await ctx.client
      .get("/payments/paystack/callback")
      .query({ reference: donation.reference });
    assert.equal(response.status, 302);
    assert.ok(response.headers.location.includes(`ref=${donation.reference}`));
    assert.ok(response.headers.location.includes("paid=1"));

    const row = (
      await ctx.query("SELECT * FROM donations WHERE reference = $1", [
        donation.reference,
      ])
    )[0];
    assert.equal(row.status, "Confirmed");
    assert.equal(row.paystack_status, "success");
    assert.equal(row.paystack_paid_at, "2026-12-16T12:05:00.000Z");
    assert.ok(row.gateway_response.includes("Successful"));

    const mailLogs = ctx.logEntries.info.filter((args) =>
      String(args[0]).includes("ama@example.com")
    );
    assert.equal(mailLogs.length, 1);
    assert.ok(String(mailLogs[0][0]).includes(donation.reference));

    const receipt = (await ctx.client.get(response.headers.location)).text;
    assert.ok(receipt.includes("Payment received"));
    assert.ok(receipt.includes("Confirmed"));
    assert.ok((await ctx.client.get("/")).text.includes("GHS 100.00"));
    assert.ok((await ctx.client.get("/projects")).text.includes("GHS 100.00"));
  });

  test("callback accepts trxref parameter", async () => {
    const donation = await makePaystackDonation();
    await ctx.execute(
      "UPDATE donations SET paystack_reference = $1 WHERE reference = $2",
      [donation.reference, donation.reference]
    );
    verifyFetcher(successData(donation.reference));
    const response = await ctx.client
      .get("/payments/paystack/callback")
      .query({ trxref: donation.reference });
    assert.equal(response.status, 302);
    assert.equal(
      await ctx.scalar("SELECT status FROM donations WHERE reference = $1", [
        donation.reference,
      ]),
      "Confirmed"
    );
  });

  test("callback finds donation by paystack reference", async () => {
    const baseRef = `KFD-20261216120000-${crypto.randomBytes(2).toString("hex").toUpperCase()}`;
    const gatewayRef = `${baseRef}-A1B2`;
    await ctx.insertDonation({
      reference: baseRef,
      paystack_reference: gatewayRef,
      payment_method: "Paystack",
    });
    verifyFetcher(successData(gatewayRef));
    const response = await ctx.client
      .get("/payments/paystack/callback")
      .query({ reference: gatewayRef });
    assert.equal(response.status, 302);
    assert.ok(response.headers.location.includes(`ref=${baseRef}`));
    assert.equal(
      await ctx.scalar("SELECT status FROM donations WHERE reference = $1", [
        baseRef,
      ]),
      "Confirmed"
    );
  });

  test("callback amount and currency mismatch do not confirm", async () => {
    const ref = await makePaystackDonationWithRef();
    verifyFetcher(successData(ref, { amount: 9999 }));
    let response = await ctx.client
      .get("/payments/paystack/callback")
      .query({ reference: ref });
    assert.equal(response.status, 302);
    let row = (
      await ctx.query("SELECT * FROM donations WHERE reference = $1", [ref])
    )[0];
    assert.equal(row.status, "Pending");
    assert.equal(row.paystack_status, "amount_mismatch");
    assert.equal(row.paystack_paid_at, null);
    assert.ok((await ctx.client.get(response.headers.location)).text.includes("did not match"));

    const ref2 = await makePaystackDonationWithRef();
    verifyFetcher(successData(ref2, { currency: "USD" }));
    response = await ctx.client
      .get("/payments/paystack/callback")
      .query({ reference: ref2 });
    assert.equal(response.status, 302);
    row = (
      await ctx.query("SELECT * FROM donations WHERE reference = $1", [ref2])
    )[0];
    assert.equal(row.status, "Pending");
    assert.equal(row.paystack_status, "amount_mismatch");
  });

  async function makePaystackDonationWithRef(overrides = {}) {
    const donation = await makePaystackDonation(overrides);
    await ctx.execute(
      "UPDATE donations SET paystack_reference = $1 WHERE reference = $2",
      [donation.reference, donation.reference]
    );
    return donation.reference;
  }

  test("callback failed status does not confirm", async () => {
    const ref = await makePaystackDonationWithRef();
    verifyFetcher(successData(ref, { status: "failed" }));
    const response = await ctx.client
      .get("/payments/paystack/callback")
      .query({ reference: ref });
    const row = (
      await ctx.query("SELECT * FROM donations WHERE reference = $1", [ref])
    )[0];
    assert.equal(row.status, "Pending");
    assert.equal(row.paystack_status, "failed");
    const body = (await ctx.client.get(response.headers.location)).text;
    assert.ok(body.includes("was not completed"));
    assert.ok(!body.includes("Payment received"));
  });

  test("callback verification error keeps donation pending", async () => {
    const ref = await makePaystackDonationWithRef();
    installFetch(() => {
      throw new Error("network down");
    });
    const response = await ctx.client
      .get("/payments/paystack/callback")
      .query({ reference: ref });
    const row = (
      await ctx.query("SELECT * FROM donations WHERE reference = $1", [ref])
    )[0];
    assert.equal(row.status, "Pending");
    assert.equal(row.paystack_status, "verification_failed");
    assert.ok((await ctx.client.get(response.headers.location)).text.includes("could not verify"));
  });

  test("callback is idempotent for confirmed donations", async () => {
    const donation = await makePaystackDonation({
      status: "Confirmed",
      paystack_status: "success",
      paystack_paid_at: "2026-12-16T12:05:00.000Z",
    });
    await ctx.execute(
      "UPDATE donations SET paystack_reference = $1 WHERE reference = $2",
      [donation.reference, donation.reference]
    );
    verifyFetcher(successData(donation.reference));
    const before = ctx.logEntries.info.length;
    const response = await ctx.client
      .get("/payments/paystack/callback")
      .query({ reference: donation.reference });
    assert.equal(response.status, 302);
    assert.equal(
      await ctx.scalar("SELECT status FROM donations WHERE reference = $1", [
        donation.reference,
      ]),
      "Confirmed"
    );
    assert.equal(ctx.logEntries.info.length, before);
    assert.ok(
      (await ctx.client.get(response.headers.location)).text.includes(
        "already confirmed"
      )
    );
  });

  test("callback ignores non-Paystack donations", async () => {
    const donation = await makePaystackDonation({
      payment_method: "Mobile Money",
      paystack_reference: null,
    });
    verifyFetcher(successData(donation.reference));
    const response = await ctx.client
      .get("/payments/paystack/callback")
      .query({ reference: donation.reference });
    assert.equal(response.status, 302);
    const row = (
      await ctx.query("SELECT * FROM donations WHERE reference = $1", [
        donation.reference,
      ])
    )[0];
    assert.equal(row.status, "Pending");
    assert.ok((await ctx.client.get(response.headers.location)).text.includes("could not apply"));
  });

  test("callback unknown or missing reference redirects to donate", async () => {
    let calls = 0;
    installFetch(() => {
      calls += 1;
      return jsonResponse({ status: true, data: successData("x") });
    });
    const missing = await ctx.client.get("/payments/paystack/callback");
    assert.equal(missing.status, 302);
    assert.ok(missing.headers.location.endsWith("/donate"));

    const unknown = await ctx.client
      .get("/payments/paystack/callback")
      .query({ reference: "KFD-20261216120000-NOPE" });
    assert.equal(unknown.status, 302);
    assert.ok(unknown.headers.location.endsWith("/donate"));
    assert.equal(calls, 0);
  });

  test("callback rejects mismatched verified reference", async () => {
    const ref = await makePaystackDonationWithRef();
    verifyFetcher(successData("KFD-20261216120000-0THE"));
    const response = await ctx.client
      .get("/payments/paystack/callback")
      .query({ reference: ref });
    assert.equal(response.status, 302);
    const row = (
      await ctx.query("SELECT * FROM donations WHERE reference = $1", [ref])
    )[0];
    assert.equal(row.status, "Pending");
    assert.equal(row.paystack_status, "verification_failed");
    assert.ok((await ctx.client.get(response.headers.location)).text.includes("could not verify"));
  });

  // -- Webhooks ------------------------------------------------------------

  test("webhook charge.success confirms without CSRF", async () => {
    const donation = await makePaystackDonation({
      project_id: projectId,
    });
    await ctx.execute(
      "UPDATE donations SET paystack_reference = $1 WHERE reference = $2",
      [donation.reference, donation.reference]
    );
    const response = await postWebhook({
      event: "charge.success",
      data: successData(donation.reference, {
        gateway_response: "Webhook Approved",
      }),
    });
    assert.equal(response.status, 200);
    assert.deepEqual(response.body, { status: "ok" });
    const row = (
      await ctx.query("SELECT * FROM donations WHERE reference = $1", [
        donation.reference,
      ])
    )[0];
    assert.equal(row.status, "Confirmed");
    assert.equal(row.paystack_status, "success");
    assert.ok(row.gateway_response.includes("Webhook Approved"));
    assert.equal(
      ctx.logEntries.info.filter((args) =>
        String(args[0]).includes("ama@example.com")
      ).length,
      1
    );
    assert.ok((await ctx.client.get("/projects")).text.includes("GHS 100.00"));
  });

  test("webhook is idempotent and sends one email", async () => {
    const donation = await makePaystackDonation();
    await ctx.execute(
      "UPDATE donations SET paystack_reference = $1 WHERE reference = $2",
      [donation.reference, donation.reference]
    );
    const payload = {
      event: "charge.success",
      data: successData(donation.reference),
    };
    const first = await postWebhook(payload);
    const second = await postWebhook(payload);
    assert.equal(first.status, 200);
    assert.equal(second.status, 200);
    assert.equal(
      ctx.logEntries.info.filter((args) =>
        String(args[0]).includes("ama@example.com")
      ).length,
      1
    );
    assert.equal(
      await ctx.scalar("SELECT status FROM donations WHERE reference = $1", [
        donation.reference,
      ]),
      "Confirmed"
    );
  });

  test("webhook rejects invalid, missing or wrong signatures", async () => {
    const donation = await makePaystackDonation();
    await ctx.execute(
      "UPDATE donations SET paystack_reference = $1 WHERE reference = $2",
      [donation.reference, donation.reference]
    );
    const payload = {
      event: "charge.success",
      data: successData(donation.reference),
    };
    let response = await postWebhook(payload, { signature: "deadbeef" });
    assert.equal(response.status, 401);
    assert.deepEqual(response.body, { status: "invalid signature" });

    response = await postWebhook(payload, { omit: true });
    assert.equal(response.status, 401);

    const original = JSON.stringify(payload);
    response = await postWebhook(payload, {
      raw: `${original} `,
      signature: crypto
        .createHmac("sha512", TEST_SECRET)
        .update(original)
        .digest("hex"),
    });
    assert.equal(response.status, 401);

    response = await postWebhook(payload, { secret: "sk_test_other" });
    assert.equal(response.status, 401);
    assert.equal(
      await ctx.scalar("SELECT status FROM donations WHERE reference = $1", [
        donation.reference,
      ]),
      "Pending"
    );
  });

  test("webhook invalid JSON returns 400 when signed", async () => {
    const body = Buffer.from("not valid json");
    const response = await postWebhook(null, {
      raw: body,
      signature: crypto
        .createHmac("sha512", TEST_SECRET)
        .update(body)
        .digest("hex"),
    });
    assert.equal(response.status, 400);
    assert.deepEqual(response.body, { status: "invalid payload" });
  });

  test("webhook amount mismatch does not confirm", async () => {
    const donation = await makePaystackDonation();
    await ctx.execute(
      "UPDATE donations SET paystack_reference = $1 WHERE reference = $2",
      [donation.reference, donation.reference]
    );
    const response = await postWebhook({
      event: "charge.success",
      data: successData(donation.reference, { amount: 5000 }),
    });
    assert.equal(response.status, 200);
    const row = (
      await ctx.query("SELECT * FROM donations WHERE reference = $1", [
        donation.reference,
      ])
    )[0];
    assert.equal(row.status, "Pending");
    assert.equal(row.paystack_status, "amount_mismatch");
    assert.equal(
      ctx.logEntries.info.filter((args) =>
        String(args[0]).includes("ama@example.com")
      ).length,
      0
    );
  });

  test("webhook charge.failed marks status but keeps pending", async () => {
    const donation = await makePaystackDonation();
    await ctx.execute(
      "UPDATE donations SET paystack_reference = $1 WHERE reference = $2",
      [donation.reference, donation.reference]
    );
    const response = await postWebhook({
      event: "charge.failed",
      data: successData(donation.reference, {
        status: "failed",
        gateway_response: "Declined",
      }),
    });
    assert.equal(response.status, 200);
    const row = (
      await ctx.query("SELECT * FROM donations WHERE reference = $1", [
        donation.reference,
      ])
    )[0];
    assert.equal(row.status, "Pending");
    assert.equal(row.paystack_status, "failed");
    assert.ok(row.gateway_response.includes("Declined"));
  });

  test("webhook charge.failed does not downgrade confirmed donation", async () => {
    const donation = await makePaystackDonation({
      status: "Confirmed",
      paystack_status: "success",
    });
    await ctx.execute(
      "UPDATE donations SET paystack_reference = $1 WHERE reference = $2",
      [donation.reference, donation.reference]
    );
    const response = await postWebhook({
      event: "charge.failed",
      data: successData(donation.reference, { status: "failed" }),
    });
    assert.equal(response.status, 200);
    const row = (
      await ctx.query("SELECT * FROM donations WHERE reference = $1", [
        donation.reference,
      ])
    )[0];
    assert.equal(row.status, "Confirmed");
    assert.equal(row.paystack_status, "success");
  });

  test("webhook unknown events and references are acknowledged", async () => {
    const donation = await makePaystackDonation();
    await ctx.execute(
      "UPDATE donations SET paystack_reference = $1 WHERE reference = $2",
      [donation.reference, donation.reference]
    );
    let response = await postWebhook({
      event: "transfer.success",
      data: successData(donation.reference),
    });
    assert.equal(response.status, 200);
    assert.equal(
      await ctx.scalar("SELECT status FROM donations WHERE reference = $1", [
        donation.reference,
      ]),
      "Pending"
    );
    response = await postWebhook({
      event: "charge.success",
      data: successData("KFD-20261216120000-MISSING"),
    });
    assert.equal(response.status, 200);
    assert.deepEqual(response.body, { status: "ok" });
  });

  test("webhook ignores non-Paystack donations", async () => {
    const donation = await makePaystackDonation({
      payment_method: "Mobile Money",
      paystack_reference: null,
    });
    const response = await postWebhook({
      event: "charge.success",
      data: successData(donation.reference),
    });
    assert.equal(response.status, 200);
    assert.equal(
      await ctx.scalar("SELECT status FROM donations WHERE reference = $1", [
        donation.reference,
      ]),
      "Pending"
    );
  });

  test("stale confirmation does not double email", async () => {
    const donation = await makePaystackDonation();
    await ctx.execute(
      "UPDATE donations SET paystack_reference = $1 WHERE reference = $2",
      [donation.reference, donation.reference]
    );
    const staleRow = (
      await ctx.query("SELECT * FROM donations WHERE reference = $1", [
        donation.reference,
      ])
    )[0];
    await ctx.execute(
      "UPDATE donations SET status = 'Confirmed', paystack_status = 'success' WHERE id = $1",
      [staleRow.id]
    );
    const before = ctx.logEntries.info.length;
    const result = await applyPaystackPayment(
      { config: ctx.config, db: ctx.db, logger: ctx.logger },
      staleRow,
      successData(donation.reference)
    );
    assert.equal(result, "already");
    assert.equal(ctx.logEntries.info.length, before);
    const row = (
      await ctx.query("SELECT * FROM donations WHERE reference = $1", [
        donation.reference,
      ])
    )[0];
    assert.equal(row.status, "Confirmed");
    assert.equal(row.paystack_status, "success");
  });

  // -- Pay-now retry -------------------------------------------------------

  test("pay now starts checkout for pending donation", async () => {
    const donation = await makePaystackDonation();
    let capturedReference;
    installFetch((url, options) => {
      const payload = JSON.parse(options.body);
      capturedReference = payload.reference;
      return jsonResponse({
        status: true,
        data: {
          authorization_url: "https://checkout.paystack.com/retry",
          reference: payload.reference,
        },
      });
    });
    const response = await ctx.post("/donate/pay", {
      reference: donation.reference,
    });
    assert.equal(response.status, 302);
    assert.equal(
      response.headers.location,
      "https://checkout.paystack.com/retry"
    );
    assert.equal(capturedReference, donation.reference);
    const row = (
      await ctx.query("SELECT * FROM donations WHERE reference = $1", [
        donation.reference,
      ])
    )[0];
    assert.equal(row.paystack_reference, donation.reference);
    assert.equal(row.paystack_status, "initialized");
  });

  test("pay now retry uses fresh Paystack reference", async () => {
    const donation = await makePaystackDonation();
    await ctx.execute(
      "UPDATE donations SET paystack_reference = $1, paystack_status = 'failed' WHERE reference = $2",
      [donation.reference, donation.reference]
    );
    let capturedReference;
    installFetch((url, options) => {
      const payload = JSON.parse(options.body);
      capturedReference = payload.reference;
      return jsonResponse({
        status: true,
        data: {
          authorization_url: "https://checkout.paystack.com/retry2",
          reference: payload.reference,
        },
      });
    });
    const response = await ctx.post("/donate/pay", {
      reference: donation.reference,
    });
    assert.equal(response.status, 302);
    assert.match(
      capturedReference,
      new RegExp(`^${donation.reference}-[0-9A-F]{4}$`)
    );
    assert.notEqual(capturedReference, donation.reference);
    const row = (
      await ctx.query("SELECT * FROM donations WHERE reference = $1", [
        donation.reference,
      ])
    )[0];
    assert.equal(row.paystack_reference, capturedReference);
  });

  test("pay now requires CSRF", async () => {
    const donation = await makePaystackDonation();
    let calls = 0;
    installFetch(() => {
      calls += 1;
      return jsonResponse({});
    });
    const response = await ctx.postRaw("/donate/pay", {
      reference: donation.reference,
    });
    assert.equal(response.status, 400);
    assert.ok(response.text.includes("security token"));
    assert.equal(calls, 0);
  });

  test("pay now confirmed donation does not restart payment", async () => {
    const donation = await makePaystackDonation({ status: "Confirmed" });
    let calls = 0;
    installFetch(() => {
      calls += 1;
      return jsonResponse({});
    });
    const response = await ctx.post(
      "/donate/pay",
      { reference: donation.reference },
      { follow: true }
    );
    assert.equal(calls, 0);
    const body = response.text;
    assert.ok(body.includes("already been paid and confirmed"));
    assert.ok(body.includes("Confirmed"));
  });

  test("pay now rejected, non-Paystack and unknown donations", async () => {
    const rejected = await makePaystackDonation({ status: "Rejected" });
    const manual = await makePaystackDonation({
      payment_method: "Mobile Money",
    });
    let calls = 0;
    installFetch(() => {
      calls += 1;
      return jsonResponse({});
    });
    let response = await ctx.post(
      "/donate/pay",
      { reference: rejected.reference },
      { follow: true }
    );
    assert.ok(response.text.includes("was rejected"));
    response = await ctx.post(
      "/donate/pay",
      { reference: manual.reference },
      { follow: true }
    );
    assert.ok(response.text.includes("not set up for online payment"));
    response = await ctx.post(
      "/donate/pay",
      { reference: "KFD-20261216120000-D0E0" },
      { follow: true }
    );
    assert.ok(response.text.includes("Donation not found"));
    assert.equal(calls, 0);
  });

  test("pay now unavailable when disabled", async () => {
    const donation = await makePaystackDonation();
    ctx.config.paystackEnabled = false;
    let calls = 0;
    installFetch(() => {
      calls += 1;
      return jsonResponse({});
    });
    const response = await ctx.post(
      "/donate/pay",
      { reference: donation.reference },
      { follow: true }
    );
    assert.equal(calls, 0);
    assert.ok(response.text.includes("Online payment is not available"));
  });

  test("pay now initialize error is reported", async () => {
    const donation = await makePaystackDonation();
    installFetch(() => paystackErrorResponse("Try later"));
    const response = await ctx.post(
      "/donate/pay",
      { reference: donation.reference },
      { follow: true }
    );
    assert.ok(response.text.includes("Online payment could not be started"));
    assert.ok(response.text.includes("Try later"));
    const row = (
      await ctx.query("SELECT * FROM donations WHERE reference = $1", [
        donation.reference,
      ])
    )[0];
    assert.equal(row.paystack_status, "error");
    assert.equal(row.status, "Pending");
  });

  // -- Admin visibility, exports and reports -------------------------------

  test("admin donations page, CSV and reports show Paystack details", async () => {
    await ctx.insertDonation({
      reference: "KFD-20261216120000-AD01",
      paystack_reference: "KFD-20261216120000-AD01",
      paystack_status: "success",
      paystack_paid_at: "2026-12-16T12:05:00.000Z",
      gateway_response:
        '{"reference":"KFD-20261216120000-AD01","status":"success"}',
      status: "Confirmed",
      payment_method: "Paystack",
      project_id: projectId,
    });
    await ctx.loginOk();
    const body = (await ctx.client.get("/admin/donations")).text;
    assert.ok(body.includes("Paystack: success"));
    assert.ok(body.includes("GHS 100.00"));

    const csvResponse = await ctx.client.get("/admin/export/donations.csv");
    assert.equal(csvResponse.status, 200);
    assert.ok(csvResponse.text.includes("paystack_reference"));
    assert.ok(csvResponse.text.includes("paystack_status"));
    assert.ok(csvResponse.text.includes("KFD-20261216120000-AD01"));
    assert.ok(csvResponse.text.includes("2026-12-16T12:05:00.000Z"));

    const reports = (await ctx.client.get("/admin/reports")).text;
    assert.ok(reports.includes("By Payment Method"));
    assert.ok(reports.includes("Paystack"));
  });
});
