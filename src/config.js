/** Environment-driven configuration for the KOFDOM Foundation app. */

function parseBool(value, defaultValue = false) {
  if (value === undefined || value === null) return defaultValue;
  return ["1", "true", "yes", "on"].includes(String(value).trim().toLowerCase());
}

function parseIntOr(value, fallback) {
  const parsed = Number.parseInt(String(value ?? "").trim(), 10);
  return Number.isFinite(parsed) ? parsed : fallback;
}

export function createConfig(env = process.env, overrides = {}) {
  const paystackSecret = env.PAYSTACK_SECRET_KEY ?? "";
  const config = {
    nodeEnv: env.NODE_ENV || "development",
    testing: false,
    port: parseIntOr(env.PORT, 5000),
    host: env.HOST || "0.0.0.0",

    databaseUrl: env.DATABASE_URL ?? "",
    dbSsl: parseBool(
      env.DB_SSL,
      Boolean(env.DATABASE_URL) &&
        !/localhost|127\.0\.0\.1/.test(env.DATABASE_URL ?? "")
    ),

    secretKey: env.SECRET_KEY ?? "",
    adminUsername: env.ADMIN_USERNAME ?? "admin",
    adminPassword: env.ADMIN_PASSWORD ?? "",
    sessionCookieSecure: parseBool(env.SESSION_COOKIE_SECURE, false),
    sessionMaxAgeMs: 8 * 60 * 60 * 1000,
    loginMaxAttempts: parseIntOr(env.LOGIN_MAX_ATTEMPTS, 5),
    loginLockoutSeconds: parseIntOr(env.LOGIN_LOCKOUT_SECONDS, 900),

    siteName: "KOFDOM Foundation",
    contactEmail: env.CONTACT_EMAIL ?? "juliusowusuofori@gmail.com",
    contactPhone: env.CONTACT_PHONE ?? "+233 59 537 8657",
    contactLocation: env.CONTACT_LOCATION ?? "Ghana",
    momoNumber: env.MOMO_NUMBER ?? "0595378657",
    momoName: env.MOMO_NAME ?? "KOFDOM Foundation",
    bankName: env.BANK_NAME ?? "",
    bankAccountName: env.BANK_ACCOUNT_NAME ?? "",
    bankAccountNumber: env.BANK_ACCOUNT_NUMBER ?? "",

    mailEnabled: parseBool(env.MAIL_ENABLED, false),
    mailFrom: env.MAIL_FROM ?? "no-reply@kofdomfoundation.org",
    adminEmail:
      env.ADMIN_EMAIL ?? env.CONTACT_EMAIL ?? "juliusowusuofori@gmail.com",
    smtpHost: env.SMTP_HOST ?? "",
    smtpPort: parseIntOr(env.SMTP_PORT, 587),
    smtpUser: env.SMTP_USER ?? "",
    smtpPassword: env.SMTP_PASSWORD ?? "",
    smtpUseTls: parseBool(env.SMTP_USE_TLS, true),

    paystackEnabled: parseBool(
      env.PAYSTACK_ENABLED,
      Boolean(paystackSecret)
    ),
    paystackPublicKey: env.PAYSTACK_PUBLIC_KEY ?? "",
    paystackSecretKey: paystackSecret,
    paystackBaseUrl: env.PAYSTACK_BASE_URL ?? "https://api.paystack.co",
    paystackCurrency: env.PAYSTACK_CURRENCY ?? "GHS",
    paystackTimeout: parseIntOr(env.PAYSTACK_TIMEOUT, 15),
    paystackCallbackUrl: env.PAYSTACK_CALLBACK_URL ?? "",
  };

  const cleanOverrides = {};
  for (const [key, value] of Object.entries(overrides || {})) {
    if (value !== undefined) cleanOverrides[key] = value;
  }
  if (
    cleanOverrides.adminEmail === undefined &&
    env.ADMIN_EMAIL === undefined &&
    cleanOverrides.contactEmail !== undefined
  ) {
    cleanOverrides.adminEmail = cleanOverrides.contactEmail;
  }
  if (
    cleanOverrides.paystackEnabled === undefined &&
    env.PAYSTACK_ENABLED === undefined &&
    cleanOverrides.paystackSecretKey !== undefined
  ) {
    cleanOverrides.paystackEnabled = Boolean(cleanOverrides.paystackSecretKey);
  }
  Object.assign(config, cleanOverrides);
  return config;
}
