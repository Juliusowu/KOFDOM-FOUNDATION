/**
 * Money helpers.
 *
 * All amounts are stored in the database as integer pesewas (1 GHS = 100
 * pesewas) to avoid floating point rounding errors. Parsing is done on the
 * decimal string representation so values like "10.005" round like a human
 * expects (10.01), not like binary floating point.
 */

export const MAX_AMOUNT_PESEWAS = 1_000_000_000 * 100; // GHS 1 billion

const DECIMAL_RE = /^([+-]?)(?:(\d+)(?:\.(\d*))?|\.(\d+))(?:[eE]([+-]?\d+))?$/;

/**
 * Parse a decimal string into integer pesewas using ROUND_HALF_UP.
 * Returns { sign, isZero, pesewas } or { error: "invalid" | "too_large" }.
 */
function parseDecimalToPesewas(text) {
  const match = DECIMAL_RE.exec(String(text).trim());
  if (!match) return { error: "invalid" };

  const sign = match[1] === "-" ? -1 : 1;
  const intPart = match[2] !== undefined ? match[2] : "0";
  const fracPart = match[2] !== undefined ? (match[3] ?? "") : match[4];
  const exponent = match[5] !== undefined ? Number.parseInt(match[5], 10) : 0;
  if (!Number.isFinite(exponent) || Math.abs(exponent) > 10000) {
    return { error: "invalid" };
  }
  const isZero = !/[1-9]/.test(intPart + fracPart);

  // `digits` represents intPart.fracPart, scaled by 10^(-fracPart.length)
  const digits = (intPart + fracPart).replace(/^0+(?=\d)/, "");
  const shift = exponent - fracPart.length + 2; // convert to pesewas

  let pesewasDigits;
  if (shift >= 0) {
    if (digits.length + shift > 25) return { error: "too_large" };
    pesewasDigits = digits + "0".repeat(shift);
  } else {
    const cut = -shift;
    if (cut > digits.length) {
      pesewasDigits = "0";
    } else if (cut === digits.length) {
      pesewasDigits = digits[0] >= "5" ? "1" : "0";
    } else {
      const kept = digits.slice(0, digits.length - cut);
      const dropped = digits.slice(digits.length - cut);
      pesewasDigits = dropped[0] >= "5" ? incrementDigits(kept) : kept;
    }
  }

  pesewasDigits = (pesewasDigits || "0").replace(/^0+(?=\d)/, "");
  if (pesewasDigits.length > 15) return { error: "too_large" };
  const magnitude = Number(pesewasDigits);
  if (!Number.isFinite(magnitude)) return { error: "too_large" };
  return { sign, isZero, pesewas: magnitude };
}

function incrementDigits(digits) {
  const chars = (digits || "0").split("");
  let carry = 1;
  for (let i = chars.length - 1; i >= 0 && carry; i -= 1) {
    const next = Number(chars[i]) + carry;
    chars[i] = String(next % 10);
    carry = Math.floor(next / 10);
  }
  if (carry) chars.unshift("1");
  return chars.join("");
}

export function parseAmountToPesewas(raw) {
  if (raw === null || raw === undefined) {
    return { pesewas: null, error: "Amount is required." };
  }
  const text = String(raw).trim();
  if (!text) {
    return { pesewas: null, error: "Amount is required." };
  }

  const parsed = parseDecimalToPesewas(text);
  if (parsed.error === "invalid") {
    return { pesewas: null, error: "Please enter a valid amount." };
  }
  if (parsed.error === "too_large") {
    return { pesewas: null, error: "Amount is too large." };
  }
  if (parsed.isZero || parsed.sign < 0) {
    return { pesewas: null, error: "Amount must be greater than zero." };
  }
  if (parsed.pesewas > MAX_AMOUNT_PESEWAS) {
    return { pesewas: null, error: "Amount is too large." };
  }
  if (parsed.pesewas <= 0) {
    return { pesewas: null, error: "Amount must be at least GHS 0.01." };
  }
  return { pesewas: parsed.pesewas, error: null };
}

export function parseNonNegativePesewas(raw, field = "Amount") {
  if (raw === null || raw === undefined || String(raw).trim() === "") {
    return { pesewas: 0, error: null };
  }
  const text = String(raw).trim();
  const parsed = parseDecimalToPesewas(text);
  if (parsed.error === "invalid") {
    return { pesewas: null, error: `${field} must be a valid amount.` };
  }
  if (parsed.error === "too_large") {
    return { pesewas: null, error: `${field} is too large.` };
  }
  if (parsed.sign < 0 && !parsed.isZero) {
    return { pesewas: null, error: `${field} cannot be negative.` };
  }
  if (parsed.pesewas > MAX_AMOUNT_PESEWAS) {
    return { pesewas: null, error: `${field} is too large.` };
  }
  return { pesewas: parsed.isZero ? 0 : parsed.pesewas, error: null };
}

export function formatPesewas(pesewas) {
  if (pesewas === null || pesewas === undefined) return "0.00";
  let value = pesewas;
  if (typeof value === "string") {
    const text = value.trim();
    if (!/^[+-]?\d+$/.test(text)) return "0.00";
    value = Number(text);
  }
  if (typeof value !== "number" || !Number.isFinite(value)) return "0.00";
  value = Math.trunc(value);
  const sign = value < 0 ? "-" : "";
  const abs = Math.abs(value);
  const whole = Math.floor(abs / 100);
  const cents = abs % 100;
  const grouped = String(whole).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${sign}${grouped}.${String(cents).padStart(2, "0")}`;
}
