import { describe, test } from "node:test";
import assert from "node:assert/strict";

import {
  formatPesewas,
  parseAmountToPesewas,
  parseNonNegativePesewas,
} from "../src/money.js";

describe("Money parsing", () => {
  test("valid amounts convert to pesewas", () => {
    const cases = {
      "100": 10000,
      "1500.50": 150050,
      "0.01": 1,
      " 42.5 ": 4250,
      "10.005": 1001, // rounds half up to 10.01
      "0.005": 1,
      "1e2": 10000,
      "+2.50": 250,
    };
    for (const [raw, expected] of Object.entries(cases)) {
      const result = parseAmountToPesewas(raw);
      assert.equal(result.error, null, raw);
      assert.equal(result.pesewas, expected, raw);
    }
  });

  test("invalid amounts are rejected", () => {
    const invalid = [
      null,
      undefined,
      "",
      "  ",
      "abc",
      "nan",
      "NaN",
      "inf",
      "-inf",
      "Infinity",
      "0",
      "-5",
      "1e400",
      "0.001",
      "1,000",
      "12abc",
      ".",
      "1.2.3",
    ];
    for (const raw of invalid) {
      const result = parseAmountToPesewas(raw);
      assert.equal(result.pesewas, null, String(raw));
      assert.ok(result.error, String(raw));
    }
  });

  test("formats pesewas for display", () => {
    assert.equal(formatPesewas(500000), "5,000.00");
    assert.equal(formatPesewas(150050), "1,500.50");
    assert.equal(formatPesewas(1), "0.01");
    assert.equal(formatPesewas(0), "0.00");
    assert.equal(formatPesewas(null), "0.00");
    assert.equal(formatPesewas("12345"), "123.45");
  });

  test("non-negative admin amounts allow zero and reject negatives", () => {
    assert.deepEqual(parseNonNegativePesewas("", "Target"), {
      pesewas: 0,
      error: null,
    });
    assert.deepEqual(parseNonNegativePesewas("0", "Target"), {
      pesewas: 0,
      error: null,
    });
    assert.deepEqual(parseNonNegativePesewas("1500.50", "Target"), {
      pesewas: 150050,
      error: null,
    });
    assert.match(parseNonNegativePesewas("-1", "Target").error, /cannot be negative/);
    assert.match(parseNonNegativePesewas("inf", "Target").error, /valid amount|too large/);
    assert.match(parseNonNegativePesewas("abc", "Target").error, /valid amount/);
  });
});
