# -*- coding: utf-8 -*-
"""Read-only access to bundled, sanitized PRODUCT_DEFAULT recipes and workflow templates."""
import copy
import hashlib
import json
import re
from pathlib import Path

from core import paths, store

_ROOT = (paths.PRODUCT_ROOT / "data" / "public-defaults").resolve()
_RECIPE_FILE = _ROOT / "recipes" / "default.json"
_WORKFLOW_ROOT = (_ROOT / "workflows").resolve()


def _read_default_recipes():
    try:
        document = json.loads(_RECIPE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return []
    if not isinstance(document, dict) or document.get("schema_version") != "1.0":
        return []
    rows = document.get("recipes")
    return [row for row in rows if isinstance(row, dict) and isinstance(row.get("id"), str)] if isinstance(rows, list) else []


def list_recipes():
    """Merge product defaults with user recipes; user entries override matching IDs."""
    merged = {row["id"]: dict(row, source="PRODUCT_DEFAULT") for row in _read_default_recipes()}
    try:
        user_rows = store.load_recipes()
    except Exception:
        user_rows = []
    if isinstance(user_rows, list):
        for row in user_rows:
            if isinstance(row, dict) and isinstance(row.get("id"), str):
                merged[row["id"]] = dict(row, source="USER")
    items = [copy.deepcopy(merged[key]) for key in sorted(merged)]
    return {"ok": True, "status": "READY" if items else "EMPTY", "count": len(items), "items": items}


def _resolve_template(recipe):
    relative = recipe.get("workflow")
    if not isinstance(relative, str) or not relative or "\\" in relative:
        return None
    target = (_ROOT / relative).resolve()
    try:
        target.relative_to(_WORKFLOW_ROOT)
    except ValueError:
        return None
    return target if target.is_file() else None


def list_workflow_templates():
    """List only packaged public templates; user-private workflow files are not enumerated here."""
    items = []
    for recipe in _read_default_recipes():
        path = _resolve_template(recipe)
        if path is None:
            continue
        try:
            payload = path.read_bytes()
            document = json.loads(payload.decode("utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            continue
        items.append({
            "id": recipe["id"],
            "title": recipe.get("title", recipe["id"]),
            "description": recipe.get("description", ""),
            "task_type": recipe.get("task_type", "other"),
            "parameters": copy.deepcopy(recipe.get("parameters", [])),
            "template_sha256": hashlib.sha256(payload).hexdigest(),
            "status": "READY" if isinstance(document, dict) else "INVALID",
        })
    return {"ok": True, "status": "READY" if items else "EMPTY", "count": len(items), "items": items}


def get_workflow_template(recipe_id):
    """Read a single PRODUCT_DEFAULT workflow template by its recipe ID."""
    if not isinstance(recipe_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,127}", recipe_id):
        return {"ok": False, "status": "REJECTED", "error": "invalid recipe_id"}
    recipe = next((row for row in _read_default_recipes() if row.get("id") == recipe_id), None)
    if recipe is None:
        return {"ok": False, "status": "NOT_FOUND", "error": "public workflow template not found"}
    path = _resolve_template(recipe)
    if path is None:
        return {"ok": False, "status": "UNAVAILABLE", "error": "public workflow template file unavailable"}
    try:
        payload = path.read_bytes()
        document = json.loads(payload.decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return {"ok": False, "status": "INVALID_DATA", "error": "public workflow template is unreadable"}
    return {
        "ok": True, "status": "READY", "id": recipe_id,
        "task_type": recipe.get("task_type", "other"),
        "parameters": copy.deepcopy(recipe.get("parameters", [])),
        "template_sha256": hashlib.sha256(payload).hexdigest(),
        "template": document,
        "source": "PRODUCT_DEFAULT",
    }
