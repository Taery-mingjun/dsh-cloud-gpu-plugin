# -*- coding: utf-8 -*-
"""Extensible GPU vendor catalogue; unregistered vendors remain UNKNOWN."""
import threading

_LOCK = threading.RLock()
_PROVIDERS = {}


def register(provider):
    required = ("describe", "list_devices", "precision_tiers", "validate_measurement")
    missing = [name for name in required if not callable(getattr(provider, name, None))]
    vendor_id = str(getattr(provider, "vendor_id", "")).strip().lower()
    if not vendor_id or missing:
        return {"ok": False, "status": "REJECTED", "missing": missing, "error": "invalid GPU provider"}
    with _LOCK:
        _PROVIDERS[vendor_id] = provider
    return {"ok": True, "status": "REGISTERED", "vendor_id": vendor_id}


def unregister(vendor_id):
    with _LOCK:
        return _PROVIDERS.pop(str(vendor_id).lower(), None) is not None


def describe(vendor_id):
    with _LOCK:
        provider = _PROVIDERS.get(str(vendor_id).lower())
    if provider is None:
        return {"ok": False, "status": "UNKNOWN", "vendor_id": str(vendor_id), "error": "GPU provider not registered"}
    try:
        result = provider.describe()
        if not isinstance(result, dict):
            raise TypeError("describe must return an object")
        return {"ok": True, "status": "READY", "vendor_id": str(vendor_id), "data": result}
    except Exception as exc:
        return {"ok": False, "status": "UNKNOWN", "vendor_id": str(vendor_id), "error": type(exc).__name__}


def list_devices(vendor_id):
    with _LOCK:
        provider = _PROVIDERS.get(str(vendor_id).lower())
    if provider is None:
        return {"ok": False, "status": "UNKNOWN", "items": [], "error": "GPU provider not registered"}
    try:
        items = provider.list_devices()
        if not isinstance(items, list):
            raise TypeError("list_devices must return a list")
        return {"ok": True, "status": "READY", "items": items}
    except Exception as exc:
        return {"ok": False, "status": "UNKNOWN", "items": [], "error": type(exc).__name__}


def precision_tiers(vendor_id, gpu_model=None):
    with _LOCK:
        provider = _PROVIDERS.get(str(vendor_id).lower())
    if provider is None:
        return {"ok": False, "status": "UNKNOWN", "items": [], "error": "GPU provider not registered"}
    try:
        tiers = provider.precision_tiers(gpu_model=gpu_model)
        if not isinstance(tiers, list):
            raise TypeError("precision_tiers must return a list")
        return {"ok": True, "status": "READY", "items": tiers}
    except Exception as exc:
        return {"ok": False, "status": "UNKNOWN", "items": [], "error": type(exc).__name__}


def validate_measurement(vendor_id, measurement):
    with _LOCK:
        provider = _PROVIDERS.get(str(vendor_id).lower())
    if provider is None:
        return {"ok": False, "status": "UNKNOWN", "error": "GPU provider not registered"}
    try:
        result = provider.validate_measurement(measurement)
        if not isinstance(result, dict):
            raise TypeError("validate_measurement must return an object")
        return result
    except Exception as exc:
        return {"ok": False, "status": "UNKNOWN", "error": type(exc).__name__}
