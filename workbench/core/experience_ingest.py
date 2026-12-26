# -*- coding: utf-8 -*-
"""Validated, local-first intake for user-contributed experience cards.

Submissions are staged separately from data/experience.json. Nothing becomes
runtime knowledge until a maintainer explicitly approves it.
"""
import hashlib
import json
import os
import re
import threading
from contextlib import ExitStack
from datetime import datetime, timezone

def _data_dir():
    from core import store
    return store.DATA_DIR


def _default_inbox():
    return os.path.join(_data_dir(), "experience-inbox.jsonl")
_REQUIRED = ("title", "symptom", "root_cause", "probe", "fix")
_LOCK = threading.RLock()
_SECRET_PATTERNS = (
    re.compile(r"(?i)(api[_-]?key|access[_-]?token|secret|password|cookie)\s*[:=]\s*\S+"),
    re.compile(r"(?i)gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"(?i)sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"(?i)-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
)


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _fingerprint(card):
    basis = "\n".join(str(card.get(k, "")).strip().lower() for k in ("title", "symptom", "root_cause", "fix"))
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()


def _scan_private(value):
    text = _canonical(value)
    return [p.pattern for p in _SECRET_PATTERNS if p.search(text)]


def validate_candidate(candidate):
    """Return (normalized, errors); never upgrades evidence based on user claims."""
    errors = []
    if not isinstance(candidate, dict):
        return {}, ["candidate must be a JSON object"]
    normalized = {}
    for key in _REQUIRED:
        value = candidate.get(key)
        if not isinstance(value, str) or not value.strip():
            errors.append("missing_or_invalid:" + key)
        else:
            normalized[key] = value.strip()
    tags = candidate.get("tags", [])
    if not isinstance(tags, list) or any(not isinstance(x, str) or not x.strip() for x in tags):
        errors.append("tags must be an array of non-empty strings")
        tags = []
    normalized["tags"] = list(dict.fromkeys(x.strip() for x in tags))
    normalized["source"] = "USER_SUBMISSION"
    normalized["origin"] = str(candidate.get("origin") or "local-user-submission")[:200]
    normalized["evidence_grade"] = "D"
    normalized["evidence_status"] = "UNVERIFIED"
    normalized["claimed_evidence"] = str(candidate.get("claimed_evidence") or "")[:1000]
    normalized["submitted_at"] = datetime.now(timezone.utc).isoformat()
    normalized["fingerprint"] = _fingerprint(normalized) if not errors else ""
    leaks = _scan_private(normalized)
    if leaks:
        errors.append("possible_secret_or_credential_detected")
    return normalized, errors


def _read_jsonl(path):
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path, "r", encoding="utf-8") as fh:
        for line_no, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError as exc:
                raise ValueError("invalid inbox JSONL line %d: %s" % (line_no, exc))
            if isinstance(row, dict):
                rows.append(row)
    return rows


def submit(candidate, inbox_path=None):
    """Validate and stage a candidate; duplicate checks and append share a process lock."""
    path = inbox_path or _default_inbox()
    normalized, errors = validate_candidate(candidate)
    if errors:
        return {"ok": False, "status": "REJECTED", "errors": errors}
    from core import atomic
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with _LOCK, atomic._process_lock(path):
        rows = _read_jsonl(path)
        for row in rows:
            if row.get("fingerprint") == normalized["fingerprint"]:
                return {"ok": False, "status": "DUPLICATE", "submission_id": row.get("submission_id")}
        normalized["submission_id"] = "EXP-" + normalized["fingerprint"][:16]
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            payload = (_canonical(normalized) + "\n").encode("utf-8")
            offset = 0
            while offset < len(payload):
                offset += os.write(fd, payload[offset:])
            os.fsync(fd)
        finally:
            os.close(fd)
    return {"ok": True, "status": "STAGED", "submission_id": normalized["submission_id"],
            "evidence_grade": "D", "runtime_visible": False}


def list_submissions(inbox_path=None):
    path = inbox_path or _default_inbox()
    from core import atomic
    with _LOCK, atomic._process_lock(path):
        rows = _read_jsonl(path)
    return {"count": len(rows), "submissions": rows}


def approve(submission_id, experience_path=None, inbox_path=None):
    """Explicit maintainer action; cross-process serialized across inbox and runtime store."""
    inbox = inbox_path or _default_inbox()
    target = experience_path or os.path.join(_data_dir(), "experience.json")
    from core import atomic
    paths = sorted({os.path.abspath(inbox), os.path.abspath(target)})
    with _LOCK, ExitStack() as stack:
        for path in paths:
            stack.enter_context(atomic._process_lock(path))
        rows = _read_jsonl(inbox)
        selected_index = next((i for i, row in enumerate(rows)
                               if row.get("submission_id") == submission_id), None)
        if selected_index is None:
            return {"ok": False, "status": "NOT_FOUND"}
        selected = rows[selected_index]
        if selected.get("status") == "APPROVED":
            return {"ok": False, "status": "DUPLICATE_RUNTIME_CARD"}
        try:
            with open(target, "r", encoding="utf-8") as fh:
                cards = json.load(fh)
        except FileNotFoundError:
            cards = []
        if not isinstance(cards, list):
            return {"ok": False, "status": "INVALID_RUNTIME_STORE"}
        fp = selected.get("fingerprint")
        existing = next((card for card in cards
                         if isinstance(card, dict) and _fingerprint(card) == fp), None)
        if existing:
            rows[selected_index]["status"] = "APPROVED"
            rows[selected_index]["approved_card_id"] = existing.get("id", "")
            atomic.atomic_write_text(inbox, "".join(_canonical(row) + "\n" for row in rows))
            return {"ok": True, "status": "APPROVED_UNVERIFIED",
                    "card_id": existing.get("id", ""), "reused": True,
                    "evidence_grade": "D", "requires_retrieval_regression": True}
        next_num = 1
        for card in cards:
            match = re.match(r"^EB-(\d+)$", str(card.get("id", ""))) if isinstance(card, dict) else None
            if match:
                next_num = max(next_num, int(match.group(1)) + 1)
        approved = {k: selected[k] for k in ("title", "symptom", "root_cause", "probe", "fix", "tags", "source", "origin", "evidence_grade")}
        approved["id"] = "EB-%03d" % next_num
        approved["evidence_status"] = "UNVERIFIED"
        cards.append(approved)
        rows[selected_index]["status"] = "APPROVED"
        rows[selected_index]["approved_card_id"] = approved["id"]
        os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
        atomic.atomic_write_text(target, json.dumps(cards, ensure_ascii=False, indent=2) + "\n")
        atomic.atomic_write_text(inbox, "".join(_canonical(row) + "\n" for row in rows))
    return {"ok": True, "status": "APPROVED_UNVERIFIED", "card_id": approved["id"],
            "evidence_grade": "D", "requires_retrieval_regression": True}
