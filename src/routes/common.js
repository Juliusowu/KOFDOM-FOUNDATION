/** Shared helpers for route handlers: flash messages, errors, method guards. */

import crypto from "node:crypto";

export function flash(req, _res, category, message) {
  if (!req.session) return;
  if (!Array.isArray(req.session.flash)) req.session.flash = [];
  req.session.flash.push({ category, message });
}

export function renderError(res, status, title, message) {
  return res
    .status(status)
    .render("errors/error.html", { title, message, code: status });
}

/**
 * Register a route that only accepts the given methods (HEAD follows GET).
 * Other methods render the 405 page, mirroring Flask's behaviour.
 */
export function only(allowed) {
  const accepted = new Set(allowed);
  return (...handlers) => (req, res, next) => {
    const method = req.method === "HEAD" ? "GET" : req.method;
    if (!accepted.has(method)) {
      return renderError(
        res,
        405,
        "Method Not Allowed",
        "That action is not allowed on this address."
      );
    }
    let index = 0;
    const run = (err) => {
      if (err) return next(err);
      const handler = handlers[index];
      index += 1;
      if (!handler) return undefined;
      try {
        const result = handler(req, res, run);
        if (result && typeof result.catch === "function") {
          result.catch(next);
        }
        return result;
      } catch (error) {
        return next(error);
      }
    };
    return run();
  };
}

export function asyncHandler(handler) {
  return (req, res, next) => {
    Promise.resolve(handler(req, res, next)).catch(next);
  };
}

export function parsePage(raw) {
  const value = Number.parseInt(String(raw ?? "1"), 10);
  return Number.isFinite(value) ? value : 1;
}

export function parseOptionalIntParam(raw) {
  if (raw === undefined || raw === null) return null;
  const text = String(raw).trim();
  if (!/^[+-]?\d+$/.test(text)) return null;
  const value = Number.parseInt(text, 10);
  return Number.isSafeInteger(value) ? value : null;
}

export function safeCompare(expected, supplied) {
  const a = Buffer.from(String(expected), "utf8");
  const b = Buffer.from(String(supplied), "utf8");
  if (a.length !== b.length) return false;
  return crypto.timingSafeEqual(a, b);
}
