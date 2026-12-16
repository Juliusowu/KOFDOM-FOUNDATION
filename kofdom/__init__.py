"""KOFDOM Foundation application factory."""

import hmac
import os
import secrets
from datetime import timedelta

from flask import Flask, abort, render_template, request, session, url_for

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def _env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def create_app(config=None):
    app = Flask(
        __name__,
        template_folder=os.path.join(BASE_DIR, "templates"),
        static_folder=os.path.join(BASE_DIR, "static"),
    )

    env = os.environ
    app.config.from_mapping(
        DATABASE=env.get("DATABASE", os.path.join(BASE_DIR, "kofdom.db")),
        SECRET_KEY=env.get("SECRET_KEY"),
        ADMIN_USERNAME=env.get("ADMIN_USERNAME", "admin"),
        ADMIN_PASSWORD=env.get("ADMIN_PASSWORD"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=_env_bool("SESSION_COOKIE_SECURE", False),
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        LOGIN_MAX_ATTEMPTS=int(env.get("LOGIN_MAX_ATTEMPTS", "5")),
        LOGIN_LOCKOUT_SECONDS=int(env.get("LOGIN_LOCKOUT_SECONDS", "900")),
        SITE_NAME="KOFDOM Foundation",
        CONTACT_EMAIL=env.get("CONTACT_EMAIL", "juliusowusuofori@gmail.com"),
        CONTACT_PHONE=env.get("CONTACT_PHONE", "+233 59 537 8657"),
        CONTACT_LOCATION=env.get("CONTACT_LOCATION", "Ghana"),
        MOMO_NUMBER=env.get("MOMO_NUMBER", "0595378657"),
        MOMO_NAME=env.get("MOMO_NAME", "KOFDOM Foundation"),
        BANK_NAME=env.get("BANK_NAME", ""),
        BANK_ACCOUNT_NAME=env.get("BANK_ACCOUNT_NAME", ""),
        BANK_ACCOUNT_NUMBER=env.get("BANK_ACCOUNT_NUMBER", ""),
        MAIL_ENABLED=_env_bool("MAIL_ENABLED", False),
        MAIL_FROM=env.get("MAIL_FROM", "no-reply@kofdomfoundation.org"),
        ADMIN_EMAIL=env.get("ADMIN_EMAIL", env.get("CONTACT_EMAIL", "juliusowusuofori@gmail.com")),
        SMTP_HOST=env.get("SMTP_HOST", ""),
        SMTP_PORT=int(env.get("SMTP_PORT", "587")),
        SMTP_USER=env.get("SMTP_USER", ""),
        SMTP_PASSWORD=env.get("SMTP_PASSWORD", ""),
        SMTP_USE_TLS=_env_bool("SMTP_USE_TLS", True),
        PAYSTACK_ENABLED=_env_bool(
            "PAYSTACK_ENABLED", bool(env.get("PAYSTACK_SECRET_KEY"))
        ),
        PAYSTACK_PUBLIC_KEY=env.get("PAYSTACK_PUBLIC_KEY", ""),
        PAYSTACK_SECRET_KEY=env.get("PAYSTACK_SECRET_KEY", ""),
        PAYSTACK_BASE_URL=env.get(
            "PAYSTACK_BASE_URL", "https://api.paystack.co"
        ),
        PAYSTACK_CURRENCY=env.get("PAYSTACK_CURRENCY", "GHS"),
        PAYSTACK_TIMEOUT=int(env.get("PAYSTACK_TIMEOUT", "15")),
        PAYSTACK_CALLBACK_URL=env.get("PAYSTACK_CALLBACK_URL", ""),
        CSRF_EXEMPT_ENDPOINTS={"public.paystack_webhook"},
    )

    if config:
        app.config.update(config)

    if not app.config.get("SECRET_KEY"):
        if app.config.get("TESTING"):
            app.config["SECRET_KEY"] = "test-secret-key"
        else:
            app.config["SECRET_KEY"] = secrets.token_hex(32)
            app.logger.warning(
                "SECRET_KEY is not set; generated a random key for this process. "
                "Set SECRET_KEY in production so sessions survive restarts."
            )

    # Database bootstrap: always runs, including under WSGI / flask run.
    from .db import close_db, init_db

    used_default_admin = init_db(
        app.config["DATABASE"],
        admin_username=app.config.get("ADMIN_USERNAME"),
        admin_password=app.config.get("ADMIN_PASSWORD"),
    )
    if used_default_admin:
        app.logger.warning(
            "Seeded administrator account using the insecure default password. "
            "Set ADMIN_PASSWORD before first run, or change it from the admin panel."
        )

    app.teardown_appcontext(close_db)

    # ------------------------------------------------------------------
    # CSRF protection
    # ------------------------------------------------------------------
    def csrf_token():
        token = session.get("_csrf_token")
        if not token:
            token = secrets.token_urlsafe(32)
            session["_csrf_token"] = token
        return token

    @app.before_request
    def csrf_protect():
        if request.endpoint in app.config.get("CSRF_EXEMPT_ENDPOINTS", set()):
            return
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            expected = session.get("_csrf_token")
            supplied = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
            if (
                not expected
                or not supplied
                or not hmac.compare_digest(str(expected), str(supplied))
            ):
                abort(400, description="Invalid or missing security token. Please reload the page and try again.")

    # ------------------------------------------------------------------
    # Security headers
    # ------------------------------------------------------------------
    CSP = (
        "default-src 'self'; "
        "img-src 'self' data:; "
        "style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; "
        "form-action 'self'; "
        "base-uri 'self'; "
        "frame-ancestors 'none'"
    )

    @app.after_request
    def set_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Content-Security-Policy", CSP)
        if request.is_secure:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response

    # ------------------------------------------------------------------
    # Template helpers
    # ------------------------------------------------------------------
    from .money import format_pesewas

    app.jinja_env.filters["money"] = format_pesewas

    def page_url(page_number):
        args = request.args.to_dict()
        args["page"] = page_number
        return url_for(request.endpoint, **(request.view_args or {}), **args)

    @app.context_processor
    def inject_globals():
        from datetime import datetime as _dt

        return {
            "csrf_token": csrf_token,
            "current_year": _dt.now().year,
            "page_url": page_url,
        }

    app.jinja_env.globals["csrf_token"] = csrf_token

    from .auth import LoginLimiter

    app.extensions["login_limiter"] = LoginLimiter(
        max_attempts=app.config["LOGIN_MAX_ATTEMPTS"],
        window_seconds=app.config["LOGIN_LOCKOUT_SECONDS"],
    )

    # ------------------------------------------------------------------
    # Blueprints
    # ------------------------------------------------------------------
    from .admin import bp as admin_bp
    from .public import bp as public_bp

    app.register_blueprint(public_bp)
    app.register_blueprint(admin_bp)

    # ------------------------------------------------------------------
    # Error handlers
    # ------------------------------------------------------------------
    def render_error(code, title, message):
        return (
            render_template(
                "errors/error.html", code=code, title=title, message=message
            ),
            code,
        )

    @app.errorhandler(400)
    def handle_400(error):
        return render_error(
            400,
            "Bad Request",
            getattr(error, "description", None)
            or "The request could not be processed.",
        )

    @app.errorhandler(404)
    def handle_404(error):
        return render_error(
            404, "Page Not Found", "The page you are looking for does not exist."
        )

    @app.errorhandler(405)
    def handle_405(error):
        return render_error(
            405, "Method Not Allowed", "That action is not allowed on this address."
        )

    @app.errorhandler(500)
    def handle_500(error):
        return render_error(
            500, "Server Error", "Something went wrong on our side. Please try again."
        )

    return app
