# -*- coding: utf-8 -*-
"""作品集组织层：独立 JSON 树 + 引用既有实体（TECH-SPEC §1 ADR-003）。

数据落 ``data/portfolio_tree.json``，全部读写经 ``core.store.mutate_json``
事务完成；业务审核状态、production.status 与删除状态仍以 batches.json /
library 为真源，本模块只存组织关系与引用。
"""
import uuid
from datetime import datetime, timezone

from core import store

SCHEMA_VERSION = "1.0"
DEFAULT_TREE = {"schema_version": SCHEMA_VERSION, "nodes": []}

NODE_TYPES = ("collection", "project", "batch", "work", "material")
ALLOWED_CHILDREN = {
    "collection": NODE_TYPES,
    "project": ("batch", "work"),
    "batch": ("work", "material"),
    "work": (),
    "material": (),
}
REF_KINDS = ("project", "batch", "media", "asset")
REF_KIND_FOR_TYPE = {
    "collection": None,
    "project": "project",
    "batch": "batch",
    "work": "media",
    "material": "asset",
}
MAX_NAME_LENGTH = 200


def _now_iso():
    """ISO8601 UTC 秒级时间戳（Z 后缀）。"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ok(data):
    return {"ok": True, "data": data, "error": ""}


def _err(message, code, data=None):
    payload = {"code": code}
    if isinstance(data, dict):
        payload.update(data)
    return {"ok": False, "data": payload, "error": str(message)}


def _require_int(value, field, expected="int"):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("field=%s expected=%s actual=%r" % (field, expected, value))
    return value


def resolve_node(node):
    """加载期校验单节点；配置错误大声失败并指名字段/期望/实际。"""
    if not isinstance(node, dict):
        raise ValueError("field=node expected=dict actual=%r" % (type(node).__name__,))
    for key in ("id", "node_type", "name", "sort_order", "version",
                "created_at", "updated_at"):
        if key not in node:
            raise ValueError("field=%s expected=present actual=missing" % key)
    if not isinstance(node["id"], str) or not node["id"]:
        raise ValueError("field=id expected=non-empty str actual=%r" % (node["id"],))
    if node["node_type"] not in NODE_TYPES:
        raise ValueError("field=node_type expected=%r actual=%r" % (NODE_TYPES, node["node_type"]))
    if not isinstance(node["name"], str):
        raise ValueError("field=name expected=str actual=%r" % (node["name"],))
    _require_int(node["sort_order"], "sort_order")
    _require_int(node["version"], "version")
    for key in ("created_at", "updated_at"):
        if not isinstance(node[key], str):
            raise ValueError("field=%s expected=str actual=%r" % (key, node[key]))
    for key in ("parent_id", "deleted_at"):
        if node.get(key) is not None and not isinstance(node[key], str):
            raise ValueError("field=%s expected=null|str actual=%r" % (key, node[key]))
    ref = node.get("ref")
    if ref is not None:
        if not isinstance(ref, dict) or ref.get("kind") not in REF_KINDS:
            raise ValueError("field=ref.kind expected=%r actual=%r" % (REF_KINDS, ref))
        if not isinstance(ref.get("id"), str) or not ref["id"]:
            raise ValueError("field=ref.id expected=non-empty str actual=%r" % (ref.get("id"),))
    return node


def resolve_tree():
    """加载并校验 data/portfolio_tree.json；空态返回 DEFAULT_TREE 副本，不注入假数据。"""
    tree = store._read_json("portfolio_tree.json", DEFAULT_TREE)
    if not isinstance(tree, dict):
        raise ValueError("field=portfolio_tree expected=dict actual=%r" % (type(tree).__name__,))
    if tree.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("field=schema_version expected=%r actual=%r"
                         % (SCHEMA_VERSION, tree.get("schema_version")))
    nodes = tree.get("nodes")
    if not isinstance(nodes, list):
        raise ValueError("field=nodes expected=list actual=%r" % (type(nodes).__name__,))
    for node in nodes:
        resolve_node(node)
    return tree


def _tree_copy(tree):
    return dict(tree, nodes=[dict(node) for node in tree["nodes"]])


def _active_by_id(nodes):
    return {node["id"]: node for node in nodes if node.get("deleted_at") is None}


def _descendants(nodes, root_id):
    """返回 root_id 全部子孙 id（含软删节点），带访问集合防环。"""
    children = {}
    for node in nodes:
        parent = node.get("parent_id")
        if parent is not None:
            children.setdefault(parent, []).append(node["id"])
    result = []
    seen = {root_id}
    stack = list(children.get(root_id, []))
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        result.append(current)
        stack.extend(children.get(current, []))
    return result


def _validate_name(name):
    if not isinstance(name, str) or not name.strip():
        return None, _err("name must be a non-empty string", "E_INVALID_NAME")
    name = name.strip()
    if len(name) > MAX_NAME_LENGTH:
        return None, _err("name exceeds max length %d" % MAX_NAME_LENGTH, "E_INVALID_NAME")
    return name, None


def _validate_ref(node_type, ref):
    expected_kind = REF_KIND_FOR_TYPE[node_type]
    if ref is None:
        return None, None
    if not isinstance(ref, dict) or ref.get("kind") not in REF_KINDS:
        return None, _err("ref.kind must be one of %r" % (REF_KINDS,), "E_INVALID_REF")
    if not isinstance(ref.get("id"), str) or not ref["id"].strip():
        return None, _err("ref.id must be a non-empty string", "E_INVALID_REF")
    if expected_kind is None or ref["kind"] != expected_kind:
        return None, _err("ref.kind=%s does not match node_type=%s" % (ref["kind"], node_type),
                          "E_INVALID_REF")
    return {"kind": ref["kind"], "id": ref["id"].strip()}, None


def _check_version(node, version):
    if isinstance(version, bool) or not isinstance(version, int):
        return _err("version must be an integer", "E_INVALID_VERSION")
    if version != node["version"]:
        return _err("node version conflict", "E_CONFLICT_VERSION",
                    {"current_version": node["version"], "current": dict(node)})
    return None


def _next_sort_order(nodes, parent_id):
    siblings = [n["sort_order"] for n in nodes
                if n.get("deleted_at") is None and n.get("parent_id") == parent_id]
    return (max(siblings) + 1) if siblings else 0


def _tree_get(args):
    include_deleted = args.get("include_deleted", False)
    if not isinstance(include_deleted, bool):
        return _err("include_deleted must be a boolean", "E_INVALID_INPUT")
    parent_id = args.get("parent_id")
    if parent_id is not None and not isinstance(parent_id, str):
        return _err("parent_id must be a string or null", "E_INVALID_INPUT")
    tree = resolve_tree()
    nodes = [dict(node) for node in tree["nodes"]
             if (include_deleted or node.get("deleted_at") is None)
             and (parent_id is None or node.get("parent_id") == parent_id)]
    nodes.sort(key=lambda node: (node.get("parent_id") or "", node["sort_order"], node["id"]))
    return _ok({"schema_version": SCHEMA_VERSION, "nodes": nodes})


def _node_create(args):
    node_type = args.get("node_type")
    if node_type not in NODE_TYPES:
        return _err("unknown node_type", "E_INVALID_TYPE", {"expected": list(NODE_TYPES)})
    name, error = _validate_name(args.get("name"))
    if error:
        return error
    ref, error = _validate_ref(node_type, args.get("ref"))
    if error:
        return error
    parent_id = args.get("parent_id")
    if parent_id is not None and not isinstance(parent_id, str):
        return _err("parent_id must be a string or null", "E_PARENT_MISMATCH")
    sort_order = args.get("sort_order")
    if sort_order is not None and (isinstance(sort_order, bool) or not isinstance(sort_order, int)):
        return _err("sort_order must be an integer", "E_INVALID_INPUT")
    idem_key = args.get("idempotency_key")
    if idem_key is not None and (not isinstance(idem_key, str) or not 1 <= len(idem_key) <= 128):
        return _err("idempotency_key must be a string of 1..128 chars", "E_INVALID_INPUT")

    def mutate(tree):
        if not isinstance(tree, dict) or tree.get("schema_version") != SCHEMA_VERSION:
            tree.clear()
            tree.update(_tree_copy(DEFAULT_TREE))
        nodes = tree.setdefault("nodes", [])
        active = _active_by_id(nodes)
        parent = None
        if parent_id is not None:
            parent = active.get(parent_id)
            if parent is None or node_type not in ALLOWED_CHILDREN[parent["node_type"]]:
                return _err("parent_id incompatible with node_type", "E_PARENT_MISMATCH")
        if idem_key is not None:
            idem = tree.setdefault("idempotency", {})
            existing_id = idem.get(idem_key)
            if existing_id is not None:
                for node in nodes:
                    if node["id"] == existing_id:
                        return _ok({"node": dict(node), "reused": True})
        existing_ids = {node["id"] for node in nodes}
        node_id = "pt_" + uuid.uuid4().hex[:8]
        while node_id in existing_ids:
            node_id = "pt_" + uuid.uuid4().hex[:8]
        now = _now_iso()
        node = {
            "id": node_id,
            "node_type": node_type,
            "parent_id": parent_id,
            "name": name,
            "ref": ref,
            "sort_order": sort_order if sort_order is not None else _next_sort_order(nodes, parent_id),
            "version": 1,
            "deleted_at": None,
            "created_at": now,
            "updated_at": now,
        }
        nodes.append(node)
        if idem_key is not None:
            tree.setdefault("idempotency", {})[idem_key] = node_id
        return _ok({"node": dict(node), "reused": False})

    return store.mutate_json("portfolio_tree.json", DEFAULT_TREE, mutate)


def _node_rename(args):
    node_id = args.get("id")
    if not isinstance(node_id, str) or not node_id:
        return _err("id is required", "E_NOT_FOUND")
    name, error = _validate_name(args.get("name"))
    if error:
        return error
    version = args.get("version")

    def mutate(tree):
        nodes = tree.setdefault("nodes", [])
        node = _active_by_id(nodes).get(node_id)
        if node is None:
            return _err("node not found", "E_NOT_FOUND")
        version_error = _check_version(node, version)
        if version_error:
            return version_error
        node["name"] = name
        node["version"] += 1
        node["updated_at"] = _now_iso()
        return _ok({"node": dict(node)})

    return store.mutate_json("portfolio_tree.json", DEFAULT_TREE, mutate)


def _node_move(args):
    node_id = args.get("id")
    if not isinstance(node_id, str) or not node_id:
        return _err("id is required", "E_NOT_FOUND")
    parent_id = args.get("parent_id")
    if parent_id is not None and not isinstance(parent_id, str):
        return _err("parent_id must be a string or null", "E_PARENT_MISMATCH")
    sort_order = args.get("sort_order")
    if sort_order is not None and (isinstance(sort_order, bool) or not isinstance(sort_order, int)):
        return _err("sort_order must be an integer", "E_INVALID_INPUT")
    version = args.get("version")

    def mutate(tree):
        nodes = tree.setdefault("nodes", [])
        active = _active_by_id(nodes)
        node = active.get(node_id)
        if node is None:
            return _err("node not found", "E_NOT_FOUND")
        version_error = _check_version(node, version)
        if version_error:
            return version_error
        if parent_id is not None:
            if parent_id == node_id or parent_id in _descendants(nodes, node_id):
                return _err("move would create a cycle", "E_CYCLE")
            parent = active.get(parent_id)
            if parent is None or node["node_type"] not in ALLOWED_CHILDREN[parent["node_type"]]:
                return _err("parent_id incompatible with node_type", "E_PARENT_MISMATCH")
        node["parent_id"] = parent_id
        node["sort_order"] = (sort_order if sort_order is not None
                              else _next_sort_order(nodes, parent_id))
        node["version"] += 1
        node["updated_at"] = _now_iso()
        return _ok({"node": dict(node)})

    return store.mutate_json("portfolio_tree.json", DEFAULT_TREE, mutate)


def _node_reorder(args):
    items = args.get("items")
    if not isinstance(items, list) or not items:
        return _err("items must be a non-empty array", "E_INVALID_INPUT")

    def mutate(tree):
        nodes = tree.setdefault("nodes", [])
        active = _active_by_id(nodes)
        updates = []
        for item in items:
            if not isinstance(item, dict):
                return _err("each item must be an object", "E_INVALID_INPUT")
            node = active.get(item.get("id"))
            if node is None:
                return _err("node not found", "E_NOT_FOUND", {"id": item.get("id")})
            version_error = _check_version(node, item.get("version"))
            if version_error:
                return version_error
            order = item.get("sort_order")
            if isinstance(order, bool) or not isinstance(order, int):
                return _err("sort_order must be an integer", "E_INVALID_INPUT")
            updates.append((node, order))
        now = _now_iso()
        for node, order in updates:
            node["sort_order"] = order
            node["version"] += 1
            node["updated_at"] = now
        return _ok({"nodes": [dict(node) for node, _order in updates]})

    return store.mutate_json("portfolio_tree.json", DEFAULT_TREE, mutate)


def _node_soft_delete(args):
    node_id = args.get("id")
    if not isinstance(node_id, str) or not node_id:
        return _err("id is required", "E_NOT_FOUND")
    version = args.get("version")

    def mutate(tree):
        nodes = tree.setdefault("nodes", [])
        active = _active_by_id(nodes)
        node = active.get(node_id)
        if node is None:
            return _err("node not found", "E_NOT_FOUND")
        version_error = _check_version(node, version)
        if version_error:
            return version_error
        affected = [node_id] + _descendants(nodes, node_id)
        affected_set = set(affected)
        now = _now_iso()
        for entry in nodes:
            if entry["id"] in affected_set and entry.get("deleted_at") is None:
                entry["deleted_at"] = now
                entry["version"] += 1
                entry["updated_at"] = now
        return _ok({"node": dict(node), "affected": affected})

    return store.mutate_json("portfolio_tree.json", DEFAULT_TREE, mutate)


def _node_restore(args):
    node_id = args.get("id")
    if not isinstance(node_id, str) or not node_id:
        return _err("id is required", "E_NOT_FOUND")
    version = args.get("version")

    def mutate(tree):
        nodes = tree.setdefault("nodes", [])
        by_id = {node["id"]: node for node in nodes}
        node = by_id.get(node_id)
        if node is None:
            return _err("node not found", "E_NOT_FOUND")
        version_error = _check_version(node, version)
        if version_error:
            return version_error
        affected = [node_id] + _descendants(nodes, node_id)
        affected_set = set(affected)
        now = _now_iso()
        for entry in nodes:
            if entry["id"] in affected_set and entry.get("deleted_at") is not None:
                entry["deleted_at"] = None
                entry["version"] += 1
                entry["updated_at"] = now
        return _ok({"node": dict(node), "affected": affected})

    return store.mutate_json("portfolio_tree.json", DEFAULT_TREE, mutate)


_OPS = {
    "portfolio.tree.get": _tree_get,
    "portfolio.node.create": _node_create,
    "portfolio.node.rename": _node_rename,
    "portfolio.node.move": _node_move,
    "portfolio.node.reorder": _node_reorder,
    "portfolio.node.soft_delete": _node_soft_delete,
    "portfolio.node.restore": _node_restore,
}


def dispatch(cmd, args=None):
    """统一业务入口，返回 {ok, data, error}；与 handlers.CMDS 一一对应。"""
    args = args if isinstance(args, dict) else {}
    handler = _OPS.get(cmd)
    if handler is None:
        return _err("unknown portfolio command: %s" % cmd, "E_INVALID_INPUT")
    try:
        return handler(args)
    except ValueError as exc:
        return _err(str(exc), "E_INVALID_INPUT")
