"""Optional SMTP email notifications.

When ``MAIL_ENABLED`` is false (the default) messages are logged instead of
sent, so the site works out of the box without an SMTP server. Failures never
break a user request.
"""

import smtplib
from email.message import EmailMessage


def send_email(app, to_address, subject, body):
    """Send a plain-text email. Returns True only when actually delivered."""
    if not to_address:
        return False

    if not app.config.get("MAIL_ENABLED"):
        app.logger.info(
            "MAIL_ENABLED is off; skipping email to %s with subject %r",
            to_address,
            subject,
        )
        return False

    host = app.config.get("SMTP_HOST")
    if not host:
        app.logger.warning("MAIL_ENABLED is on but SMTP_HOST is not configured.")
        return False

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = app.config.get("MAIL_FROM") or "no-reply@kofdomfoundation.org"
    message["To"] = to_address
    message.set_content(body)

    try:
        port = int(app.config.get("SMTP_PORT") or 587)
        with smtplib.SMTP(host, port, timeout=10) as smtp:
            if app.config.get("SMTP_USE_TLS", True):
                smtp.starttls()
            user = app.config.get("SMTP_USER")
            if user:
                smtp.login(user, app.config.get("SMTP_PASSWORD") or "")
            smtp.send_message(message)
        return True
    except Exception:  # pragma: no cover - network errors are environment specific
        app.logger.exception("Failed to send email to %s", to_address)
        return False
