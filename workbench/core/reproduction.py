# -*- coding: utf-8 -*-
"""ComfyUI graph capture/replay and sidecar validation.

This is a product-safe adaptation of the reference workbench's generic
complete-reproduction mechanism. It contains no production prompts, credentials,
machine paths, or provider-specific execution code.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
from datetime import datetime, timezone

SCHEMA_VERSION = "2.0"
MAX_VARIANTS = 32
_MAX_SEED = (1 << 64) - 1
_SLOT_RULES = {
    "画面内容": (("CLIPTextEncode", "TextEncodeQwenImage", "TextEncodeQwenImage21"), ("text", "prompt"), "text"),
    "不要出现": (("CLIPTextEncode", "TextEncodeQwenImage", "TextEncodeQwenImage21"), ("negative_prompt",), "text"),
    "细节步数": (("KSampler", "KSamplerAdvanced"), ("steps",), "int"),
    "听话程度": (("KSampler", "KSamplerAdvanced"), ("cfg",), "float"),
    "抽卡随机号": (("KSampler",), ("seed",), "int"),
    "图片宽度": (("EmptyLatentImage", "EmptySD3LatentImage", "LatentImage"), ("width",), "int"),
    "图片高度": (("EmptyLatentImage", "EmptySD3LatentImage", "LatentImage"), ("height",), "int"),
    "出图文件名": (("SaveImage",), ("filename_prefix",), "text"),
}


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def graph_fingerprint(graph):
    if not isinstance(graph, dict) or not graph:
        raise ValueError("graph must be a non-empty object")
    return hashlib.sha256(canonical_json(graph).encode("utf-8")).hexdigest()


def validate_graph(graph):
    if not isinstance(graph, dict) or not graph:
        return False, "graph_required"
    for node_id, node in graph.items():
        if not isinstance(node_id, str) or not isinstance(node, dict):
            return False, "invalid_node"
        if not isinstance(node.get("class_type"), str) or not isinstance(node.get("inputs", {}), dict):
            return False, "invalid_node_schema"
    return True, "ok"


def find_nodes(graph, class_types):
    wanted = set(class_types)
    return [(node_id, node) for node_id, node in graph.items()
            if isinstance(node, dict) and node.get("class_type") in wanted]


def capture_graph(history_entry, prefix=None):
    if not isinstance(history_entry, dict):
        return None, "bad_entry"
    prompt = history_entry.get("prompt")
    if not isinstance(prompt, list) or len(prompt) < 3:
        return None, "no_full_graph"
    graph = prompt[2]
    valid, reason = validate_graph(graph)
    if not valid:
        return None, reason
    if prefix is not None:
        if not isinstance(prefix, str) or not prefix:
            return None, "bad_prefix"
        matches = [node for _, node in find_nodes(graph, ("SaveImage",))]
        if not any((node.get("inputs") or {}).get("filename_prefix") == prefix for node in matches):
            return None, "prefix_mismatch"
    saved = copy.deepcopy(graph)
    return saved, {
        "node_count": len(saved),
        "graph_fp": graph_fingerprint(saved),
        "class_types": sorted({node["class_type"] for node in saved.values()}),
    }


def _validate_seed(seed):
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= _MAX_SEED:
        raise ValueError("seed must be an integer between 0 and 2^64-1")
    return seed


def _validate_prefix(prefix):
    if prefix is None:
        return None
    if not isinstance(prefix, str) or not prefix or len(prefix) > 128:
        raise ValueError("prefix must be a non-empty string of at most 128 characters")
    if "\\" in prefix or prefix.startswith("/") or any(part in ("", ".", "..") for part in prefix.split("/")):
        raise ValueError("prefix contains an unsafe path segment")
    if not re.fullmatch(r"[A-Za-z0-9_.\-/]+", prefix):
        raise ValueError("prefix contains unsupported characters")
    return prefix


def replay_graph(graph, *, seed=None, prefix=None):
    valid, reason = validate_graph(graph)
    if not valid:
        raise ValueError(reason)
    if seed is not None:
        seed = _validate_seed(seed)
    prefix = _validate_prefix(prefix)
    result = copy.deepcopy(graph)
    if seed is not None:
        for _, node in find_nodes(result, ("KSampler",)):
            node.setdefault("inputs", {})["seed"] = seed
        for _, node in find_nodes(result, ("KSamplerAdvanced", "RandomNoise")):
            inputs = node.setdefault("inputs", {})
            field = "noise_seed" if "noise_seed" in inputs else "seed"
            if field in inputs:
                inputs[field] = seed
    if prefix is not None:
        for _, node in find_nodes(result, ("SaveImage",)):
            node.setdefault("inputs", {})["filename_prefix"] = prefix
    return result


def _deep_diff(left, right, path=""):
    if type(left) is not type(right):
        return [{"path": path, "a": left, "b": right}]
    if isinstance(left, dict):
        changes = []
        for key in sorted(set(left) | set(right)):
            child = (path + "." if path else "") + str(key)
            if key not in left or key not in right:
                changes.append({"path": child, "a": left.get(key), "b": right.get(key)})
            else:
                changes.extend(_deep_diff(left[key], right[key], child))
        return changes
    if isinstance(left, list):
        changes = []
        for index in range(max(len(left), len(right))):
            child = "%s[%d]" % (path, index)
            if index >= len(left) or index >= len(right):
                changes.append({"path": child, "a": left[index] if index < len(left) else None,
                                "b": right[index] if index < len(right) else None})
            else:
                changes.extend(_deep_diff(left[index], right[index], child))
        return changes
    return [] if left == right else [{"path": path, "a": left, "b": right}]


def verify_complete_replay(original, replayed):
    valid_a, reason_a = validate_graph(original)
    valid_b, reason_b = validate_graph(replayed)
    if not valid_a or not valid_b:
        return {"ok": False, "reason": reason_a if not valid_a else reason_b,
                "diffs": [], "illegal": []}
    diffs = _deep_diff(original, replayed)
    allowed = set()
    for node_id, node in original.items():
        kind = node.get("class_type")
        inputs = node.get("inputs") or {}
        if kind == "KSampler":
            allowed.add("%s.inputs.seed" % node_id)
        if kind in ("KSamplerAdvanced", "RandomNoise"):
            field = "noise_seed" if "noise_seed" in inputs else "seed"
            if field in inputs:
                allowed.add("%s.inputs.%s" % (node_id, field))
        if kind == "SaveImage":
            allowed.add("%s.inputs.filename_prefix" % node_id)
    illegal = [diff for diff in diffs if diff["path"] not in allowed]
    return {"ok": not illegal, "diffs": diffs, "illegal": illegal,
            "changed_fields": sorted({diff["path"].rsplit(".", 1)[-1] for diff in diffs})}


def make_variants(graph, seeds, *, prefix=None):
    valid, reason = validate_graph(graph)
    if not valid:
        raise ValueError(reason)
    if not isinstance(seeds, list) or not seeds or len(seeds) > MAX_VARIANTS:
        raise ValueError("seeds must contain 1..%d values" % MAX_VARIANTS)
    validated_prefix = _validate_prefix(prefix)
    result = []
    for index, seed in enumerate(seeds, 1):
        seed = _validate_seed(seed)
        item_prefix = ("%s_%03d" % (validated_prefix, index)) if validated_prefix is not None else None
        result.append({"seed": seed, "prefix": item_prefix,
                       "graph": replay_graph(graph, seed=seed, prefix=item_prefix)})
    return result


def extract_slots(graph):
    valid, reason = validate_graph(graph)
    if not valid:
        raise ValueError(reason)
    slots = {}
    for slot, (classes, fields, _kind) in _SLOT_RULES.items():
        values = []
        for _, node in find_nodes(graph, classes):
            inputs = node.get("inputs") or {}
            for field in fields:
                if field in inputs:
                    values.append(inputs[field])
                    break
        if values:
            slots[slot] = values[0] if len(values) == 1 else values
    return slots


def apply_slots(graph, slots):
    valid, reason = validate_graph(graph)
    if not valid:
        raise ValueError(reason)
    if not isinstance(slots, dict):
        raise ValueError("slots must be an object")
    result = copy.deepcopy(graph)
    for slot, value in slots.items():
        rule = _SLOT_RULES.get(slot)
        if not rule:
            continue
        classes, fields, kind = rule
        targets = []
        for _, node in find_nodes(result, classes):
            inputs = node.setdefault("inputs", {})
            field = next((candidate for candidate in fields if candidate in inputs), None)
            if field is not None:
                targets.append((inputs, field))
        values = value if isinstance(value, list) else [value] * len(targets)
        if isinstance(value, list) and len(value) != len(targets):
            raise ValueError("slot %s value count does not match target node count" % slot)
        for (inputs, field), item in zip(targets, values):
            if kind == "int":
                if isinstance(item, bool):
                    raise ValueError("slot %s requires an integer" % slot)
                item = int(item)
            elif kind == "float":
                if isinstance(item, bool):
                    raise ValueError("slot %s requires a finite number" % slot)
                item = float(item)
                if not math.isfinite(item):
                    raise ValueError("slot %s requires a finite number" % slot)
            elif not isinstance(item, str):
                raise ValueError("slot %s requires text" % slot)
            inputs[field] = item
    return result


def build_sidecar(graph, *, rel="", name="", source="comfyui", run_id=""):
    valid, reason = validate_graph(graph)
    if not valid:
        raise ValueError(reason)
    return {
        "schema_version": SCHEMA_VERSION,
        "rel": str(rel),
        "name": str(name),
        "source": str(source),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "run_id": str(run_id),
        "graph": copy.deepcopy(graph),
        "graph_fp": graph_fingerprint(graph),
        "slots": extract_slots(graph),
        "node_count": len(graph),
    }


def validate_sidecar(sidecar):
    if not isinstance(sidecar, dict):
        return False, "not_object"
    if sidecar.get("schema_version") != SCHEMA_VERSION:
        return False, "unsupported_schema"
    valid, reason = validate_graph(sidecar.get("graph"))
    if not valid:
        return False, reason
    if not isinstance(sidecar.get("slots"), dict):
        return False, "slots_required"
    if sidecar.get("graph_fp") != graph_fingerprint(sidecar["graph"]):
        return False, "graph_fingerprint_mismatch"
    if sidecar.get("node_count") != len(sidecar["graph"]):
        return False, "node_count_mismatch"
    return True, "ok"



def _safe_media_id(media_id):
    if not isinstance(media_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", media_id):
        raise ValueError("media_id must contain only letters, digits, '_' or '-' (1..128 chars)")
    return media_id


def _sidecar_location(media_id):
    from core import store
    root = os.path.realpath(os.path.join(store.DATA_DIR, "sidecars"))
    target_dir = os.path.realpath(os.path.join(root, _safe_media_id(media_id)))
    if os.path.commonpath((root, target_dir)) != root:
        raise ValueError("sidecar path escapes data directory")
    return root, target_dir


def save_sidecar(media_id, sidecar):
    """Persist immutable graph-fingerprint versions under data/sidecars; never accepts a path."""
    media_id = _safe_media_id(media_id)
    valid, reason = validate_sidecar(sidecar)
    if not valid:
        return {"ok": False, "reason": "invalid:" + reason}
    stored = copy.deepcopy(sidecar)
    if stored.get("media_id") not in (None, media_id):
        return {"ok": False, "reason": "media_id_mismatch"}
    stored["media_id"] = media_id
    graph_fp = stored["graph_fp"]
    if not re.fullmatch(r"[0-9a-f]{64}", graph_fp):
        return {"ok": False, "reason": "invalid_graph_fingerprint"}
    root, target_dir = _sidecar_location(media_id)
    os.makedirs(target_dir, exist_ok=True)
    target_dir = os.path.realpath(target_dir)
    if os.path.commonpath((root, target_dir)) != root:
        return {"ok": False, "reason": "sidecar path escapes data directory"}
    target = os.path.join(target_dir, graph_fp + ".json")
    if os.path.exists(target):
        existing, why = _read_sidecar_file(target)
        if existing is None:
            return {"ok": False, "reason": "existing_sidecar_invalid:" + why}
        if existing.get("media_id") != media_id:
            return {"ok": False, "reason": "existing_media_id_mismatch"}
        return {"ok": True, "created": False, "graph_fp": graph_fp,
                "relative_path": "sidecars/%s/%s.json" % (media_id, graph_fp)}
    from core import atomic
    atomic.atomic_write_json(target, stored)
    return {"ok": True, "created": True, "graph_fp": graph_fp,
            "relative_path": "sidecars/%s/%s.json" % (media_id, graph_fp)}


def _read_sidecar_file(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            value = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError):
        return None, "unreadable"
    valid, reason = validate_sidecar(value)
    return (value, "ok") if valid else (None, reason)


def load_sidecar(media_id, graph_fp=None):
    media_id = _safe_media_id(media_id)
    root, target_dir = _sidecar_location(media_id)
    if not os.path.isdir(target_dir):
        return None, "missing"
    target_dir = os.path.realpath(target_dir)
    if os.path.commonpath((root, target_dir)) != root:
        return None, "sidecar path escapes data directory"
    if graph_fp is not None:
        if not isinstance(graph_fp, str) or not re.fullmatch(r"[0-9a-f]{64}", graph_fp):
            raise ValueError("graph_fp must be a 64-character lowercase SHA256")
        candidates = [graph_fp + ".json"]
    else:
        candidates = [name for name in os.listdir(target_dir) if re.fullmatch(r"[0-9a-f]{64}\.json", name)]
    versions = []
    for name in candidates:
        path = os.path.realpath(os.path.join(target_dir, name))
        if os.path.commonpath((target_dir, path)) != target_dir or not os.path.isfile(path):
            continue
        value, reason = _read_sidecar_file(path)
        if value is not None and value.get("media_id") == media_id:
            versions.append(value)
    if not versions:
        return None, "missing_or_invalid"
    versions.sort(key=lambda item: str(item.get("created_at", "")), reverse=True)
    return versions[0], ""



def dispatch(cmd, args):
    if cmd == "repro.capture":
        graph, info = capture_graph(args.get("history_entry"), args.get("prefix"))
        return {"ok": graph is not None, "data": {"graph": graph, "info": info},
                "error": "" if graph is not None else str(info)}
    if cmd == "repro.replay":
        graph = replay_graph(args.get("graph"), seed=args.get("seed"), prefix=args.get("prefix"))
        return {"ok": True, "data": {"graph": graph,
                "verification": verify_complete_replay(args["graph"], graph),
                "graph_fp": graph_fingerprint(graph)}, "error": ""}
    if cmd == "repro.variants":
        variants = make_variants(args.get("graph"), args.get("seeds"), prefix=args.get("prefix"))
        return {"ok": True, "data": {"items": variants, "count": len(variants)}, "error": ""}
    if cmd == "repro.slots.extract":
        return {"ok": True, "data": {"slots": extract_slots(args.get("graph"))}, "error": ""}
    if cmd == "repro.slots.apply":
        graph = apply_slots(args.get("graph"), args.get("slots"))
        return {"ok": True, "data": {"graph": graph, "graph_fp": graph_fingerprint(graph)}, "error": ""}
    if cmd == "repro.sidecar.build":
        sidecar = build_sidecar(args.get("graph"), rel=args.get("rel", ""),
                                 name=args.get("name", ""), source=args.get("source", "comfyui"),
                                 run_id=args.get("run_id", ""))
        return {"ok": True, "data": {"sidecar": sidecar}, "error": ""}
    if cmd == "repro.sidecar.validate":
        ok, reason = validate_sidecar(args.get("sidecar"))
        return {"ok": ok, "data": {"valid": ok, "reason": reason}, "error": "" if ok else reason}
    if cmd == "repro.sidecar.save":
        result = save_sidecar(args.get("media_id"), args.get("sidecar"))
        return {"ok": result["ok"], "data": result, "error": "" if result["ok"] else result["reason"]}
    if cmd == "repro.sidecar.load":
        sidecar, reason = load_sidecar(args.get("media_id"), args.get("graph_fp"))
        return {"ok": sidecar is not None, "data": {"sidecar": sidecar, "reason": reason},
                "error": "" if sidecar is not None else reason}
    if cmd == "repro.slots.help":
        return {"ok": True, "data": {"slots": {key: value[2] for key, value in _SLOT_RULES.items()}},
                "error": ""}
    return {"ok": False, "data": {}, "error": "unknown reproduction operation: %s" % cmd}
