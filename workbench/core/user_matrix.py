# -*- coding: utf-8 -*-
"""Local-first GPU measurement contribution inbox with a strict allowlist."""
import hashlib
import json
import os
import threading
from datetime import datetime, timezone

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_DEFAULT_INBOX = os.path.join(_ROOT, "userdata", "matrix-inbox.jsonl")
_LOCK = threading.RLock()


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def validate(candidate):
    if not isinstance(candidate, dict) or set(candidate) != {"measurement"}:
        return None, ["candidate must contain only measurement"]
    from core.gpu_specialty_cards import _validate_measurement
    try:
        measurement = _validate_measurement(candidate["measurement"])
    except (TypeError, ValueError) as exc:
        return None, [str(exc)]
    if measurement.get("evidence_status") == "UNMEASURED":
        return None, ["blank templates cannot be submitted as measurements"]
    normalized = {"measurement": measurement, "visibility": "user_private",
                  "status": "UNVERIFIED", "submitted_at": datetime.now(timezone.utc).isoformat()}
    normalized["fingerprint"] = hashlib.sha256(_canonical(candidate).encode("utf-8")).hexdigest()
    normalized["submission_id"] = "GPU-" + normalized["fingerprint"][:16]
    return normalized, []


def submit(candidate, inbox_path=None, consent_path=None):
    normalized, errors = validate(candidate)
    if errors:
        return {"ok": False, "status": "REJECTED", "errors": errors}
    from core import feedback_consent
    if not feedback_consent.status(consent_path).get("gpu_matrix", False):
        return {"ok": False, "status": "CONSENT_REQUIRED", "uploaded": False}
    path = inbox_path or _DEFAULT_INBOX
    from core import atomic
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with _LOCK, atomic._process_lock(path):
        existing = set()
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as handle:
                for line in handle:
                    try:
                        existing.add(json.loads(line).get("fingerprint"))
                    except ValueError:
                        return {"ok": False, "status": "INBOX_CORRUPT"}
        if normalized["fingerprint"] in existing:
            return {"ok": False, "status": "DUPLICATE", "submission_id": normalized["submission_id"]}
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            payload = (_canonical(normalized) + "\n").encode("utf-8")
            offset = 0
            while offset < len(payload):
                offset += os.write(fd, payload[offset:])
            os.fsync(fd)
        finally:
            os.close(fd)
    return {"ok": True, "status": "STAGED_PRIVATE", "submission_id": normalized["submission_id"],
            "visibility": "user_private", "status_after_review": "UNVERIFIED",
            "ranking_eligible": False, "uploaded": False}


def list_submissions(inbox_path=None):
    path = inbox_path or _DEFAULT_INBOX
    from core import atomic
    rows = []
    with _LOCK, atomic._process_lock(path):
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as handle:
                for line in handle:
                    if line.strip():
                        rows.append(json.loads(line))
    return {"count": len(rows), "submissions": rows}
