"""Authentication helpers and login rate limiting."""

import time
from functools import wraps

from flask import flash, redirect, session, url_for


def admin_required(view):
    @wraps(view)
    def decorated(*args, **kwargs):
        if not session.get("admin"):
            flash("Please log in as administrator.", "error")
            return redirect(url_for("admin.login"))
        return view(*args, **kwargs)

    return decorated


class LoginLimiter:
    """Small in-memory login throttle keyed by client IP address.

    Suitable for a single-process deployment. For multi-worker production
    deployments use a shared store (e.g. Flask-Limiter with Redis).
    """

    def __init__(self, max_attempts=5, window_seconds=900):
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._failures = {}

    def _prune(self, key, now):
        cutoff = now - self.window_seconds
        attempts = [t for t in self._failures.get(key, []) if t > cutoff]
        if attempts:
            self._failures[key] = attempts
        else:
            self._failures.pop(key, None)
        return attempts

    def retry_after(self, key, now=None):
        """Return seconds until the key may try again, or 0 if not limited."""
        now = time.time() if now is None else now
        attempts = self._prune(key, now)
        if len(attempts) < self.max_attempts:
            return 0
        return max(1, int(attempts[0] + self.window_seconds - now) + 1)

    def record_failure(self, key, now=None):
        now = time.time() if now is None else now
        attempts = self._prune(key, now)
        attempts.append(now)
        self._failures[key] = attempts

    def reset(self, key):
        self._failures.pop(key, None)
