# -*- coding: utf-8 -*-
"""Leaderboard submission contract only; public ranking remains a server-side future service."""
import json
import threading
import uuid
from pathlib import Path

from core import paths

_LOCK = threading.RLock()
TASK_TYPES = ("image", "video", "audio", "3d", "other")


def validate_submission(payload):
    if not isinstance(payload, dict):
        return {"ok": False, "error": "submission must be an object"}
    task_type = payload.get("task_type")
    if not isinstance(task_type, str) or not task_type.strip() or len(task_type) > 40:
        return {"ok": False, "error": "task_type is required"}
    quality = payload.get("quality_gate")
    if not isinstance(quality, dict) or not isinstance(quality.get("passed"), bool):
        return {"ok": False, "error": "quality_gate.passed is required"}
    outputs = payload.get("usable_outputs")
    cost = payload.get("total_cost")
    currency = payload.get("currency")
    if isinstance(outputs, bool) or not isinstance(outputs, int) or outputs < 0:
        return {"ok": False, "error": "usable_outputs must be a non-negative integer"}
    if isinstance(cost, bool) or not isinstance(cost, (int, float)) or cost < 0:
        return {"ok": False, "error": "total_cost must be a non-negative number"}
    if not isinstance(currency, str) or len(currency) != 3 or not currency.isalpha():
        return {"ok": False, "error": "currency must be a three-letter code"}
    # Quality is the first gate. Failed quality or zero usable outputs can never rank.
    eligible = quality["passed"] and outputs > 0
    per_output = round(float(cost) / outputs, 8) if eligible else None
    record = {
        "submission_id": "lbs-" + uuid.uuid4().hex,
        "task_type": task_type.strip().lower(),
        "quality_gate": {"passed": quality["passed"], "profile": str(quality.get("profile", ""))[:80]},
        "usable_outputs": outputs,
        "total_cost": round(float(cost), 8),
        "currency": currency.upper(),
        "cost_per_usable_output": per_output,
        "moderation_status": "PENDING_REVIEW",
        "ranking_eligible": False,
        "ranking_rule": "quality_gate_then_cost_per_usable_output",
        "submitted_by": "local-user",
    }
    return {"ok": True, "record": record}


def submit(payload, queue_path=None):
    """Stage a user-submitted candidate locally; never publishes or ranks it automatically."""
    result = validate_submission(payload)
    if not result["ok"]:
        return result
    path = Path(queue_path) if queue_path else paths.resolve_user_root() / "leaderboard" / "submissions.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(result["record"], ensure_ascii=False, sort_keys=True) + "\n"
    with _LOCK:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(line)
            handle.flush()
    return {"ok": True, "status": "PENDING_REVIEW", "record": result["record"]}


def list_rankings(task_type=None):
    """Read-only contract for a future authenticated server endpoint; no local ranking fallback."""
    return {
        "ok": False,
        "status": "SERVER_NOT_CONFIGURED",
        "task_type": task_type,
        "groups_by": "task_type",
        "quality_gate_first": True,
        "compare_by": "cost_per_usable_output",
        "items": [],
    }
