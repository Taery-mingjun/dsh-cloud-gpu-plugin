# -*- coding: utf-8 -*-
"""Read-only catalogue of product-owned reusable methods and project practices."""
import json
import os

from core import paths


def _path():
    return os.path.join(str(paths.resolve_data_dir()), "methodology.json")


def list_methods(category=None):
    path = _path()
    if not os.path.isfile(path):
        return {
            "ok": False,
            "status": "NOT_CONFIGURED",
            "error": "private methodology data is not configured on this device",
            "count": 0,
            "items": [],
        }
    try:
        with open(path, "r", encoding="utf-8") as handle:
            rows = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError):
        return {
            "ok": False,
            "status": "UNAVAILABLE",
            "error": "private methodology data is unreadable",
            "count": 0,
            "items": [],
        }
    if not isinstance(rows, list):
        return {
            "ok": False,
            "status": "INVALID_DATA",
            "error": "private methodology data has an invalid format",
            "count": 0,
            "items": [],
        }
    items = [row for row in rows if isinstance(row, dict) and row.get("source") == "PRODUCT_DEFAULT"]
    if category:
        items = [row for row in items if category in row.get("tags", [])]
    return {"ok": True, "status": "READY" if items else "EMPTY", "count": len(items), "items": items}


def get_method(method_id):
    if not isinstance(method_id, str) or not method_id.strip():
        return {"ok": False, "status": "REJECTED", "error": "method_id required"}
    listed = list_methods()
    if not listed.get("ok"):
        return listed
    for item in listed["items"]:
        if item.get("id") == method_id:
            return {"ok": True, "status": "READY", "item": item}
    return {"ok": False, "status": "NOT_FOUND", "error": "method not found"}
