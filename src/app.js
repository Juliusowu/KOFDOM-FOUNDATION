/** Express application factory for KOFDOM Foundation. */

import crypto from "node:crypto";
import path from "node:path";
import { fileURLToPath } from "node:url";

import express from "express";
import session from "express-session";
import connectPgSimple from "connect-pg-simple";
import nunjucks from "nunjucks";

import { createConfig } from "./config.js";
import { createPgAdapter, initDb } from "./db.js";
import { LoginLimiter } from "./auth.js";
import { formatPesewas } from "./money.js";
import { urlFor } from "./urls.js";
import { renderError, safeCompare } from "./routes/common.js";
import { createPublicRouter } from "./routes/public.js";
import { createAdminRouter } from "./routes/admin.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
export const ROOT_DIR = path.resolve(__dirname, "..");
const PgStore = connectPgSimple(session);

const DEFAULT_LOGGER = {
  info: (...args) => console.log(...args),
  warn: (...args) => console.warn(...args),
  error: (...args) => console.error(...args),
};

const CSP =
  "default-src 'self'; " +
  "img-src 'self' data:; " +
  "style-src 'self' 'unsafe-inline'; " +
  "script-src 'self'; " +
  "form-action 'self'; " +
  "base-uri 'self'; " +
  "frame-ancestors 'none'";

function viewConfig(config) {
  return {
    SITE_NAME: config.siteName,
    CONTACT_EMAIL: config.contactEmail,
    CONTACT_PHONE: config.contactPhone,
    CONTACT_LOCATION: config.contactLocation,
    MOMO_NUMBER: config.momoNumber,
    MOMO_NAME: config.momoName,
    BANK_NAME: config.bankName,
    BANK_ACCOUNT_NAME: config.bankAccountName,
    BANK_ACCOUNT_NUMBER: config.bankAccountNumber,
  };
}

function ensureCsrfToken(req) {
  if (!req.session) return "";
  if (!req.session.csrfToken) {
    req.session.csrfToken = crypto.randomBytes(32).toString("base64url");
  }
  return req.session.csrfToken;
}

export async function createApp(overrides = {}, deps = {}) {
  const config = deps.config || createConfig(process.env, overrides);
  const logger = deps.logger || DEFAULT_LOGGER;

  if (!config.secretKey) {
    if (config.testing) {
      config.secretKey = "test-secret-key";
    } else {
      config.secretKey = crypto.randomBytes(32).toString("hex");
      logger.warn(
        "SECRET_KEY is not set; generated a random key for this process. " +
          "Set SECRET_KEY in production so sessions survive restarts."
      );
    }
  }

  let db = deps.db || null;
  const ownsDb = !db;
  if (!db) {
    if (!config.databaseUrl) {
      throw new Error(
        "DATABASE_URL is not set. Add your Supabase Postgres connection string " +
          "(see .env.example)."
      );
    }
    db = createPgAdapter(config.databaseUrl, { ssl: config.dbSsl });
  }

  let usedDefaultAdmin = false;
  if (!deps.skipInit) {
    try {
      usedDefaultAdmin = await initDb(db, config);
    } catch (error) {
      if (ownsDb && typeof db.end === "function") await db.end().catch(() => {});
      throw error;
    }
    if (usedDefaultAdmin) {
      logger.warn(
        "Seeded administrator account using the insecure default password. " +
          "Set ADMIN_PASSWORD before first run, or change it from the admin panel."
      );
    }
  }

  let sessionStore = deps.sessionStore || null;
  if (!sessionStore && db.pool) {
    sessionStore = new PgStore({
      pool: db.pool,
      createTableIfMissing: true,
    });
  }

  const app = express();
  app.disable("x-powered-by");
  app.set("trust proxy", 1);

  // Security headers apply to every response (including static and errors).
  app.use((req, res, next) => {
    res.setHeader("X-Content-Type-Options", "nosniff");
    res.setHeader("X-Frame-Options", "DENY");
    res.setHeader("Referrer-Policy", "strict-origin-when-cross-origin");
    res.setHeader("Content-Security-Policy", CSP);
    if (req.secure) {
      res.setHeader(
        "Strict-Transport-Security",
        "max-age=31536000; includeSubDomains"
      );
    }
    next();
  });

  app.use(
    "/static",
    express.static(path.join(ROOT_DIR, "static"), { index: false })
  );

  // Keep the raw request body for Paystack webhook signature verification.
  app.use(
    "/payments/paystack/webhook",
    express.raw({ type: () => true, limit: "1mb" })
  );
  app.use(express.urlencoded({ extended: false, limit: "1mb" }));
  app.use(express.json({ limit: "1mb" }));

  app.use(
    session({
      name: "kofdom.sid",
      secret: config.secretKey,
      store: sessionStore || undefined,
      resave: false,
      saveUninitialized: false,
      cookie: {
        httpOnly: true,
        sameSite: "lax",
        secure: Boolean(config.sessionCookieSecure),
        maxAge: config.sessionMaxAgeMs || 8 * 60 * 60 * 1000,
        path: "/",
      },
    })
  );

  // Per-request template helpers, flash message plumbing and render wrapper.
  app.use((req, res, next) => {
    res.locals.config = viewConfig(config);
    res.locals.current_year = new Date().getFullYear();
    res.locals.endpoint = "";
    res.locals.title = "";
    res.locals.flashes = [];
    res.locals.request_url = `${req.protocol}://${req.get("host")}${req.originalUrl}`;
    res.locals.csrf_token = () => ensureCsrfToken(req);
    res.locals.page_url = (pageNumber) => {
      const params = new URLSearchParams();
      for (const [key, value] of Object.entries(req.query || {})) {
        if (value === undefined || value === null) continue;
        params.set(key, Array.isArray(value) ? value[0] : String(value));
      }
      params.set("page", String(pageNumber));
      const basePath = `${req.baseUrl || ""}${req.path}`;
      return `${basePath}?${params.toString()}`;
    };

    const priorFlashes = Array.isArray(req.session?.flash)
      ? req.session.flash.splice(0)
      : [];
    req.flash = (category, message) => {
      if (!req.session) return;
      if (!Array.isArray(req.session.flash)) req.session.flash = [];
      req.session.flash.push({ category, message });
    };

    const originalRender = res.render.bind(res);
    res.render = (view, options, callback) => {
      let locals = options || {};
      if (typeof options === "function") {
        callback = options;
        locals = {};
      }
      const pending = Array.isArray(req.session?.flash)
        ? req.session.flash.slice()
        : [];
      // Rendering consumes any flashes generated in this request.
      if (pending.length && req.session) req.session.flash = [];
      const flashes = [...priorFlashes, ...pending];
      return originalRender(view, { ...locals, flashes }, callback);
    };
    next();
  });

  // CSRF protection for state-changing form posts (webhook is HMAC-signed).
  app.use((req, res, next) => {
    if (req.path === "/payments/paystack/webhook") return next();
    if (!["POST", "PUT", "PATCH", "DELETE"].includes(req.method)) {
      return next();
    }
    const expected = req.session?.csrfToken;
    const body = req.body || {};
    const supplied =
      body.csrf_token || body._csrf || req.get("X-CSRF-Token");
    if (
      !expected ||
      !supplied ||
      !safeCompare(String(expected), String(supplied))
    ) {
      return renderError(
        res,
        400,
        "Bad Request",
        "Invalid or missing security token. Please reload the page and try again."
      );
    }
    return next();
  });

  // Templates (Nunjucks, autoescaped).
  const env = nunjucks.configure(path.join(ROOT_DIR, "templates"), {
    express: app,
    autoescape: true,
    noCache: Boolean(config.testing),
  });
  env.addFilter("money", formatPesewas);
  env.addFilter("min", (values) => Math.min(...values.map(Number)));
  env.addGlobal("url_for", urlFor);

  const limiter = new LoginLimiter({
    maxAttempts: config.loginMaxAttempts,
    windowSeconds: config.loginLockoutSeconds,
  });
  const ctx = { config, db, logger, limiter };

  app.use(createPublicRouter(ctx));
  app.use(createAdminRouter(ctx));

  app.use((req, res) =>
    renderError(
      res,
      404,
      "Page Not Found",
      "The page you are looking for does not exist."
    )
  );

  // eslint-disable-next-line no-unused-vars
  app.use((err, req, res, next) => {
    if (res.headersSent) return next(err);
    if (err && (err.type === "entity.parse.failed" || err.status === 400)) {
      return renderError(
        res,
        400,
        "Bad Request",
        err.expose && err.message
          ? err.message
          : "The request could not be processed."
      );
    }
    logger.error("Unhandled error:", err);
    if (req.session) req.session.flash = [];
    return renderError(
      res,
      500,
      "Server Error",
      "Something went wrong on our side. Please try again."
    );
  });

  app.locals.config = config;
  app.locals.db = db;
  app.locals.loginLimiter = limiter;
  app.locals.logger = logger;
  app.locals.close = async () => {
    if (!ownsDb) return;
    if (typeof db.end === "function") await db.end();
    else if (typeof db.close === "function") await db.close();
  };

  return app;
}
