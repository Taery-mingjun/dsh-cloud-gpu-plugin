# -*- coding: utf-8 -*-
"""Optional external execution provider for legacy engine.* operations.

No private endpoint, token scraping, or upstream service is bundled. An
authorized plugin may register an EngineProvider implementation at runtime.
"""
import copy
import threading

_LOCK = threading.RLock()
_PROVIDER = None
_ALLOWED_OPS = frozenset(("list", "get", "flow", "regen", "variants", "adjust", "submit"))


def register_provider(provider):
    required = ("describe", "call")
    missing = [name for name in required if not callable(getattr(provider, name, None))]
    if missing:
        return {"ok": False, "error": "engine provider missing methods", "missing": missing}
    with _LOCK:
        global _PROVIDER
        _PROVIDER = provider
    return {"ok": True, "provider_id": str(getattr(provider, "provider_id", provider.__class__.__name__))}


def clear_provider():
    with _LOCK:
        global _PROVIDER
        _PROVIDER = None


def _provider():
    with _LOCK:
        return _PROVIDER


def snapshot():
    provider = _provider()
    if provider is None:
        return {"provider_id": "unconfigured", "status": "UNKNOWN", "ops": [], "error": "Engine Provider not configured"}
    try:
        result = provider.describe()
    except Exception as exc:
        return {
            "provider_id": str(getattr(provider, "provider_id", "external")),
            "status": "UNKNOWN",
            "ops": [],
            "error": "Engine Provider describe failed (%s)" % type(exc).__name__,
        }
    if not isinstance(result, dict):
        return {"provider_id": "external", "status": "UNKNOWN", "ops": [], "error": "invalid provider metadata"}
    result = copy.deepcopy(result)
    result.setdefault("provider_id", str(getattr(provider, "provider_id", "external")))
    result.setdefault("status", "READY")
    result.setdefault("ops", sorted(_ALLOWED_OPS))
    return result


def call(op, args=None, timeout=None):
    if op not in _ALLOWED_OPS:
        return {"ok": False, "status": "UNKNOWN", "data": {}, "error": "unsupported engine op: %s" % op}
    provider = _provider()
    if provider is None:
        return {
            "ok": False,
            "status": "UNKNOWN",
            "provider_id": "unconfigured",
            "data": {"implemented": False, "status": "declared"},
            "error": "Engine Provider not configured",
        }
    try:
        result = provider.call(op, args if isinstance(args, dict) else {}, timeout=timeout)
    except Exception as exc:
        return {
            "ok": False,
            "status": "UNKNOWN",
            "provider_id": str(getattr(provider, "provider_id", "external")),
            "data": {},
            "error": "Engine Provider call failed (%s)" % type(exc).__name__,
        }
    if not isinstance(result, dict) or not isinstance(result.get("ok"), bool):
        return {
            "ok": False,
            "status": "UNKNOWN",
            "provider_id": str(getattr(provider, "provider_id", "external")),
            "data": {},
            "error": "Engine Provider returned an invalid response",
        }
    normalized = copy.deepcopy(result)
    normalized.setdefault("data", {})
    normalized.setdefault("error", "")
    normalized.setdefault("provider_id", str(getattr(provider, "provider_id", "external")))
    normalized.setdefault("status", "READY" if normalized["ok"] else "UNKNOWN")
    if not normalized["ok"] and not normalized["error"]:
        normalized["error"] = "Engine Provider operation failed"
    return normalized
