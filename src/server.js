/** Production entry point for the KOFDOM Foundation website. */

import "dotenv/config";

import { createConfig } from "./config.js";
import { createApp } from "./app.js";

async function main() {
  const config = createConfig();
  const app = await createApp({}, { config });

  const server = app.listen(config.port, config.host, () => {
    console.log("\nKOFDOM Foundation is running");
    console.log(`  Site:   http://127.0.0.1:${config.port}/`);
    console.log(`  Admin:  http://127.0.0.1:${config.port}/admin/login\n`);
  });

  let shuttingDown = false;
  const shutdown = (signal) => {
    if (shuttingDown) return;
    shuttingDown = true;
    console.log(`\n[server] ${signal} received, shutting down...`);
    server.close(async () => {
      try {
        if (typeof app.locals.close === "function") await app.locals.close();
      } finally {
        process.exit(0);
      }
    });
    // Don't hang forever if an idle connection keeps the server open.
    setTimeout(() => process.exit(1), 10_000).unref();
  };
  process.on("SIGINT", () => shutdown("SIGINT"));
  process.on("SIGTERM", () => shutdown("SIGTERM"));
}

main().catch((error) => {
  console.error("[server] Failed to start:", error?.message || error);
  process.exit(1);
});
