# -*- coding: utf-8 -*-
"""Versioned JSON response contract shared by every HTTP API route.

The envelope is additive: legacy business fields remain at the top level while
new clients can rely on data/error/code/request_id/protocol_version.
"""
import re
import uuid

PROTOCOL_VERSION = 1

_STATUS_CODES = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    413: "PAYLOAD_TOO_LARGE",
    415: "UNSUPPORTED_MEDIA_TYPE",
    422: "UNPROCESSABLE_ENTITY",
    429: "RATE_LIMITED",
    500: "INTERNAL_ERROR",
    502: "UPSTREAM_ERROR",
    503: "SERVICE_UNAVAILABLE",
    504: "UPSTREAM_TIMEOUT",
}
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_RESERVED = {"ok", "data", "error", "code", "request_id", "protocol_version"}


def request_id_from_headers(headers):
    """Reuse a valid caller request ID, otherwise generate a server-side ID."""
    if hasattr(headers, "items"):
        for key, value in headers.items():
            if str(key).lower() == "x-request-id":
                candidate = str(value).strip()
                if _REQUEST_ID_RE.fullmatch(candidate):
                    return candidate
                break
    return uuid.uuid4().hex


def normalize_response(status, payload, request_id=None):
    """Return a stable JSON envelope while retaining legacy top-level fields."""
    if not isinstance(status, int):
        status = 500
    if isinstance(payload, dict):
        source = dict(payload)
        raw_error = source.get("error")
        if isinstance(raw_error, dict):
            error_message = raw_error.get("message") or raw_error.get("detail") or "request failed"
            error_code = raw_error.get("code")
            error_details = raw_error.get("details")
        elif raw_error not in (None, ""):
            error_message = str(raw_error)
            error_code = None
            error_details = None
        else:
            error_message = ""
            error_code = None
            error_details = None
        extras = {k: v for k, v in source.items() if k not in _RESERVED}
        if "data" in source:
            data = source.get("data")
            if isinstance(data, dict):
                merged = dict(extras)
                merged.update(data)
                data = merged
            elif extras:
                data = {"value": data, **extras}
        else:
            data = extras
    else:
        source = {}
        error_message = ""
        error_code = None
        error_details = None
        extras = {}
        data = payload

    failed = status >= 400 or source.get("ok") is False or bool(error_message)
    if failed:
        if not error_message:
            error_message = "operation failed" if status < 400 else "request failed"
        code = error_code or source.get("code") or _STATUS_CODES.get(status, "REQUEST_FAILED")
        if error_details is not None and isinstance(data, dict):
            data.setdefault("details", error_details)
    else:
        error_message = ""
        code = source.get("code") or ("CREATED" if status == 201 else "OK")

    if data is None:
        data = {} if failed else None
    if request_id is None or not _REQUEST_ID_RE.fullmatch(str(request_id)):
        request_id = uuid.uuid4().hex
    else:
        request_id = str(request_id)

    result = {
        "ok": not failed,
        "data": data,
        "error": error_message,
        "code": str(code),
        "request_id": request_id,
        "protocol_version": PROTOCOL_VERSION,
    }
    # Compatibility bridge: existing WebUI consumers still read top-level fields.
    if isinstance(data, dict):
        for key, value in data.items():
            if key not in _RESERVED:
                result.setdefault(key, value)
    for key, value in extras.items():
        if key not in _RESERVED:
            result.setdefault(key, value)
    return result
