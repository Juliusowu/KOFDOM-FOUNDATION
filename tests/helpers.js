/** Shared helpers for the Node test suite (PGlite + supertest). */

import crypto from "node:crypto";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { PGlite } from "@electric-sql/pglite";
import request from "supertest";

import { createApp } from "../src/app.js";

export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
export const CSRF_RE = /name="csrf_token" value="([^"]+)"/;
export const REF_RE = /KFD-\d{14}(?:-[0-9A-F]{4})?/g;

function normalizeValue(value) {
  return typeof value === "bigint" ? Number(value) : value;
}

export function createPGliteAdapter() {
  return PGlite.create().then((pg) => {
    return {
      pg,
      adapter: {
        async query(sql, params = []) {
          const result = await pg.query(sql, params);
          const rows = (result.rows || []).map((row) =>
            Object.fromEntries(
              Object.entries(row).map(([key, value]) => [
                key,
                normalizeValue(value),
              ])
            )
          );
          return {
            rows,
            rowCount: result.affectedRows || rows.length,
          };
        },
        async end() {
          await pg.close();
        },
        async close() {
          await pg.close();
        },
      },
    };
  });
}

export function createLogger() {
  const entries = { info: [], warn: [], error: [] };
  return {
    entries,
    logger: {
      info: (...args) => entries.info.push(args),
      warn: (...args) => entries.warn.push(args),
      error: (...args) => entries.error.push(args),
    },
  };
}

export async function createTestContext(overrides = {}) {
  const { pg, adapter } = await createPGliteAdapter();
  const { logger, entries } = createLogger();
  const defaults = {
    testing: true,
    secretKey: "test-secret-key",
    adminUsername: "admin",
    adminPassword: "testpass123",
    loginMaxAttempts: 5,
    loginLockoutSeconds: 900,
    mailEnabled: false,
    paystackEnabled: false,
    paystackSecretKey: "",
    paystackPublicKey: "",
    paystackBaseUrl: "https://api.paystack.co",
    paystackCallbackUrl: "",
  };
  const app = await createApp({ ...defaults, ...overrides }, { db: adapter, logger });
  const client = request.agent(app);

  const ctx = {
    app,
    db: adapter,
    pg,
    client,
    logger,
    logEntries: entries,
    get config() {
      return app.locals.config;
    },
    async close() {
      await adapter.close();
    },
    async token(tokenPath = "/donate") {
      const response = await client.get(tokenPath);
      if (response.status !== 200) {
        throw new Error(`GET ${tokenPath} failed with ${response.status}`);
      }
      const match = CSRF_RE.exec(response.text);
      if (!match) throw new Error(`No CSRF token found on ${tokenPath}`);
      return match[1];
    },
    async post(postPath, data = {}, options = {}) {
      const { follow = false, token = null, csrf = true } = options;
      const payload = { ...(data || {}) };
      if (csrf && payload.csrf_token === undefined) {
        payload.csrf_token = token || (await ctx.token());
      }
      const req = client.post(postPath).type("form").send(payload);
      if (follow) req.redirects(5);
      return req;
    },
    async postRaw(postPath, data = {}, options = {}) {
      const req = client.post(postPath).type("form").send(data);
      if (options.follow) req.redirects(5);
      return req;
    },
    async login(username = "admin", password = "testpass123") {
      const token = await ctx.token("/admin/login");
      return client.post("/admin/login").type("form").send({
        username,
        password,
        csrf_token: token,
      });
    },
    async loginOk() {
      const response = await ctx.login();
      if (response.status !== 302) {
        throw new Error(`Admin login failed with ${response.status}`);
      }
      return response;
    },
    async query(sql, params = []) {
      return (await adapter.query(sql, params)).rows;
    },
    async scalar(sql, params = []) {
      const rows = await ctx.query(sql, params);
      return rows.length ? Object.values(rows[0])[0] : undefined;
    },
    async execute(sql, params = []) {
      return adapter.query(sql, params);
    },
    async insertDonation(overrides = {}) {
      const data = {
        donor_name: "Test Donor",
        phone: "0244000000",
        email: "donor@example.com",
        amount_pesewas: 10000,
        purpose: "General Support",
        payment_method: "Mobile Money",
        reference: `KFD-TEST-${crypto.randomBytes(4).toString("hex")}`,
        status: "Pending",
        project_id: null,
        created_at: "2026-01-01 10:00:00",
        ...overrides,
      };
      const columns = Object.keys(data);
      const placeholders = columns.map((_, index) => `$${index + 1}`);
      const sql =
        `INSERT INTO donations (${columns.join(", ")}) ` +
        `VALUES (${placeholders.join(", ")}) RETURNING id`;
      const result = await ctx.execute(sql, columns.map((key) => data[key]));
      return result.rows[0].id;
    },
    validDonation(overrides = {}) {
      return {
        name: "Ama Mensah",
        phone: "0244000000",
        email: "ama@example.com",
        amount: "100",
        purpose: "Education",
        payment_method: "Mobile Money",
        project_id: "",
        ...overrides,
      };
    },
  };
  return ctx;
}
