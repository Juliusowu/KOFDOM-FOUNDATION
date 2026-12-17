/** Paystack payment integration (hosted checkout + webhook). */

import crypto from "node:crypto";
import { http } from "./http.js";

export const PAYSTACK_METHOD = "Paystack";

export class PaystackError extends Error {
  constructor(message) {
    super(message);
    this.name = "PaystackError";
  }
}

export function isConfigured(config) {
  return Boolean(config.paystackEnabled && config.paystackSecretKey);
}

async function request(config, method, path, payload = null) {
  const secret = config.paystackSecretKey;
  if (!secret) throw new PaystackError("Paystack is not configured.");

  const baseUrl = String(config.paystackBaseUrl || "https://api.paystack.co").replace(
    /\/+$/,
    ""
  );
  const url = baseUrl + path;
  const headers = {
    Authorization: `Bearer ${secret}`,
    "Content-Type": "application/json",
    Accept: "application/json",
  };

  let response;
  try {
    const timeoutMs = Number(config.paystackTimeout || 15) * 1000;
    response = await http.fetch(url, {
      method,
      headers,
      body: payload === null || payload === undefined ? undefined : JSON.stringify(payload),
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch {
    throw new PaystackError(
      "Could not reach Paystack. Please try again or use the manual payment instructions."
    );
  }

  let text;
  try {
    text = await response.text();
  } catch {
    throw new PaystackError(
      "Could not reach Paystack. Please try again or use the manual payment instructions."
    );
  }

  let body;
  try {
    body = JSON.parse(text || "{}");
  } catch {
    if (!response.ok) {
      throw new PaystackError(`Paystack request failed (${response.status}).`);
    }
    throw new PaystackError("Paystack returned an invalid response.");
  }

  if (!response.ok) {
    const message =
      (body && typeof body === "object" && body.message) ||
      `Paystack request failed (${response.status}).`;
    throw new PaystackError(message);
  }

  if (body === null || typeof body !== "object" || Array.isArray(body)) {
    throw new PaystackError("Paystack returned an invalid response.");
  }
  if (!body.status) {
    throw new PaystackError(body.message || "Paystack request failed.");
  }
  const data = body.data;
  return data && typeof data === "object" && !Array.isArray(data) ? data : {};
}

export function initializeTransaction(
  config,
  { email, amountPesewas, reference, callbackUrl, metadata = null }
) {
  const payload = {
    email,
    amount: Math.trunc(Number(amountPesewas)),
    currency: config.paystackCurrency || "GHS",
    reference,
    callback_url: callbackUrl,
  };
  if (metadata) payload.metadata = metadata;
  return request(config, "POST", "/transaction/initialize", payload);
}

export function verifyTransaction(config, reference) {
  const encoded = encodeURIComponent(String(reference));
  return request(config, "GET", `/transaction/verify/${encoded}`);
}

export function verifyWebhookSignature(config, rawBody, signature) {
  const secret = config.paystackSecretKey || "";
  const supplied = String(signature ?? "").trim().toLowerCase();
  if (!secret || !supplied) return false;
  const expected = crypto
    .createHmac("sha512", secret)
    .update(rawBody)
    .digest("hex");
  const a = Buffer.from(expected, "utf8");
  const b = Buffer.from(supplied, "utf8");
  if (a.length !== b.length) return false;
  return crypto.timingSafeEqual(a, b);
}

export function gatewaySnapshot(data) {
  const keys = [
    "id",
    "reference",
    "status",
    "amount",
    "currency",
    "gateway_response",
    "channel",
    "paid_at",
    "created_at",
  ];
  const snapshot = {};
  for (const key of keys) {
    if (data && data[key] !== null && data[key] !== undefined) {
      snapshot[key] = data[key];
    }
  }
  return JSON.stringify(snapshot).slice(0, 4000);
}
