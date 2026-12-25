# -*- coding: utf-8 -*-
"""用户态热插拔扩展宿主。扩展位于用户目录，不进入主程序发行包。"""
import hashlib
import importlib.util
import json
import os
import re
import threading
from pathlib import Path

from core import paths

_LOCK = threading.RLock()
_CACHE = {}
_API_VERSION = 1


def addon_root():
    return paths.resolve_addons_dir()


def _read_manifest(folder):
    path = folder / "addon.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    addon_id = data.get("id")
    entry = data.get("entry", "addon.py")
    if not isinstance(entry, str) or not entry or not isinstance(data.get("ops"), list):
        return None
    if not isinstance(addon_id, str) or not addon_id or folder.name != addon_id:
        return None
    if data.get("api_version") != _API_VERSION or not isinstance(data.get("ops"), list):
        return None
    entry_path = (folder / entry).resolve()
    try:
        entry_path.relative_to(folder.resolve())
    except ValueError:
        return None
    if not entry_path.is_file() or entry_path.suffix != ".py":
        return None
    return data, entry_path



def _safe_views(manifest):
    """Return declarative plugin views only; never load plugin-provided HTML or JavaScript."""
    raw = manifest.get("views", [])
    if not isinstance(raw, list):
        return []
    views = []
    allowed_types = {"text", "textarea", "number", "boolean"}
    ops = {item for item in manifest.get("ops", []) if isinstance(item, str)}
    for view in raw[:20]:
        if not isinstance(view, dict):
            continue
        view_id = view.get("id")
        op = view.get("op")
        title = view.get("title")
        fields = view.get("fields", [])
        if (not isinstance(view_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{1,63}", view_id)
                or not isinstance(op, str) or op not in ops
                or not isinstance(title, str) or not title.strip()
                or not isinstance(fields, list) or len(fields) > 16):
            continue
        safe_fields = []
        valid = True
        for field in fields:
            if not isinstance(field, dict):
                valid = False
                break
            name, label, kind = field.get("name"), field.get("label"), field.get("type", "text")
            if (not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,47}", name)
                    or not isinstance(label, str) or not label.strip()
                    or not isinstance(kind, str) or kind not in allowed_types):
                valid = False
                break
            safe_fields.append({
                "name": name, "label": label[:80], "type": kind,
                "required": field.get("required") is True,
                "default": field.get("default") if isinstance(field.get("default"), (str, int, float, bool)) else "",
            })
        if valid:
            views.append({
                "id": view_id, "title": title.strip()[:100],
                "description": str(view.get("description", ""))[:240],
                "op": op, "fields": safe_fields,
            })
    return views


def list_addons():
    root = addon_root()
    found = []
    if not root.is_dir():
        return found
    for folder in sorted(root.iterdir()):
        if not folder.is_dir():
            continue
        loaded = _read_manifest(folder)
        if not loaded:
            found.append({"id": folder.name, "status": "invalid"})
            continue
        mf, _ = loaded
        found.append({"id": mf["id"], "name": mf.get("name", mf["id"]),
                      "version": mf.get("version", ""), "status": "available",
                      "ops": list(mf["ops"]), "views": _safe_views(mf)})
    return found


def _load(folder, entry):
    stat = entry.stat()
    key = str(entry)
    signature = (stat.st_mtime_ns, stat.st_size)
    cached = _CACHE.get(key)
    if cached and cached[0] == signature:
        return cached[1]
    digest = hashlib.sha256((key + str(signature)).encode("utf-8")).hexdigest()[:16]
    name = "_forge_addon_" + digest
    spec = importlib.util.spec_from_file_location(name, str(entry))
    if spec is None or spec.loader is None:
        raise ImportError("cannot load addon entry")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not callable(getattr(module, "dispatch", None)):
        raise TypeError("addon must export dispatch(cmd, args, host_dispatch)")
    _CACHE[key] = (signature, module)
    return module


def dispatch(cmd, args, host_dispatch):
    """命中扩展返回 dict；未命中返回 None。每次扫描目录，新增/删除可热插拔。"""
    root = addon_root()
    if not root.is_dir():
        return None
    os.environ.setdefault("FORGE_HOME", str(Path(__file__).resolve().parents[1]))
    with _LOCK:
        for folder in sorted(root.iterdir()):
            if not folder.is_dir():
                continue
            loaded = _read_manifest(folder)
            if not loaded:
                continue
            mf, entry = loaded
            if cmd not in mf["ops"]:
                continue
            try:
                module = _load(folder, entry)
                result = module.dispatch(cmd, args, host_dispatch)
                if not isinstance(result, dict) or not isinstance(result.get("ok"), bool):
                    return {"ok": False, "data": {}, "error": "addon contract violation: " + mf["id"]}
                result.setdefault("data", {})
                result.setdefault("error", "")
                return result
            except Exception as exc:
                return {"ok": False, "data": {}, "error": "addon %s failed: %s" % (mf["id"], exc)}
    return None
