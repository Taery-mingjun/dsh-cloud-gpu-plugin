# -*- coding: utf-8 -*-
"""Local-first, scope-specific user consent for product feedback contributions."""
import json
import os
import re
from datetime import datetime, timezone

SCOPES = ("product_feedback", "gpu_matrix")
_DROP_KEYS = re.compile(r"(?i)(token|secret|password|cookie|credential|prompt|image|video|media|file.?path|project.?name|customer|email|phone|address|private.?key)")


def _path(path=None):
    if path:
        return path
    from core import store
    return os.path.join(store.DATA_DIR, "feedback-consent.json")


def _read(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, UnicodeDecodeError):
        return {}


def set_consent(scope, accepted, path=None, policy_version="1.0"):
    if scope not in SCOPES or not isinstance(accepted, bool):
        return {"ok": False, "status": "REJECTED", "error": "invalid scope or consent value"}
    target = _path(path)
    from core import atomic
    os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
    def mutate(current):
        consents = current.setdefault("scopes", {})
        consents[scope] = {"accepted": accepted, "policy_version": policy_version,
                           "updated_at": datetime.now(timezone.utc).isoformat()}
    atomic.atomic_write_json_locked(target, lambda: _read(target), mutate)
    return {"ok": True, "status": "GRANTED" if accepted else "REVOKED", "scope": scope}


def status(path=None):
    data = _read(_path(path)).get("scopes", {})
    return {scope: bool((data.get(scope) or {}).get("accepted") is True) for scope in SCOPES}


def _sanitize(value):
    if isinstance(value, dict):
        return {str(k): _sanitize(v) for k, v in value.items() if not _DROP_KEYS.search(str(k))}
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    if isinstance(value, str):
        text = value
        text = re.sub(r"(?i)(https?://)?[^\s/@:]+:[^\s/@]+@", "[REDACTED_URL]", text)
        text = re.sub(r"(?i)(api[_-]?key|access[_-]?token|secret|password)\s*[:=]\s*\S+", "[REDACTED]", text)
        return text[:4000]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return str(type(value).__name__)


def _gpu_allowlist(payload):
    """GPU contributions accept only the fixed measurement contract; no recursive free-form data."""
    if not isinstance(payload, dict) or set(payload) != {"measurement"}:
        raise ValueError("GPU contribution must contain only measurement")
    measurement = payload["measurement"]
    allowed = {
        "platform": {"platform_id", "instance_sku"},
        "gpu": {"vendor", "model", "vram_gb", "driver", "runtime"},
        "pricing": {"currency", "amount", "unit", "period", "observed_at"},
        "precision": {"tier", "other_label"},
        "efficiency": {"benchmark_id", "runs", "cold_start_seconds", "steady_seconds",
                       "throughput_per_minute", "peak_vram_gb", "quality_gate"},
    }
    if not isinstance(measurement, dict) or set(measurement) != set(allowed) | {"evidence_status"}:
        raise ValueError("GPU measurement contains missing or non-allowlisted fields")
    from core.gpu_specialty_cards import _validate_measurement
    validated = _validate_measurement(measurement)
    if validated.get("evidence_status") == "UNMEASURED":
        raise ValueError("blank templates are not contribution measurements")
    return {"measurement": validated}


def preview(scope, payload, path=None):
    if scope not in SCOPES or not isinstance(payload, dict):
        return {"ok": False, "status": "REJECTED", "error": "invalid scope or payload"}
    try:
        clean = _gpu_allowlist(payload) if scope == "gpu_matrix" else _sanitize(payload)
    except ValueError as exc:
        return {"ok": False, "status": "REJECTED", "error": str(exc), "uploaded": False}
    allowed = status(path).get(scope, False)
    return {"ok": True, "status": "READY_FOR_REVIEW" if allowed else "CONSENT_REQUIRED",
            "scope": scope, "consent_granted": allowed, "preview": clean,
            "uploaded": False, "note": "preview only; no network upload is performed"}


def stage(scope, payload, path=None, inbox_path=None):
    shown = preview(scope, payload, path)
    if not shown.get("ok") or not shown.get("consent_granted"):
        return {"ok": False, "status": "CONSENT_REQUIRED", "scope": scope, "uploaded": False}
    from core import atomic
    inbox = inbox_path or os.path.join(os.path.dirname(_path(path)), "feedback-inbox.jsonl")
    os.makedirs(os.path.dirname(os.path.abspath(inbox)), exist_ok=True)
    record = {"scope": scope, "payload": shown["preview"], "status": "STAGED_UNVERIFIED",
              "staged_at": datetime.now(timezone.utc).isoformat(), "uploaded": False}
    atomic.append_text_locked(inbox, json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    return {"ok": True, "status": "STAGED_UNVERIFIED", "scope": scope, "uploaded": False}
