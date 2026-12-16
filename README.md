# KOFDOM Foundation Website

A Flask + SQLite website and admin panel for KOFDOM Foundation, a community-focused
charitable organisation in Ghana.

## Features

### Public website
- **Home** with live impact statistics, programme overview and featured projects with progress bars.
- **About**, **Projects**, **Events** (upcoming and past), **Volunteer**, **Donate** and **Contact**.
- Donations can be allocated to a specific project. Each pledge gets a unique reference
  (`KFD-YYYYMMDDHHMMSS-XXXX`), a receipt panel and Mobile Money / bank payment instructions.
- **Paystack online payments**: donors can choose Paystack to pay by card or Mobile Money on
  Paystack's hosted checkout. Payments are verified server-side and the donation is confirmed
  automatically, with a signed webhook as a backup.
- Contact form messages are stored for the admin team.
- SEO basics: meta descriptions, Open Graph tags, `robots.txt`, `sitemap.xml`, favicon.
- Responsive layout with mobile navigation, skip link, labelled form controls and keyboard focus styles.

### Admin panel (`/admin`)
- Session login against hashed passwords in the `admin_users` table, with login rate limiting.
- Dashboard with confirmed/pending donations, volunteer, beneficiary, project, event and message counts.
- **Donations**: search, filter by status, pagination; confirm, reject and delete;
  Paystack gateway status is shown for each online pledge.
- **Beneficiaries**: add, edit, delete, search, pagination.
- **Volunteers**: view, edit, delete, search, pagination.
- **Projects**: add, edit, delete; offline funds and confirmed online donations are combined automatically.
- **Events**: add, edit, delete; public page separates upcoming and past events.
- **Messages**: contact inbox with search, mark handled / unread and delete.
- **Reports**: donations by status, month, purpose, project and payment method, with CSV exports
  for all record types (donations, beneficiaries, volunteers, projects, events, messages).
- **Password**: change the administrator password.

### Security and robustness
- CSRF tokens on every POST form; destructive/sensitive actions are POST-only.
- Admin credentials seeded from environment variables and stored as password hashes.
- No hard-coded secret key: `SECRET_KEY` comes from the environment (a random per-process key is
  generated with a warning if unset).
- Security headers (CSP, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy`, HSTS over HTTPS).
- Server-side validation for every form; amounts use `Decimal` and are stored as integer pesewas.
- Request-scoped database connections with automatic rollback/close on teardown.
- Optional SMTP email notifications (receipts, confirmations, admin alerts).
- Paystack checkout uses only server-side API calls: the secret key never reaches the browser.
  Callbacks are verified with Paystack, amounts/currency are checked in pesewas, webhooks are
  validated with the `x-paystack-signature` HMAC-SHA512 header, and confirmations are idempotent.

## Project structure

```
app.py                  Entry point (create_app + local dev server)
requirements.txt        Python dependencies (Flask)
kofdom/
  __init__.py           Application factory, config, CSRF, security headers, error handlers
  db.py                 Schema, migrations, seeding, query helpers
  public.py             Public blueprint
  admin.py              Admin blueprint
  auth.py               admin_required decorator and login rate limiter
  validation.py         Shared input validators
  money.py              Decimal/pesewas helpers
  env.py                Minimal .env loader used by app.py for local development
  payments.py           Paystack API client, webhook signature and response helpers
  mail.py               Optional SMTP sender
templates/              Jinja templates (base + public + admin/)
static/                 style.css, app.js, favicon.svg, favicon.ico
tests/                  unittest suite
kofdom.db               SQLite database (git-ignored; created/migrated automatically)
```

## Running locally

Requires Python 3.10+.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Local convenience: app.py loads a git-ignored .env file automatically.
cp .env.example .env
# Edit .env to set SECRET_KEY, ADMIN_USERNAME, ADMIN_PASSWORD and (for online
# payments) PAYSTACK_SECRET_KEY / PAYSTACK_PUBLIC_KEY. Existing shell exports
# take precedence over values in .env.

python app.py
```

- Website: <http://127.0.0.1:5000>
- Admin: <http://127.0.0.1:5000/admin/login>

On first start the database is created automatically (or an existing legacy
`kofdom.db` is migrated in place without losing data). Demo projects and the first
admin user are seeded. If `ADMIN_PASSWORD` is not set, the initial password defaults
to `admin123` and a warning is logged — change it immediately under **Admin → Password**.

Other launch options:

```bash
flask --app app run              # schema is initialised by the app factory
gunicorn "app:app"               # production WSGI server (install gunicorn separately)
```

## Configuration (environment variables)

| Variable | Default | Purpose |
|---|---|---|
| `SECRET_KEY` | random per process | Flask session signing key — **set in production** |
| `DATABASE` | `./kofdom.db` | SQLite database path |
| `ADMIN_USERNAME` | `admin` | Username seeded on first run |
| `ADMIN_PASSWORD` | `admin123` (dev only) | Password seeded on first run |
| `HOST` / `PORT` | `127.0.0.1` / `5000` | Local dev server bind address |
| `FLASK_DEBUG` | `0` | Set to `1` for the local debug server only |
| `SESSION_COOKIE_SECURE` | `0` | Set to `1` when serving over HTTPS |
| `LOGIN_MAX_ATTEMPTS` | `5` | Failed logins before temporary lockout |
| `LOGIN_LOCKOUT_SECONDS` | `900` | Lockout window in seconds |
| `CONTACT_EMAIL` | `juliusowusuofori@gmail.com` | Email shown in contact page/footer |
| `CONTACT_PHONE` | `+233 59 537 8657` | Phone shown in contact page/footer |
| `CONTACT_LOCATION` | `Ghana` | Location shown on the site |
| `MOMO_NUMBER` / `MOMO_NAME` | `0595378657` / `KOFDOM Foundation` | Mobile Money instructions |
| `BANK_NAME`, `BANK_ACCOUNT_NAME`, `BANK_ACCOUNT_NUMBER` | empty | Shown when account number is set |
| `MAIL_ENABLED` | `0` | Set to `1` to send real emails |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_USE_TLS` | empty / `587` / TLS on | SMTP settings |
| `MAIL_FROM` | `no-reply@kofdomfoundation.org` | Sender address |
| `ADMIN_EMAIL` | same as `CONTACT_EMAIL` | Receives donation, volunteer and contact alerts |
| `PAYSTACK_ENABLED` | on when `PAYSTACK_SECRET_KEY` is set | Set to `0` to disable online checkout |
| `PAYSTACK_SECRET_KEY` | empty | Paystack secret key (`sk_test_...` / `sk_live_...`) — **keep server-side** |
| `PAYSTACK_PUBLIC_KEY` | empty | Paystack public key (kept for reference/future inline checkout; not required for hosted checkout) |
| `PAYSTACK_CURRENCY` | `GHS` | Currency sent to Paystack |
| `PAYSTACK_CALLBACK_URL` | auto (`/payments/paystack/callback` on current host) | Override the public URL Paystack returns donors to |
| `PAYSTACK_BASE_URL` | `https://api.paystack.co` | API base (change only for a proxy/sandbox) |
| `PAYSTACK_TIMEOUT` | `15` | API request timeout in seconds |

## Database and money storage

- Amounts are stored as **integer pesewas** (`amount_pesewas`, `target_pesewas`, `raised_pesewas`).
- A project's displayed total is `raised_pesewas` (offline/other funds entered in admin) **plus**
  the sum of **Confirmed** donations linked to that project. Pending and rejected donations never count.
- Public "Beneficiaries Reached" is the sum of project beneficiary counts.
- Existing databases (including those migrated by the previous release) are upgraded on startup:
  tables are rebuilt with pesewas columns, legacy duplicate references are made unique, and the
  Paystack columns (`paystack_reference`, `paystack_status`, `paystack_paid_at`,
  `gateway_response`) are added if missing. All existing rows are preserved.

## Paystack online payments

1. Create/collect your API keys in the Paystack dashboard (use **test keys** while testing:
   `sk_test_...` / `pk_test_...`).
2. Set environment variables and restart the app:

   ```bash
   export PAYSTACK_SECRET_KEY="sk_test_..."
   export PAYSTACK_PUBLIC_KEY="pk_test_..."
   # Optional; defaults to on whenever the secret key is present
   export PAYSTACK_ENABLED=1
   # Recommended in production, e.g. https://kofdomfoundation.org/payments/paystack/callback
   export PAYSTACK_CALLBACK_URL="https://your-public-domain/payments/paystack/callback"
   ```

3. In the Paystack dashboard, set the webhook URL to
   `https://your-public-domain/payments/paystack/webhook` (test and live modes each have their
   own webhook settings). The webhook is optional but recommended as a backup for when a donor
   closes the browser before the callback completes.
4. Open `/donate`: a "Pay Online with Paystack" notice and a **Paystack** payment method option
   appear. The Donate page hides the option when no secret key is configured.

### How the flow works

- Submitting a Paystack pledge creates a **Pending** donation and calls Paystack's
  `/transaction/initialize` with the amount in pesewas, donor email, our donation reference,
  callback URL and metadata.
- The donor is redirected to the HTTPS `authorization_url` returned by Paystack (the Hosted
  Checkout). If initialization fails (bad key, network error, invalid response), the pledge is
  still saved as Pending and the donor sees the receipt with manual Mobile Money/bank
  instructions and a **Pay now with Paystack** retry button.
- On return, `/payments/paystack/callback` calls `/transaction/verify/<reference>` server-side.
  The donation is marked **Confirmed** only when the status is `success` and the amount and
  currency match the pledge exactly. A confirmation email is sent when mail is enabled, the
  project total updates and the receipt shows the confirmed status. If the donor retries, a
  fresh Paystack reference (`<donation-reference>-XXXX`) is generated so Paystack does not reject
  the reference as a duplicate.
- `/payments/paystack/webhook` (POST, CSRF-exempt, authenticated by the
  `x-paystack-signature` HMAC-SHA512 header) handles `charge.success` idempotently and marks
  `charge.failed` attempts without confirming them. Invalid signatures receive HTTP 401.
- Non-Paystack donations (Mobile Money, Bank Transfer, Cash) keep the manual flow: the admin
  confirms the pledge after receiving payment.
- The admin **Donations** page shows the Paystack status alongside each method; **Reports** adds
  a "By Payment Method" breakdown; donation CSV exports include the Paystack reference, status,
  paid-at time and gateway response.

### Testing online payments locally (no domain or tunnel needed)

- With **test keys** (`sk_test_...`, `pk_test_...`) in `.env` (or exported), restart
  `python3 app.py` and open <http://127.0.0.1:5000/donate>. The Paystack option appears once
  a secret key is present.
- The default callback URL is `http://127.0.0.1:5000/payments/paystack/callback` (set it in
  `.env` as `PAYSTACK_CALLBACK_URL` or let the app derive it from the request host). The 302
  redirect back to the browser callback still confirms the payment locally through server-side
  verification, so no hosted domain is required for browser testing.
- Paystack's webhook cannot reach `127.0.0.1` directly. The webhook is a backup, not required
  for the normal browser flow; the callback confirms the donation synchronously. If you want to
  test webhook delivery locally, run a tunnel (e.g. `ngrok http 5000`) and set both
  `PAYSTACK_CALLBACK_URL` and the Paystack dashboard webhook URL to
  `https://<tunnel-host>/payments/paystack/callback` and
  `https://<tunnel-host>/payments/paystack/webhook`.
- Use the test cards / test Mobile Money details from the Paystack dashboard. No real money
  moves with test keys.
- Automated tests mock the Paystack HTTP API and webhook signature; see `tests/test_paystack.py`
  for the full flow, failure, retry, mismatch, idempotency and CSV/report coverage.

## Running the tests

```bash
python3 -m unittest discover -s tests -v
```

The suite uses only the standard library `unittest` and a temporary database per test.
It covers database setup and legacy migration (including adding Paystack columns to older
pesewas databases), CSRF, security headers, login and rate limiting, password hashing and
change, donation validation (including the `nan`/`inf` regression), payment/receipt flow,
confirm/reject/delete, project funding totals, events past/upcoming filtering, full CRUD for
all admin resources, contact inbox, volunteer duplicate prevention, XSS escaping,
pagination/search, reports, CSV exports, email notifications, and the Paystack integration
(hosted checkout initialization, callback verification, amount/currency mismatch rejection,
webhook signature validation, idempotent confirmations, retry references, disabled/misconfigured
fallback and admin/export visibility).

## Production notes

- Run behind HTTPS with a WSGI server (e.g. Gunicorn) and set `SECRET_KEY`,
  `ADMIN_PASSWORD`, and `SESSION_COOKIE_SECURE=1`.
- The login rate limiter is in-memory; for multiple workers use a shared store such as
  Redis with Flask-Limiter.
- Back up `kofdom.db` regularly. It is excluded from git via `.gitignore`.
- Email sending is off by default; configure SMTP variables and `MAIL_ENABLED=1` to enable.
- Online payments are processed through Paystack Hosted Checkout. Configure strong keys in the
  environment (never commit them), set the webhook URL in the Paystack dashboard for both test
  and live modes, and use an HTTPS public domain so `PAYSTACK_CALLBACK_URL` is correct.
- Mobile Money/bank/cash pledges still rely on manual admin confirmation after payment is received.
- Keep one worker for the in-memory login rate limiter or back it with a shared store, and run
  SQLite on a persistent writable disk with regular backups.
