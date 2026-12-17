/**
 * Small indirection around global fetch so tests can substitute a fake
 * Paystack HTTP server without touching the global.
 */
export const http = {
  fetch: (...args) => globalThis.fetch(...args),
};
