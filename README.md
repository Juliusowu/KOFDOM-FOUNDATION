# KOFDOM Foundation Website

A Flask + SQLite website and admin panel for KOFDOM Foundation, a community-focused
charitable organisation in Ghana.

## Features

### Public website
- **Home** with live impact statistics, programme overview and featured projects with progress bars.
- **About**, **Projects**, **Events** (upcoming and past), **Volunteer**, **Donate** and **Contact**.
- Donations can be allocated to a specific project. Each pledge gets a unique reference
  (`KFD-YYYYMMDDHHMMSS-XXXX`), a receipt panel and Mobile Money / bank payment instructions.
- Contact form messages are stored for the admin team.
- SEO basics: meta descriptions, Open Graph tags, `robots.txt`, `sitemap.xml`, favicon.
- Responsive layout with mobile navigation, skip link, labelled form controls and keyboard focus styles.

### Admin panel (`/admin`)
- Session login against hashed passwords in the `admin_users` table, with login rate limiting.
- Dashboard with confirmed/pending donations, volunteer, beneficiary, project, event and message counts.
- **Donations**: search, filter by status, pagination; confirm, reject and delete.
- **Beneficiaries**: add, edit, delete, search, pagination.
- **Volunteers**: view, edit, delete, search, pagination.
- **Projects**: add, edit, delete; offline funds and confirmed online donations are combined automatically.
- **Events**: add, edit, delete; public page separates upcoming and past events.
- **Messages**: contact inbox with search, mark handled / unread and delete.
- **Reports**: donations by status, month, purpose and project, with CSV exports for all
  record types (donations, beneficiaries, volunteers, projects, events, messages).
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

# Recommended: set credentials before the very first run
export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
export ADMIN_USERNAME="admin"
export ADMIN_PASSWORD="choose-a-strong-password"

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

## Database and money storage

- Amounts are stored as **integer pesewas** (`amount_pesewas`, `target_pesewas`, `raised_pesewas`).
- A project's displayed total is `raised_pesewas` (offline/other funds entered in admin) **plus**
  the sum of **Confirmed** donations linked to that project. Pending and rejected donations never count.
- Public "Beneficiaries Reached" is the sum of project beneficiary counts.
- Existing databases created by the original single-file version are migrated on startup:
  tables are rebuilt with pesewas columns, duplicate references are made unique, and all rows are preserved.

## Running the tests

```bash
python3 -m unittest discover -s tests -v
```

The suite uses only the standard library `unittest` and a temporary database per test.
It covers database setup and legacy migration, CSRF, security headers, login and rate
limiting, password hashing and change, donation validation (including the `nan`/`inf`
regression), payment/receipt flow, confirm/reject/delete, project funding totals,
events past/upcoming filtering, full CRUD for all admin resources, contact inbox,
volunteer duplicate prevention, XSS escaping, pagination/search, reports, CSV exports and email notifications.

## Production notes

- Run behind HTTPS with a WSGI server (e.g. Gunicorn) and set `SECRET_KEY`,
  `ADMIN_PASSWORD`, and `SESSION_COOKIE_SECURE=1`.
- The login rate limiter is in-memory; for multiple workers use a shared store such as
  Redis with Flask-Limiter.
- Back up `kofdom.db` regularly. It is excluded from git via `.gitignore`.
- Email sending is off by default; configure SMTP variables and `MAIL_ENABLED=1` to enable.
- Payment confirmation is manual: the admin confirms a pledge after receiving the
  Mobile Money or bank transfer. Online card gateways are not integrated.
