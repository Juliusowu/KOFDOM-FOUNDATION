/**
 * Vercel serverless entry point for KOFDOM Foundation.
 *
 * The whole Express app (public frontend, admin panel, Paystack callback and
 * webhook) runs as one Node.js function. Sessions are stored in Supabase so
 * admin logins survive across serverless instances.
 */

import { createApp } from "../src/app.js";
import { createConfig } from "../src/config.js";
import { createPgAdapter } from "../src/db.js";

let appPromise = null;

async function getApp() {
  if (!appPromise) {
    appPromise = (async () => {
      const config = createConfig();
      const db = createPgAdapter(config.databaseUrl, { ssl: config.dbSsl });

      return createApp(
        {},
        {
          config,
          db,
          // The Supabase schema was initialized ahead of time. Avoid running
          // DDL on every cold start unless explicitly requested.
          skipInit: process.env.DB_INIT_ON_START !== "1",
        }
      );
    })().catch((error) => {
      appPromise = null;
      throw error;
    });
  }

  return appPromise;
}

export default async function handler(req, res) {
  try {
    const app = await getApp();
    return app(req, res);
  } catch (error) {
    console.error("[vercel] Request failed:", error?.message || error);
    if (!res.headersSent) {
      res.statusCode = 500;
      res.setHeader("Content-Type", "text/plain; charset=utf-8");
    }
    res.end("The service is temporarily unavailable.");
  }
}
