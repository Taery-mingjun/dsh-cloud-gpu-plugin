# -*- coding: utf-8 -*-
"""Short-lived in-memory WebUI session capability for human-decision routes."""
import secrets
import threading
import time
from http.cookies import SimpleCookie

COOKIE_NAME = "forge_ui_session"
SESSION_TTL_SECONDS = 7 * 24 * 60 * 60
_MAX_SESSIONS = 256
_LOCK = threading.RLock()
_SESSIONS = {}


def issue_ui_session(now=None):
    """Create a random server-tracked UI session; restart invalidates all sessions."""
    now = time.time() if now is None else float(now)
    token = secrets.token_urlsafe(32)
    with _LOCK:
        expired = [key for key, expiry in _SESSIONS.items() if expiry <= now]
        for key in expired:
            _SESSIONS.pop(key, None)
        if len(_SESSIONS) >= _MAX_SESSIONS:
            oldest = min(_SESSIONS, key=_SESSIONS.get)
            _SESSIONS.pop(oldest, None)
        _SESSIONS[token] = now + SESSION_TTL_SECONDS
    return token


def cookie_pair(token):
    """Return the Cookie request-header pair (without Set-Cookie attributes)."""
    return "%s=%s" % (COOKIE_NAME, token)


def set_cookie_header(token, secure=False):
    """Return the Set-Cookie header for a browser-only, HttpOnly session."""
    parts = [
        cookie_pair(token),
        "Path=/",
        "HttpOnly",
        "SameSite=Strict",
        "Max-Age=%d" % SESSION_TTL_SECONDS,
    ]
    if secure:
        parts.append("Secure")
    return "; ".join(parts)


def is_ui_session(headers, now=None):
    """Validate a session cookie against the server's in-memory allowlist."""
    if not hasattr(headers, "get"):
        return False
    raw = headers.get("Cookie", "") or headers.get("cookie", "")
    if not raw:
        return False
    parsed = SimpleCookie()
    try:
        parsed.load(str(raw))
    except Exception:
        return False
    morsel = parsed.get(COOKIE_NAME)
    if morsel is None:
        return False
    token = morsel.value
    now = time.time() if now is None else float(now)
    with _LOCK:
        expiry = _SESSIONS.get(token)
        if expiry is None:
            return False
        if expiry <= now:
            _SESSIONS.pop(token, None)
            return False
    return True
