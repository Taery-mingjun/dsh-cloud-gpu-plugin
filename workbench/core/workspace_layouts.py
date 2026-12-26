# -*- coding: utf-8 -*-
"""DIY 工作区布局：单一服务端真相源 + layout_version 乐观锁（ADR-004）。

只允许显隐、排序、尺寸/密度；审核状态与状态机字段一律忽略并 append-only
记入 data/workspace_layout_audit.jsonl（只记 at 与 ignored_fields，不记 token）。
"""
import json
import os
from datetime import datetime, timezone

from core import store

SCHEMA_VERSION = "1.0"
COMPONENT_IDS = (
    "gallery", "projects", "batches", "portfolio_tree",
    "backup", "settings", "search", "toolbar", "watermark",
)
DESKTOP_SLOTS = (6, 9, 12, 16, 24)
MOBILE_SLOTS = (4, 6, 9, 12)
PAGE_SIZES = (6, 9, 12, 16, 24)
DENSITIES = ("comfortable", "compact")

DEFAULT_LAYOUT = {
    "schema_version": SCHEMA_VERSION,
    "layout_version": 1,
    "components": [
        {"id": name, "visible": True, "order": index}
        for index, name in enumerate(COMPONENT_IDS)
    ],
    "grid": {
        "desktop_slots": 12,
        "mobile_slots": 9,
        "page_size": 12,
        "density": "comfortable",
    },
    "updated_at": "",
}
LAYOUT_FILE = "workspace_layout.json"
AUDIT_FILE = "workspace_layout_audit.jsonl"
_ALLOWED_TOP = {"layout_version", "components", "grid"}
_ALLOWED_COMPONENT = {"id", "visible", "order"}
_ALLOWED_GRID = {"desktop_slots", "mobile_slots", "page_size", "density"}


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ok(data):
    return {"ok": True, "data": data, "error": ""}


def _err(message, code, data=None):
    payload = {"code": code}
    if isinstance(data, dict):
        payload.update(data)
    return {"ok": False, "data": payload, "error": str(message)}


def _clone(value):
    return json.loads(json.dumps(value, ensure_ascii=False))


def default_layout():
    """返回带当前时间戳的默认布局副本（不修改 DEFAULT_LAYOUT）。"""
    layout = _clone(DEFAULT_LAYOUT)
    layout["updated_at"] = _now_iso()
    return layout


def _require_int(value, field, allowed=None):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("field=%s expected=int actual=%r" % (field, value))
    if allowed is not None and value not in allowed:
        raise ValueError("field=%s expected=%r actual=%r" % (field, list(allowed), value))
    return value


def resolve_grid(grid):
    """加载期校验 grid；越界配置大声失败并指名字段/期望/实际。"""
    if not isinstance(grid, dict):
        raise ValueError("field=grid expected=dict actual=%r" % (type(grid).__name__,))
    for key in _ALLOWED_GRID:
        if key not in grid:
            raise ValueError("field=grid.%s expected=present actual=missing" % key)
    _require_int(grid["desktop_slots"], "grid.desktop_slots", DESKTOP_SLOTS)
    _require_int(grid["mobile_slots"], "grid.mobile_slots", MOBILE_SLOTS)
    _require_int(grid["page_size"], "grid.page_size", PAGE_SIZES)
    if grid["density"] not in DENSITIES:
        raise ValueError("field=grid.density expected=%r actual=%r"
                         % (list(DENSITIES), grid["density"]))
    return grid


def resolve_components(components):
    """加载期校验组件列表；仅允许 COMPONENT_IDS，且 id 唯一。"""
    if not isinstance(components, list):
        raise ValueError("field=components expected=list actual=%r"
                         % (type(components).__name__,))
    seen = set()
    for index, component in enumerate(components):
        if not isinstance(component, dict):
            raise ValueError("field=components[%d] expected=dict actual=%r"
                             % (index, type(component).__name__,))
        cid = component.get("id")
        if cid not in COMPONENT_IDS:
            raise ValueError("field=components[%d].id expected=%r actual=%r"
                             % (index, list(COMPONENT_IDS), cid))
        if cid in seen:
            raise ValueError("field=components[%d].id expected=unique actual=%r" % (index, cid))
        seen.add(cid)
        if not isinstance(component.get("visible"), bool):
            raise ValueError("field=components[%d].visible expected=bool actual=%r"
                             % (index, component.get("visible")))
        _require_int(component.get("order"), "components[%d].order" % index)
    return components


def resolve_layout():
    """加载并校验 data/workspace_layout.json。"""
    layout = store._read_json(LAYOUT_FILE, DEFAULT_LAYOUT)
    if not isinstance(layout, dict):
        raise ValueError("field=layout expected=dict actual=%r" % (type(layout).__name__,))
    if layout.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("field=schema_version expected=%r actual=%r"
                         % (SCHEMA_VERSION, layout.get("schema_version")))
    _require_int(layout.get("layout_version"), "layout_version")
    resolve_components(layout.get("components"))
    resolve_grid(layout.get("grid"))
    if not isinstance(layout.get("updated_at"), str):
        raise ValueError("field=updated_at expected=str actual=%r"
                         % (layout.get("updated_at"),))
    return layout


def _collect_ignored_fields(args):
    """收集所有审核/状态机/未知字段路径（只收集字段名，不收集值）。"""
    ignored = []
    for key, value in args.items():
        if key not in _ALLOWED_TOP:
            ignored.append(key)
            continue
        if key == "components" and isinstance(value, list):
            for index, item in enumerate(value):
                if isinstance(item, dict):
                    for sub in item:
                        if sub not in _ALLOWED_COMPONENT:
                            ignored.append("components[%d].%s" % (index, sub))
        elif key == "grid" and isinstance(value, dict):
            for sub in value:
                if sub not in _ALLOWED_GRID:
                    ignored.append("grid.%s" % sub)
    return sorted(ignored)


def _append_audit(ignored_fields):
    """追加审计账；只记 at 与 ignored_fields，绝不记 token 或字段值。"""
    if not ignored_fields:
        return
    from core import atomic
    path = os.path.join(store.DATA_DIR, AUDIT_FILE)
    event = {"at": _now_iso(), "ignored_fields": list(ignored_fields)}
    atomic.append_text_locked(path, json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")


def _version_error(current, version):
    if isinstance(version, bool) or not isinstance(version, int):
        return _err("layout_version must be an integer", "E_INVALID_VERSION")
    if version != current["layout_version"]:
        return _err("layout version conflict", "E_CONFLICT_VERSION",
                    {"current_version": current["layout_version"],
                     "current": _clone(current)})
    return None


def _merge_components(current_components, requested):
    merged = {item["id"]: dict(item) for item in current_components}
    ordered_ids = []
    for item in requested:
        cid = item["id"]
        merged[cid] = {
            "id": cid,
            "visible": item["visible"],
            "order": item["order"],
        }
        ordered_ids.append(cid)
    for cid in COMPONENT_IDS:
        if cid in merged and cid not in ordered_ids:
            ordered_ids.append(cid)
    return [merged[cid] for cid in ordered_ids]


def _layout_get(_args):
    layout = resolve_layout()
    return _ok({
        "layout_version": layout["layout_version"],
        "components": _clone(layout["components"]),
        "grid": _clone(layout["grid"]),
        "defaults": default_layout(),
    })


def _layout_set(args):
    version = args.get("layout_version")
    ignored = _collect_ignored_fields(args)
    components_arg = args.get("components")
    grid_arg = args.get("grid")
    if components_arg is not None:
        try:
            resolve_components(components_arg)
        except ValueError as exc:
            return _err(str(exc), "E_INVALID_COMPONENT")
    if grid_arg is not None and not isinstance(grid_arg, dict):
        return _err("field=grid expected=dict actual=%r" % (type(grid_arg).__name__,),
                    "E_INVALID_GRID")

    def mutate(layout):
        if not isinstance(layout, dict) or layout.get("schema_version") != SCHEMA_VERSION:
            layout.clear()
            layout.update(default_layout())
        conflict = _version_error(layout, version)
        if conflict:
            return conflict
        components = (_merge_components(layout["components"], components_arg)
                      if components_arg is not None else _clone(layout["components"]))
        grid = _clone(layout["grid"])
        if grid_arg is not None:
            grid.update({k: grid_arg[k] for k in _ALLOWED_GRID if k in grid_arg})
            try:
                resolve_grid(grid)
            except ValueError as exc:
                return _err(str(exc), "E_INVALID_GRID")
        updated = {
            "schema_version": SCHEMA_VERSION,
            "layout_version": layout["layout_version"] + 1,
            "components": components,
            "grid": grid,
            "updated_at": _now_iso(),
        }
        layout.clear()
        layout.update(updated)
        return _ok({"layout": _clone(updated), "layout_version": updated["layout_version"],
                    "components": _clone(components), "grid": _clone(grid)})

    result = store.mutate_json(LAYOUT_FILE, DEFAULT_LAYOUT, mutate)
    _append_audit(ignored)
    return result


def _layout_reset(args):
    version = args.get("layout_version")
    ignored = _collect_ignored_fields(args)

    def mutate(layout):
        if not isinstance(layout, dict) or layout.get("schema_version") != SCHEMA_VERSION:
            layout.clear()
            layout.update(default_layout())
        conflict = _version_error(layout, version)
        if conflict:
            return conflict
        updated = default_layout()
        updated["layout_version"] = layout["layout_version"] + 1
        layout.clear()
        layout.update(updated)
        return _ok({"layout": _clone(updated), "layout_version": updated["layout_version"],
                    "components": _clone(updated["components"]), "grid": _clone(updated["grid"])})

    result = store.mutate_json(LAYOUT_FILE, DEFAULT_LAYOUT, mutate)
    _append_audit(ignored)
    return result


_OPS = {
    "settings.layout.get": _layout_get,
    "settings.layout.set": _layout_set,
    "settings.layout.reset": _layout_reset,
}


def dispatch(cmd, args=None):
    """统一业务入口，返回 {ok, data, error}；与 handlers.CMDS 一一对应。"""
    args = args if isinstance(args, dict) else {}
    handler = _OPS.get(cmd)
    if handler is None:
        return _err("unknown layout command: %s" % cmd, "E_INVALID_INPUT")
    try:
        return handler(args)
    except ValueError as exc:
        return _err(str(exc), "E_INVALID_INPUT")
