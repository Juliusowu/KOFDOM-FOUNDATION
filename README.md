# KOFDOM Foundation Website

The KOFDOM Foundation website and admin panel, built with **Node.js, Express,
Nunjucks and PostgreSQL (Supabase)**, designed to deploy on **Render**.

KOFDOM Foundation is a community-focused charitable organisation in Ghana. The
site publishes its programmes and events, accepts donation pledges and Paystack
online payments, and gives administrators a private panel for donations,
projects, beneficiaries, volunteers, events, messages and reports.

> The legacy Flask + SQLite backend has been removed. Existing SQLite data
> (`kofdom.db`) is intentionally **not** migrated; the PostgreSQL schema and
> seed data are created automatically on first startup.

## Features

### Public website

- Home page with live confirmed-donation totals, beneficiary counts and
  featured project progress bars.
- About, Projects, Events (upcoming and past), Volunteer, Donate and Contact.
- Donations can be allocated to a project. Each pledge gets a unique reference
  (`KFD-YYYYMMDDHHMMSS-XXXX`), a receipt panel and Mobile Money / bank payment
  instructions.
- Paystack online checkout: card and Mobile Money payments are verified
  server-side via the callback and a signed webhook, with retry support.
- Contact messages and volunteer sign-ups are stored for the admin team, with
  validation and duplicate-volunteer protection.
- SEO basics: per-page meta descriptions, Open Graph tags, `robots.txt`,
  `sitemap.xml`, favicon and accessible markup.

### Admin panel (`/admin`)

- Session login with scrypt-hashed passwords, login throttling and admin
  password change.
- Dashboard with confirmed/pending totals, unread messages and counts.
- Donations: search, status filter, confirm, reject, delete, CSV export.
- Projects, beneficiaries, volunteers, events and messages CRUD, with search
  where relevant.
- Reports by status, month, purpose, payment method and project; CSV exports for
  donations, projects, beneficiaries, volunteers, events and messages.

### Security and robustness

- CSRF tokens on all state-changing requests (timing-safe comparison); the
  Paystack webhook is exempt and authenticated with HMAC-SHA512 over the raw
  request body.
- `HttpOnly`, `SameSite=Lax` session cookies, `Secure` when
  `SESSION_COOKIE_SECURE=1`; sessions are regenerated on login.
- Security headers: CSP, `X-Frame-Options`, `nosniff`, referrer policy,
  `Permissions-Policy`, HSTS over HTTPS; `trust proxy` enabled for Render.
- Login lockout after 5 failed attempts (15-minute window by default).
- Parameterised SQL everywhere; integer money stored in pesewas.

## Tech stack

- **Node.js 22+**, Express 4, Nunjucks templates, `express-session`.
- **PostgreSQL / Supabase** accessed with `pg`.
- **Nodemailer** for optional SMTP email notifications.
- **Tests:** `node --test`, `supertest`, in-memory PostgreSQL via
  `@electric-sql/pglite`.

## Project structure

```
src/server.js          Production entry point (`npm start`)
src/app.js             Express app factory (middleware, routes, rendering)
src/config.js          Environment configuration
src/db.js              pg adapter, schema/seed initialization, query helpers
src/auth.js            scrypt password hashing, login limiter, requireAdmin
src/money.js           Pesewa amount parsing/formatting
src/validation.js      Shared validation helpers
src/payments.js        Paystack API client + webhook signature verification
src/http.js            fetch seam used by Paystack (overridable in tests)
src/mail.js            Optional SMTP mail (nodemailer), never throws
src/urls.js            url_for implementation for Nunjucks templates
src/routes/public.js   Public pages, forms, donations, Paystack callback/webhook
src/routes/admin.js    Admin login, dashboard, CRUD, reports, CSV exports
src/routes/common.js   Route helpers (method guard, error rendering, CSRF-safe compare)
api/index.js           Vercel serverless entry point (runs the Express app)
templates/             Nunjucks templates
static/                Public CSS, JS and favicons
supabase/schema.sql    Complete PostgreSQL schema + seed data (optional manual setup)
tests/                 Node test suite
render.yaml            Render Blueprint for deployment
vercel.json            Vercel routing and function bundle configuration
```

## Running locally

Requires **Node.js 22+** and a PostgreSQL database (Supabase recommended).

```bash
npm install
cp .env.example .env
# Edit .env: set DATABASE_URL (Supabase connection string), SECRET_KEY,
# ADMIN_USERNAME and ADMIN_PASSWORD.
npm start
```

- Website: http://127.0.0.1:5000
- Admin panel: http://127.0.0.1:5000/admin/login

The app reads `.env` automatically (existing shell environment variables take
precedence). On startup it creates the tables, indexes and seed data if they
do not exist:

- Two demo projects (`Education Support Program`, `Community Health Outreach`)
  when the `projects` table is empty.
- The first administrator from `ADMIN_USERNAME` / `ADMIN_PASSWORD` when
  `admin_users` is empty. If `ADMIN_PASSWORD` is not set, the fallback password
  `admin123` is used and a warning is logged; set a strong password or change
  it immediately under **Admin → Password**.

If `DATABASE_URL` is missing the server exits with a clear error message.

You can also create the schema ahead of time by pasting
[`supabase/schema.sql`](supabase/schema.sql) into the Supabase SQL editor; the
app's startup initialization is idempotent.

## Configuration

Copy `.env.example` to `.env` for local development and set these variables:

| Variable | Default | Purpose |
|---|---|---|
| `NODE_ENV` | `development` | Set to `production` on Render |
| `PORT` / `HOST` | `5000` / `0.0.0.0` | HTTP bind address |
| `DATABASE_URL` | — (required) | Supabase Postgres URI (use the transaction pooler, port 6543) |
| `DB_SSL` | on for non-localhost | TLS for the Postgres connection |
| `SECRET_KEY` | random per process | Session cookie signing key; set a long random value |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | `admin` / `admin123` fallback | First admin, seeded only when `admin_users` is empty |
| `SESSION_COOKIE_SECURE` | `0` | Set to `1` behind HTTPS (required on Render) |
| `LOGIN_MAX_ATTEMPTS` / `LOGIN_LOCKOUT_SECONDS` | `5` / `900` | Login throttling |
| `CONTACT_EMAIL`, `CONTACT_PHONE`, `CONTACT_LOCATION` | site contact details | Shown on the website |
| `MOMO_NUMBER`, `MOMO_NAME` | `0595378657`, `KOFDOM Foundation` | Mobile Money instructions |
| `BANK_NAME`, `BANK_ACCOUNT_NAME`, `BANK_ACCOUNT_NUMBER` | empty | Optional bank transfer instructions |
| `MAIL_ENABLED` | `0` | Turn SMTP email notifications on/off |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_USE_TLS`, `MAIL_FROM` | — / `587` / `1` / `no-reply@kofdomfoundation.org` | SMTP settings when mail is enabled |
| `ADMIN_EMAIL` | contact email | Where contact/donation notifications are sent |
| `PAYSTACK_SECRET_KEY`, `PAYSTACK_PUBLIC_KEY` | empty | Paystack API keys; Paystack is hidden when the secret key is empty |
| `PAYSTACK_ENABLED` | on when secret key set | Set to `0` to disable Paystack explicitly |
| `PAYSTACK_CURRENCY` | `GHS` | Checkout currency |
| `PAYSTACK_CALLBACK_URL` | request host + `/payments/paystack/callback` | Override the callback URL in production |
| `PAYSTACK_BASE_URL`, `PAYSTACK_TIMEOUT` | `https://api.paystack.co`, `15` | API base URL and timeout in seconds |

## Database and money storage

- All monetary amounts are stored as integer **pesewas**
  (`amount_pesewas`, `target_pesewas`, `raised_pesewas`) and formatted as
  `GHS 1,234.56` in templates.
- Donation statuses are `Pending`, `Confirmed` and `Rejected`. Only
  `Confirmed` donations count toward homepage and project totals.
- Project totals combine offline `raised_pesewas` with the sum of confirmed
  donations linked to that project.
- Paystack references are unique per donation. A partial unique index on
  `donations(paystack_reference)` prevents duplicate gateway references and
  makes callback/webhook handling safe on repeated deliveries.

## Paystack online payments

1. Add your Paystack keys (`sk_test_...`, `pk_test_...` while testing) to
   `.env` or the Render environment. Never commit real keys.
2. On Render, set `PAYSTACK_CALLBACK_URL` to
   `https://<your-service>.onrender.com/payments/paystack/callback`.
3. Configure the webhook URL in the Paystack dashboard as
   `https://<your-service>.onrender.com/payments/paystack/webhook`.

Flow:

- Submitting the donate form with method Paystack saves a `Pending` pledge and
  initializes a hosted checkout transaction.
- The browser returns to the callback. The server verifies the transaction
  with Paystack, checks amount and currency, confirms the donation and credits
  the linked project.
- The signed webhook (`charge.success` / `charge.failed`) is a backup when the
  browser does not return. Invalid signatures receive `401`; malformed signed
  payloads receive `400`. Repeated deliveries do not double-confirm or resend
  emails.
- Failed or abandoned checkouts remain `Pending` and can be retried from the
  receipt with a fresh Paystack reference.

## Email notifications

Email is disabled by default (`MAIL_ENABLED=0`); messages are logged instead.
Set `MAIL_ENABLED=1` and the SMTP settings to send donation receipts, admin
notifications and contact-form notifications. Mail failures are logged and
never break a request.

## Running the tests

```bash
npm test
```

The suite uses `node --test`, `supertest` and an in-memory PGlite PostgreSQL
database, so no database or network is required. Coverage includes:

- money parsing/formatting and invalid numeric inputs (NaN/Infinity/rounding)
- public pages, project totals, upcoming/past events, forms and validation
- CSRF, security headers, session cookie flags, login throttling and password
  changes
- donation workflow, confirm/reject/delete, pagination, search and CSV escaping
- reports and CSV exports (including Paystack columns)
- optional mail behavior and failures
- Paystack initialization, callback verification, webhook signature/payload
  checks, idempotency, retries and stale confirmations
- PostgreSQL schema/indexes, seed data, `initDb` idempotency, admin seeding and
  missing `DATABASE_URL` / `SECRET_KEY` handling

## Deploying to Render

The repository includes [`render.yaml`](render.yaml) as a Render Blueprint:

- Runtime: Node (`npm ci`, `npm start`), health check at `/`.
- `SECRET_KEY` is generated by Render.
- `SESSION_COOKIE_SECURE=1` and `DB_SSL=1` are set for HTTPS/production.
- Provide your Supabase `DATABASE_URL` (transaction pooler URI, port 6543) and
  a strong `ADMIN_PASSWORD` when prompted.
- Optionally provide Paystack keys, `PAYSTACK_CALLBACK_URL`, and SMTP settings.

Steps:

1. Create a Supabase project and copy the PostgreSQL connection string
   (include `?sslmode=require`).
2. In Render, choose **New → Blueprint** and select this repository.
3. Fill in the `sync: false` environment variables (`DATABASE_URL`,
   `ADMIN_PASSWORD`, and any Paystack/SMTP values).
4. Deploy. The app creates its schema and seed data on first boot; open
   `/admin/login` and sign in.
5. Set the Paystack callback and webhook URLs to your Render service URL.

Notes:

- Sessions are backed by PostgreSQL via `connect-pg-simple` (the `session`
  table is created automatically), so admin sessions survive restarts and work
  across serverless instances.
- Render terminates HTTPS at its proxy; the app trusts the forwarded protocol
  and marks session cookies `Secure` when `SESSION_COOKIE_SECURE=1`.
- Startup creates the schema and seed data automatically if it does not exist.
- Do not commit `.env` or enable Supabase's anon/authenticated table access for
  these tables; the app talks to Postgres directly with `pg`.

## Deploying to Vercel

The same Express app can run on Vercel as a single Node.js serverless function:
Vercel serves the public frontend, admin panel, Paystack callback and webhook.

1. In Vercel, import the GitHub repository.
2. Leave the framework preset as **Other**, root directory blank, and use the
   default build command (`npm install`). `vercel.json` rewrites every request
   to `api/index.js` and bundles `templates/**` and `static/**` with the
   function.
3. Add the same environment variables as Render, including:
   ```text
   NODE_ENV=production
   DATABASE_URL=<Supabase transaction pooler URI with URL-encoded password>
   DB_SSL=1
   SECRET_KEY=<long random string>
   ADMIN_USERNAME=admin
   ADMIN_PASSWORD=<admin password>
   SESSION_COOKIE_SECURE=1
   ```
   Add Paystack/SMTP values if those features are enabled.
4. Deploy. The Supabase schema is already initialized, so schema creation is
   skipped on Vercel cold starts. If you point Vercel at a fresh database, set
   `DB_INIT_ON_START=1` for the first deploy (then remove it).
5. Set the Paystack callback and webhook URLs to the Vercel domain:
   - `https://<vercel-domain>/payments/paystack/callback`
   - `https://<vercel-domain>/payments/paystack/webhook`

Notes:

- Vercel sessions are stored in the Supabase `session` table automatically.
- If you use a custom domain on Vercel, update `PAYSTACK_CALLBACK_URL` and the
  Paystack dashboard URLs to that domain.
- Render and Vercel can both connect to the same Supabase database. Use one as
  your primary public domain, or keep Render as a backup/API host if needed.
