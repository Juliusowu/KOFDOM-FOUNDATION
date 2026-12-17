import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterEach, describe, test } from "node:test";
import assert from "node:assert/strict";
import dotenv from "dotenv";

import { createTestContext, createLogger } from "./helpers.js";
import { createApp } from "../src/app.js";
import { initDb } from "../src/db.js";
import { verifyPassword } from "../src/auth.js";

describe("Postgres schema and seeding", () => {
  let ctx;
  afterEach(async () => {
    if (ctx) await ctx.close();
    ctx = null;
  });

  test("fresh app creates expected schema and seed data", async () => {
    ctx = await createTestContext();
    const tables = (
      await ctx.query(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
      )
    ).map((row) => row.table_name);
    for (const expected of [
      "donations",
      "beneficiaries",
      "volunteers",
      "projects",
      "events",
      "messages",
      "admin_users",
    ]) {
      assert.ok(tables.includes(expected), expected);
    }
    assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM projects"), 2);
    assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM admin_users"), 1);

    const projects = await ctx.query("SELECT * FROM projects ORDER BY id");
    assert.equal(projects[0].name, "Education Support Program");
    assert.equal(projects[0].target_pesewas, 2000000);
    assert.equal(projects[0].beneficiaries, 35);
    assert.equal(projects[1].name, "Community Health Outreach");
    assert.equal(projects[1].target_pesewas, 1500000);
    assert.equal(projects[1].beneficiaries, 120);

    const columns = (
      await ctx.query(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'donations'"
      )
    ).map((row) => row.column_name);
    for (const column of [
      "paystack_reference",
      "paystack_status",
      "paystack_paid_at",
      "gateway_response",
    ]) {
      assert.ok(columns.includes(column), column);
    }
    const indexes = await ctx.query(
      "SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'donations'"
    );
    const partial = indexes.find(
      (index) => index.indexname === "idx_donations_paystack_reference"
    );
    assert.ok(partial);
    assert.match(partial.indexdef, /UNIQUE/);
    assert.match(partial.indexdef, /WHERE \(paystack_reference IS NOT NULL\)/);
  });

  test("app factory initialises schema and serves pages", async () => {
    ctx = await createTestContext();
    const response = await ctx.client.get("/");
    assert.equal(response.status, 200);
    assert.ok(response.text.includes("KOFDOM"));
  });

  test("initDb is idempotent and does not reset existing admin", async () => {
    ctx = await createTestContext();
    const usedDefault = await initDb(ctx.db, {
      adminUsername: "admin",
      adminPassword: "anotherpass1",
    });
    assert.equal(usedDefault, false);
    assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM projects"), 2);
    assert.equal(await ctx.scalar("SELECT COUNT(*) AS c FROM admin_users"), 1);
  });

  test("default admin password is hashed and not reseeded", async () => {
    ctx = await createTestContext({ adminPassword: "" });
    assert.ok(
      ctx.logEntries.warn.some((args) =>
        String(args[0]).includes("insecure default password")
      )
    );
    const user = (await ctx.query("SELECT * FROM admin_users"))[0];
    assert.notEqual(user.password_hash, "admin123");
    assert.ok(!user.password_hash.includes("admin123"));
    assert.ok(verifyPassword("admin123", user.password_hash));
    const usedDefault = await initDb(ctx.db, {});
    assert.equal(usedDefault, false);
  });

  test("missing DATABASE_URL fails clearly", async () => {
    const { logger } = createLogger();
    await assert.rejects(
      () =>
        createApp(
          { testing: true, secretKey: "k", databaseUrl: "" },
          { logger }
        ),
      /DATABASE_URL is not set/
    );
  });

  test("SECRET_KEY fallback is random and not hardcoded", async () => {
    const first = await createTestContext({ testing: false, secretKey: "" });
    const second = await createTestContext({ testing: false, secretKey: "" });
    try {
      assert.notEqual(first.config.secretKey, second.config.secretKey);
      assert.notEqual(first.config.secretKey, "kofdom-foundation-secret-key");
      assert.ok(first.config.secretKey.length >= 32);
      assert.ok(
        first.logEntries.warn.some((args) =>
          String(args[0]).includes("SECRET_KEY is not set")
        )
      );
    } finally {
      await first.close();
      await second.close();
    }
  });

  test("dotenv loader respects existing env and parses quotes/comments", () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "kofdom-env-"));
    const file = path.join(dir, ".env");
    fs.writeFileSync(
      file,
      [
        "# comment",
        "PLAIN=value",
        "export EXPORTED=another",
        'QUOTED="hello world"',
        "SINGLE='single value'",
        "EMPTY=",
        "NOT_A_PAIR",
        "SECRET_KEY=from-file",
      ].join("\n")
    );
    const saved = {
      SECRET_KEY: process.env.SECRET_KEY,
      PLAIN: process.env.PLAIN,
      EXPORTED: process.env.EXPORTED,
      QUOTED: process.env.QUOTED,
      SINGLE: process.env.SINGLE,
      EMPTY: process.env.EMPTY,
    };
    try {
      delete process.env.PLAIN;
      delete process.env.EXPORTED;
      delete process.env.QUOTED;
      delete process.env.SINGLE;
      delete process.env.EMPTY;
      process.env.SECRET_KEY = "already-set";
      const loaded = dotenv.config({ path: file, override: false });
      assert.equal(loaded.error, undefined);
      assert.equal(process.env.SECRET_KEY, "already-set");
      assert.equal(process.env.PLAIN, "value");
      assert.equal(process.env.EXPORTED, "another");
      assert.equal(process.env.QUOTED, "hello world");
      assert.equal(process.env.SINGLE, "single value");
      assert.equal(process.env.EMPTY, "");
      assert.equal(process.env.NOT_A_PAIR, undefined);
    } finally {
      for (const [key, value] of Object.entries(saved)) {
        if (value === undefined) delete process.env[key];
        else process.env[key] = value;
      }
      fs.rmSync(dir, { recursive: true, force: true });
    }
  });
});
