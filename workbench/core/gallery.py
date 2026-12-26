# -*- coding: utf-8 -*-
"""Portable, pre-serialized local asset gallery cache.

The cache is rooted only at data/library. It uses background polling rather than
Linux-only inotify so the same contract works on Windows, Linux and macOS.
"""
import base64
import copy
import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
from datetime import datetime, timezone

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")
VIDEO_EXTS = (".mp4", ".webm", ".mov", ".mkv", ".avi")
EXTS = IMAGE_EXTS + VIDEO_EXTS
EXCLUDED_DIRS = {"_rejected", "_trash"}


class GalleryError(ValueError):
    pass


class GalleryCache:
    def __init__(self, root, poll_interval=2.0):
        self.root = os.path.realpath(root)
        self.poll_interval = max(0.25, float(poll_interval))
        self._body = None
        self._dirty = True
        self._watch_ok = False
        self._last_error = ""
        self._last_scan_at = None
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None
        os.makedirs(self.root, exist_ok=True)
        self.refresh()
        self._watch_ok = True
        self._thread = threading.Thread(target=self._loop, daemon=True, name="gallery-cache-poll")
        self._thread.start()

    def _scan(self):
        items = []
        if os.path.isdir(self.root):
            for directory, dirs, files in os.walk(self.root, followlinks=False):
                dirs[:] = [name for name in dirs
                           if name.lower() not in EXCLUDED_DIRS and not name.startswith(".")
                           and not os.path.islink(os.path.join(directory, name))]
                for filename in files:
                    extension = os.path.splitext(filename)[1].lower()
                    if extension not in EXTS:
                        continue
                    path = os.path.join(directory, filename)
                    try:
                        stat = os.stat(path, follow_symlinks=False)
                    except OSError:
                        continue
                    if not os.path.isfile(path) or os.path.islink(path):
                        continue
                    relative = os.path.relpath(path, self.root).replace(os.sep, "/")
                    asset_id = _asset_id_for_rel(relative)
                    kind = "video" if extension in VIDEO_EXTS else "image"
                    modified = float(stat.st_mtime)
                    items.append({
                        "asset_id": asset_id,
                        "prefix": "library/" + relative,
                        "rel": relative,
                        "name": filename,
                        "kind": kind,
                        "source": "library",
                        "size": int(stat.st_size),
                        "mtime": modified,
                        "mtime_ns": int(getattr(stat, "st_mtime_ns", modified * 1e9)),
                        "ctime": datetime.fromtimestamp(modified, timezone.utc).isoformat(),
                        "sha8": hashlib.md5(relative.encode("utf-8")).hexdigest()[:8],
                    })
        items.sort(key=lambda item: (-item["mtime"], item["rel"].casefold()))
        return json.dumps({"items": items, "total": len(items), "root": "data/library"},
                          ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    def refresh(self):
        with self._lock:
            try:
                body = self._scan()
            except Exception as exc:
                self._last_error = type(exc).__name__
                self._dirty = True
                self._watch_ok = False
                raise GalleryError("gallery scan failed: %s" % self._last_error) from exc
            self._body = body
            self._dirty = False
            self._watch_ok = True
            self._last_error = ""
            self._last_scan_at = datetime.now(timezone.utc).isoformat()
            return body

    def invalidate(self):
        with self._lock:
            self._dirty = True
        self._wake.set()

    def _loop(self):
        while not self._stop.is_set():
            self._wake.wait(self.poll_interval)
            self._wake.clear()
            if self._stop.is_set():
                break
            try:
                self.refresh()
            except GalleryError:
                # Keep last good body, but mark dirty so a request retries the scan.
                with self._lock:
                    self._dirty = True
                    self._watch_ok = False

    def get(self):
        with self._lock:
            needs_scan = self._body is None or self._dirty or not self._watch_ok
            body = self._body
        if needs_scan:
            body = self.refresh()
        return bytes(body)

    def stats(self):
        with self._lock:
            count = 0
            if self._body:
                try:
                    count = json.loads(self._body.decode("utf-8")).get("total", 0)
                except (ValueError, UnicodeDecodeError):
                    count = 0
            return {
                "watch_ok": self._watch_ok and bool(self._thread and self._thread.is_alive()),
                "dirty": self._dirty,
                "body_len": len(self._body) if self._body else 0,
                "items": count,
                "last_scan_at": self._last_scan_at,
                "root": "data/library",
                "last_error": self._last_error,
            }

    def close(self):
        self._stop.set()
        self._wake.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)


_CACHE = None
_CACHE_ROOT = None
_CACHE_LOCK = threading.RLock()


def _cache():
    from core import store
    global _CACHE, _CACHE_ROOT
    root = os.path.realpath(os.path.join(store.DATA_DIR, "library"))
    with _CACHE_LOCK:
        if _CACHE is None or _CACHE_ROOT != root:
            if _CACHE is not None:
                _CACHE.close()
            _CACHE = GalleryCache(root)
            _CACHE_ROOT = root
        return _CACHE


def _payload():
    try:
        return json.loads(_cache().get().decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise GalleryError("gallery cache payload is invalid") from exc


EXAMPLE_WORK_REL = "示例/作品一-云GPU工作台介绍.png"
EXAMPLE_WORK_TITLE = "作品一 · 云GPU工作台介绍（示例）"
EXAMPLE_WORK_INTRO = (
    "《云GPU工作台》Cloud GPU Workbench（示例作品，可删除）\n"
    "使命：降低 ComfyUI 的硬件门槛和创作者技术门槛，让没有高性能显卡、"
    "不懂代码的普通创作者，也能利用云 GPU 平台低成本开始自由创作。\n"
    "已实现：作品展示与灯箱审核（复制提示词/下载/合格/不合格）、项目与素材管理、"
    "功能键注册模块、MCP 接口与人工确认闸。\n"
    "接口能力：工作台提供稳定 API/MCP，用户的 AI 助手可接入执行。\n"
    "助手职责：复杂操作由用户自己的 AI 助手完成。\n"
    "规划中：真实云端 GPU 开卡、部署、排队生产链尚未完整验证，不作已交付承诺。"
)


def ensure_example_work():
    """首次启动且作品库为空时种入示例作品一；只种一次，删除后不复活。

    示例走真实作品数据路径（data/library 文件 + library_state 元数据），
    灯箱四键与普通作品一致；已有作品的用户不注入、不抢位。
    """
    from core import store
    state = _load_library_state()
    if state.get("example_work_seeded"):
        return {"seeded": False, "reason": "already_seeded"}
    if _payload()["items"]:
        _mutate_library_state(lambda current: (
            current.__setitem__("example_work_seeded", True),
            {"seeded": False, "reason": "library_not_empty"})[-1])
        return {"seeded": False, "reason": "library_not_empty"}
    source_png = os.path.join(store.PRODUCT_ROOT, "web", "assets", "example-work.png")
    source_b64 = source_png + ".b64"
    image = b""
    try:
        if os.path.isfile(source_png):
            with open(source_png, "rb") as handle:
                image = handle.read()
        else:
            with open(source_b64, "r", encoding="ascii") as handle:
                image = base64.b64decode(handle.read().strip(), validate=True)
    except (OSError, ValueError):
        return {"seeded": False, "reason": "bundled_screenshot_missing_or_invalid"}
    if not image.startswith(b"\x89PNG"):
        return {"seeded": False, "reason": "bundled_screenshot_invalid"}
    root = os.path.realpath(os.path.join(store.DATA_DIR, "library"))
    destination = os.path.realpath(os.path.join(root, *EXAMPLE_WORK_REL.split("/")))
    if os.path.commonpath((root, destination)) != root:
        return {"seeded": False, "reason": "path_escape"}
    os.makedirs(os.path.dirname(destination), exist_ok=True)
    if not os.path.exists(destination):
        with open(destination, "wb") as handle:
            handle.write(image)
    asset_id = _asset_id_for_rel(EXAMPLE_WORK_REL)
    def change(current):
        current["example_work_seeded"] = True
        current.setdefault("metadata", {})[asset_id] = {
            "title": EXAMPLE_WORK_TITLE,
            "description": EXAMPLE_WORK_INTRO,
            "prompt": EXAMPLE_WORK_INTRO,
            "source": "example:bundled-screenshot",
            "example": "true",
            "review_status": "unreviewed",
        }
        current.setdefault("tags", {})[asset_id] = ["示例"]
        _audit(current, "example_work.seeded", {"asset_id": asset_id})
        return {"seeded": True, "asset_id": asset_id}
    result = _mutate_library_state(change)
    _cache().invalidate()
    return result


def list_assets(kind=None, query=None, limit=1000, seed_examples=True):
    if kind not in (None, "image", "video"):
        raise GalleryError("kind must be image or video")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 5000:
        raise GalleryError("limit must be an integer from 1 to 5000")
    if seed_examples:
        ensure_example_work()
    needle = str(query or "").strip().casefold()
    items = _payload()["items"]
    state = _load_library_state()
    filtered = [item for item in items
                if (kind is None or item["kind"] == kind)
                and (not needle or needle in item["name"].casefold() or needle in item["rel"].casefold())]
    enriched = [_enrich(item, state) for item in filtered[:limit]]
    return {"items": enriched, "total": len(filtered), "limit": limit}


def get_asset(asset_id):
    if not isinstance(asset_id, str) or not asset_id:
        raise GalleryError("asset_id is required")
    state = _load_library_state()
    for item in _payload()["items"]:
        if item["asset_id"] == asset_id:
            return _enrich(item, state)
    raise GalleryError("asset not found")


def refresh():
    cache = _cache()
    body = cache.refresh()
    return {"total": json.loads(body.decode("utf-8"))["total"], "stats": cache.stats()}


def stats():
    return _cache().stats()



_LIBRARY_SCHEMA = 1
_FILE_LOCK = threading.RLock()
_METADATA_FIELDS = {"title", "description", "notes", "source", "license", "rating",
                    "prompt", "prompt_ref", "model_ref", "workflow_ref", "production_script_ref",
                    "execution_record_ref", "relations", "reproduction_status", "reproduction_gaps",
                    "quality_tier", "compute_precision", "task_type", "evidence_status",
                    "review_status", "example"}


def _asset_id_for_rel(relative):
    return "lib-" + hashlib.sha256(str(relative).encode("utf-8")).hexdigest()[:24]


def _library_state_path():
    from core import store
    return os.path.join(store.DATA_DIR, "library_state.json")


def _empty_library_state():
    return {"schema_version": _LIBRARY_SCHEMA, "favorites": [], "favorite_groups": {},
            "favorite_group_members": {}, "tags": {}, "metadata": {}, "trash": {}, "audit": [],
            "example_work_seeded": False}


def _load_library_state():
    path = _library_state_path()
    if not os.path.exists(path):
        return _empty_library_state()
    try:
        with open(path, "r", encoding="utf-8") as handle:
            state = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise GalleryError("library state is unreadable; refusing to overwrite it") from exc
    if not isinstance(state, dict) or state.get("schema_version") != _LIBRARY_SCHEMA:
        raise GalleryError("unsupported library state schema")
    for key, default in (("favorites", []), ("favorite_groups", {}), ("favorite_group_members", {}),
                         ("tags", {}), ("metadata", {}), ("trash", {}), ("audit", []),
                         ("example_work_seeded", False)):
        state.setdefault(key, copy.deepcopy(default))
    return state


def _mutate_library_state(fn):
    from core import atomic
    result = {}
    def mutator(state):
        if state.get("schema_version") != _LIBRARY_SCHEMA:
            raise GalleryError("unsupported library state schema")
        result.update(fn(state))
    atomic.atomic_write_json_locked(_library_state_path(), _load_library_state, mutator)
    return result


def _audit(state, event, details):
    state.setdefault("audit", []).append({"event": event, "at": datetime.now(timezone.utc).isoformat(),
                                          "details": details or {}})
    state["audit"] = state["audit"][-1000:]


def _enrich(item, state):
    value = copy.deepcopy(item)
    value["favorite"] = item["asset_id"] in set(state.get("favorites", []))
    value["favorite_groups"] = sorted(
        group_id for group_id, members in state.get("favorite_group_members", {}).items()
        if item["asset_id"] in members
    )
    value["tags"] = copy.deepcopy(state.get("tags", {}).get(item["asset_id"], []))
    value["metadata"] = copy.deepcopy(state.get("metadata", {}).get(item["asset_id"], {}))
    return value


def _asset_path(asset_id):
    from core import store
    item = get_asset(asset_id)
    root = os.path.realpath(os.path.join(store.DATA_DIR, "library"))
    path = os.path.realpath(os.path.join(root, *item["rel"].split("/")))
    if os.path.commonpath((root, path)) != root or not os.path.isfile(path):
        raise GalleryError("asset file is missing or outside library root")
    return root, path, item



_MEDIA_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".webp": "image/webp", ".gif": "image/gif", ".bmp": "image/bmp",
    ".mp4": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime",
    ".mkv": "video/x-matroska", ".avi": "video/x-msvideo",
}


def media_file(asset_id):
    """Resolve a library asset for the authenticated HTTP media handler.

    Returns only a server-side path and an allow-listed MIME type; never serialize
    this result into the API response or expose arbitrary filesystem paths.
    """
    if not isinstance(asset_id, str) or not re.fullmatch(r"lib-[0-9a-f]{24}", asset_id):
        raise GalleryError("invalid asset id")
    root, path, item = _asset_path(asset_id)
    extension = os.path.splitext(item["name"])[1].lower()
    content_type = _MEDIA_TYPES.get(extension)
    if not content_type:
        raise GalleryError("unsupported media type")
    try:
        if os.path.commonpath((root, os.path.realpath(path))) != root:
            raise GalleryError("media path escapes library root")
        info = os.stat(path, follow_symlinks=False)
        if not os.path.isfile(path) or os.path.islink(path) or not info.st_size >= 0:
            raise GalleryError("media file is not a regular file")
    except OSError as exc:
        raise GalleryError("media file unavailable") from exc
    return {"path": path, "content_type": content_type, "size": int(info.st_size),
            "asset_id": asset_id, "kind": item["kind"]}


def _file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def favorite_asset(asset_id, enabled):
    if not isinstance(enabled, bool):
        raise GalleryError("enabled must be boolean")
    item = get_asset(asset_id)
    def change(state):
        favorites = set(state.get("favorites", []))
        if enabled:
            favorites.add(asset_id)
        else:
            favorites.discard(asset_id)
        state["favorites"] = sorted(favorites)
        _audit(state, "favorite.set", {"asset_id": asset_id, "enabled": enabled})
        return {"item": _enrich(item, state)}
    return _mutate_library_state(change)


def create_favorite_group(name):
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 64:
        raise GalleryError("group name must be 1..64 characters")
    clean_name = name.strip()
    state = _load_library_state()
    if any(value.casefold() == clean_name.casefold()
           for value in state.get("favorite_groups", {}).values()):
        raise GalleryError("favorite group name already exists")
    group_id = uuid.uuid4().hex
    def change(current):
        if any(value.casefold() == clean_name.casefold()
               for value in current.get("favorite_groups", {}).values()):
            raise GalleryError("favorite group name already exists")
        current.setdefault("favorite_groups", {})[group_id] = clean_name
        current.setdefault("favorite_group_members", {})[group_id] = []
        _audit(current, "favorite_group.created", {"group_id": group_id})
        return {"group": {"group_id": group_id, "name": clean_name, "asset_ids": [], "total": 0}}
    return _mutate_library_state(change)


def list_favorite_groups():
    state = _load_library_state()
    groups = []
    members = state.get("favorite_group_members", {})
    for group_id, name in state.get("favorite_groups", {}).items():
        asset_ids = sorted(set(members.get(group_id, [])))
        groups.append({"group_id": group_id, "name": name, "asset_ids": asset_ids, "total": len(asset_ids)})
    groups.sort(key=lambda item: (item["name"].casefold(), item["group_id"]))
    return {"items": groups, "total": len(groups)}


def delete_favorite_group(group_id):
    if not isinstance(group_id, str) or not re.fullmatch(r"[0-9a-f]{32}", group_id):
        raise GalleryError("group_id must be a 32-character operation id")
    def change(state):
        groups = state.setdefault("favorite_groups", {})
        if group_id not in groups:
            raise GalleryError("favorite group not found")
        name = groups.pop(group_id)
        state.setdefault("favorite_group_members", {}).pop(group_id, None)
        _audit(state, "favorite_group.deleted", {"group_id": group_id})
        return {"group_id": group_id, "name": name, "deleted": True}
    return _mutate_library_state(change)


def set_favorite_group_membership(asset_id, group_id, enabled):
    if not isinstance(enabled, bool):
        raise GalleryError("enabled must be boolean")
    item = get_asset(asset_id)
    if not isinstance(group_id, str) or not re.fullmatch(r"[0-9a-f]{32}", group_id):
        raise GalleryError("group_id must be a 32-character operation id")
    def change(state):
        if group_id not in state.setdefault("favorite_groups", {}):
            raise GalleryError("favorite group not found")
        members = set(state.setdefault("favorite_group_members", {}).get(group_id, []))
        if enabled:
            members.add(asset_id)
        else:
            members.discard(asset_id)
        state["favorite_group_members"][group_id] = sorted(members)
        _audit(state, "favorite_group.asset", {"asset_id": asset_id, "group_id": group_id,
                                                "enabled": enabled})
        return {"item": _enrich(item, state), "group_id": group_id,
                "enabled": enabled}
    return _mutate_library_state(change)


def tag_asset(asset_id, tags):
    item = get_asset(asset_id)
    if not isinstance(tags, list) or len(tags) > 32:
        raise GalleryError("tags must be an array of at most 32 strings")
    normalized = []
    for tag in tags:
        if not isinstance(tag, str) or not tag.strip() or len(tag.strip()) > 40:
            raise GalleryError("each tag must be 1..40 characters")
        if tag.strip() not in normalized:
            normalized.append(tag.strip())
    def change(state):
        state.setdefault("tags", {})[asset_id] = normalized
        _audit(state, "tags.set", {"asset_id": asset_id, "count": len(normalized)})
        return {"item": _enrich(item, state)}
    return _mutate_library_state(change)


def update_metadata(asset_id, updates=None):
    item = get_asset(asset_id)
    if updates is None:
        return {"metadata": item.get("metadata", {})}
    if not isinstance(updates, dict) or not updates:
        raise GalleryError("updates must be a non-empty object")
    unknown = set(updates) - _METADATA_FIELDS
    if unknown:
        raise GalleryError("unsupported metadata fields: %s" % ", ".join(sorted(unknown)))
    clean = {}
    ref_fields = {"prompt_ref", "model_ref", "workflow_ref", "production_script_ref", "execution_record_ref"}
    for key, value in updates.items():
        if key == "rating":
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 5:
                raise GalleryError("rating must be an integer from 0 to 5")
        elif key in ref_fields:
            if (not isinstance(value, dict) or not isinstance(value.get("asset_id"), str)
                    or not value.get("asset_id") or not isinstance(value.get("version"), str)
                    or not value.get("version")):
                raise GalleryError("%s must contain asset_id and version" % key)
        elif key == "relations":
            if not isinstance(value, list) or len(value) > 64:
                raise GalleryError("relations must be a list with at most 64 entries")
            allowed_relations = {"uses_prompt", "uses_model", "produced_by_workflow", "produced_by_script",
                                 "uses_input", "executed_on", "verified_by", "derived_from",
                                 "belongs_to_project", "has_execution"}
            for relation in value:
                if (not isinstance(relation, dict) or relation.get("relation_type") not in allowed_relations
                        or not isinstance(relation.get("asset_id"), str) or not relation.get("asset_id")
                        or ("version" in relation and not isinstance(relation["version"], str))):
                    raise GalleryError("each relation requires a supported relation_type and asset_id")
        elif key == "reproduction_gaps":
            if not isinstance(value, list) or len(value) > 64 or any(not isinstance(x, str) or len(x) > 300 for x in value):
                raise GalleryError("reproduction_gaps must be a list of short text values")
        elif key == "reproduction_status":
            if value not in ("COMPLETE", "PARTIAL", "UNKNOWN"):
                raise GalleryError("reproduction_status is invalid")
        elif key == "quality_tier":
            if value not in ("Q1", "Q2", "Q3", "Q4", "Q5"):
                raise GalleryError("quality_tier is invalid")
        elif key == "compute_precision":
            if value not in ("FP32", "FP16", "BF16", "FP8", "INT8", "INT4", "OTHER"):
                raise GalleryError("compute_precision is invalid")
        elif key == "task_type":
            if value not in ("image", "video", "audio", "3d", "other"):
                raise GalleryError("task_type is invalid")
        elif key == "evidence_status":
            if value not in ("MEASURED", "PUBLIC_COLLECTED", "UNVERIFIED", "UNKNOWN"):
                raise GalleryError("evidence_status is invalid")
        elif not isinstance(value, str) or len(value) > 2000:
            raise GalleryError("%s must be text up to 2000 characters" % key)
        try:
            encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError):
            raise GalleryError("%s must be JSON-compatible" % key)
        if len(encoded) > 20000:
            raise GalleryError("%s metadata is too large" % key)
        clean[key] = copy.deepcopy(value)
    def change(state):
        metadata = state.setdefault("metadata", {}).setdefault(asset_id, {})
        metadata.update(clean)
        _audit(state, "metadata.updated", {"asset_id": asset_id, "fields": sorted(clean)})
        return {"metadata": copy.deepcopy(metadata)}
    return _mutate_library_state(change)



def edit_asset(asset_id, edit_type="flip", prompt=""):
    """Non-destructive, deterministic image transform compatible with mother /api/edit."""
    if not isinstance(edit_type, str):
        raise GalleryError("edit_type must be text")
    safe_type = re.sub(r"[^A-Za-z0-9_-]", "", edit_type)[:24] or "flip"
    if not isinstance(prompt, str) or len(prompt) > 2000:
        raise GalleryError("prompt must be text up to 2000 characters")
    item = get_asset(asset_id)
    if item.get("kind") != "image":
        raise GalleryError("deterministic edit supports image assets only")
    root, source, _item = _asset_path(asset_id)
    try:
        from PIL import Image, ImageEnhance
    except ImportError as exc:
        raise GalleryError("Pillow dependency unavailable; install the application runtime dependencies") from exc
    product_folder = (item["rel"].split("/", 1)[0] if "/" in item["rel"] else "san")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", product_folder):
        product_folder = "san"
    edited_root = os.path.realpath(os.path.join(root, "edited", product_folder))
    if os.path.commonpath((root, edited_root)) != root:
        raise GalleryError("edited output escapes library root")
    os.makedirs(edited_root, exist_ok=True)
    digest = hashlib.sha256((item["rel"] + safe_type + prompt).encode("utf-8")).hexdigest()[:8]
    base = os.path.splitext(os.path.basename(item["rel"]))[0]
    filename = "%s_%s_%s.png" % (base, safe_type, digest)
    destination = os.path.join(edited_root, filename)
    manifest_path = os.path.join(edited_root, "manifest.json")
    if not os.path.exists(destination):
        temp_path = destination + "." + uuid.uuid4().hex + ".tmp"
        try:
            with Image.open(source) as opened:
                image = opened.convert("RGB")
            image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            image = ImageEnhance.Color(image).enhance(1.25)
            image = ImageEnhance.Brightness(image).enhance(1.06)
            image.save(temp_path, format="PNG")
            os.replace(temp_path, destination)
        except Exception as exc:
            try:
                if os.path.exists(temp_path):
                    os.unlink(temp_path)
            except OSError:
                pass
            raise GalleryError("deterministic image edit failed: %s" % type(exc).__name__) from exc
    relative = os.path.relpath(destination, root).replace(os.sep, "/")
    parent_id = hashlib.sha256(item["rel"].encode("utf-8")).hexdigest()[:8]
    try:
        with open(manifest_path, "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        if not isinstance(manifest, dict) or not isinstance(manifest.get("items"), dict):
            raise ValueError("invalid manifest")
    except FileNotFoundError:
        manifest = {"items": {}}
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise GalleryError("edited manifest is unreadable; refusing to overwrite") from exc
    with Image.open(destination) as edited:
        width, height = edited.size
    manifest["items"][filename] = {
        "file": filename, "parent_rel": item["rel"], "parent_id": parent_id,
        "edit_type": safe_type, "prompt": prompt, "w": width, "h": height,
        "is_derived": True, "at": datetime.now(timezone.utc).isoformat(),
    }
    from core import atomic
    atomic.atomic_write_json(manifest_path, manifest)
    _cache().invalidate()
    derived = get_asset(_asset_id_for_rel(relative))
    return {"ok": True, "item": derived, "file": filename, "rel": relative,
            "parent_id": parent_id, "edit_type": safe_type, "width": width, "height": height,
            "source_asset_id": asset_id}



def dedup_report():
    groups = {}
    scanned = 0
    for item in _payload()["items"]:
        try:
            _root, path, _item = _asset_path(item["asset_id"])
            digest = _file_sha256(path)
        except (OSError, GalleryError):
            continue
        scanned += 1
        groups.setdefault(digest, []).append({"asset_id": item["asset_id"], "rel": item["rel"],
                                              "name": item["name"], "size": item["size"]})
    duplicates = [{"sha256": digest, "items": values, "count": len(values)}
                  for digest, values in groups.items() if len(values) > 1]
    duplicates.sort(key=lambda group: (-group["count"], group["sha256"]))
    return {"scanned": scanned, "duplicate_groups": duplicates,
            "duplicate_files": sum(group["count"] for group in duplicates)}


def _library_filesystem_lock():
    """独立于 JSON 状态锁的跨进程文件操作锁，保护 trash/restore 的移动步骤。"""
    from core import atomic
    return atomic._process_lock(_library_state_path() + ".filesystem")


def trash_asset(asset_id):
    with _FILE_LOCK, _library_filesystem_lock():
        root, source, item = _asset_path(asset_id)
        trash_id = uuid.uuid4().hex
        trash_dir = os.path.join(root, "_trash")
        os.makedirs(trash_dir, exist_ok=True)
        target_name = trash_id + "__" + os.path.basename(source)
        target = os.path.realpath(os.path.join(trash_dir, target_name))
        if os.path.commonpath((root, target)) != root:
            raise GalleryError("trash path escapes library root")
        record = {"trash_id": trash_id, "asset_id": asset_id, "original_rel": item["rel"],
                  "trashed_rel": "_trash/" + target_name, "name": item["name"],
                  "size": item["size"], "sha256": _file_sha256(source),
                  "trashed_at": datetime.now(timezone.utc).isoformat()}
        os.replace(source, target)
        try:
            _mutate_library_state(lambda state: (
                state.setdefault("trash", {}).__setitem__(trash_id, record),
                _audit(state, "asset.trashed", {"asset_id": asset_id, "trash_id": trash_id}),
                {"record": record})[-1])
        except Exception:
            os.replace(target, source)
            raise
        _cache().invalidate()
        return {"record": record}


def list_trash():
    state = _load_library_state()
    records = list(state.get("trash", {}).values())
    records.sort(key=lambda item: item.get("trashed_at", ""), reverse=True)
    return {"items": copy.deepcopy(records), "total": len(records)}


def restore_asset(trash_id):
    from core import store
    if not isinstance(trash_id, str) or not re.fullmatch(r"[0-9a-f]{32}", trash_id):
        raise GalleryError("trash_id must be a 32-character operation id")
    root = os.path.realpath(os.path.join(store.DATA_DIR, "library"))
    with _FILE_LOCK, _library_filesystem_lock():
        state = _load_library_state()
        record = state.get("trash", {}).get(trash_id)
        if not record:
            raise GalleryError("trash record not found")
        source = os.path.realpath(os.path.join(root, *record["trashed_rel"].split("/")))
        target = os.path.realpath(os.path.join(root, *record["original_rel"].split("/")))
        if os.path.commonpath((root, source)) != root or os.path.commonpath((root, target)) != root:
            raise GalleryError("restore path escapes library root")
        if not os.path.isfile(source):
            raise GalleryError("trashed file is missing")
        if os.path.exists(target):
            raise GalleryError("restore target already exists; refusing to overwrite")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        os.replace(source, target)
        try:
            def change(current):
                current.get("trash", {}).pop(trash_id, None)
                _audit(current, "asset.restored", {"asset_id": record["asset_id"], "trash_id": trash_id})
                return {"record": record, "asset_id": record["asset_id"]}
            result = _mutate_library_state(change)
        except Exception:
            os.replace(target, source)
            raise
        _cache().invalidate()
        return result


def materialize(studio_asset_id, folder=""):
    from core import studio, store
    state = studio._state()
    item = studio._find_item(state, studio_asset_id)
    if not item:
        raise GalleryError("studio asset not found")
    source = os.path.realpath(str(item.get("path") or ""))
    output_root = os.path.realpath(studio._outputs_dir())
    if os.path.commonpath((output_root, source)) != output_root or not os.path.isfile(source):
        raise GalleryError("studio asset path is missing or outside managed output directory")
    folder_text = str(folder or "")
    if folder_text.startswith(("/", "\\")) or os.path.isabs(folder_text):
        raise GalleryError("folder must be relative")
    parts = [part for part in folder_text.replace("\\", "/").split("/") if part]
    if any(part in (".", "..") or part.endswith((" ", ".")) or
           not re.fullmatch(r'[^<>:"|?*/\\\x00-\x1f]{1,64}', part) or
           part.upper().split(".")[0] in {"CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9", "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9"}
           for part in parts):
        raise GalleryError("folder contains an unsafe path segment")
    root = os.path.realpath(os.path.join(store.DATA_DIR, "library"))
    destination_dir = os.path.realpath(os.path.join(root, *parts))
    if os.path.commonpath((root, destination_dir)) != root:
        raise GalleryError("materialize destination escapes library root")
    os.makedirs(destination_dir, exist_ok=True)
    destination = os.path.realpath(os.path.join(destination_dir, os.path.basename(source)))
    if os.path.commonpath((root, destination)) != root or os.path.exists(destination):
        raise GalleryError("destination exists or escapes library root")
    shutil.copy2(source, destination)
    relative = os.path.relpath(destination, root).replace(os.sep, "/")
    asset_id = _asset_id_for_rel(relative)
    _mutate_library_state(lambda state: (
        state.setdefault("metadata", {}).setdefault(asset_id, {}).update({"source": "studio:" + str(studio_asset_id)}),
        _audit(state, "asset.materialized", {"asset_id": asset_id, "studio_asset_id": str(studio_asset_id)}),
        {})[-1])
    _cache().invalidate()
    return {"item": get_asset(asset_id)}


def dispatch(cmd, args):
    if cmd == "gallery.list":
        return {"ok": True, "data": list_assets(args.get("kind"), args.get("query"), args.get("limit", 1000)),
                "error": ""}
    if cmd == "gallery.get":
        return {"ok": True, "data": {"item": get_asset(args.get("asset_id"))}, "error": ""}
    if cmd == "gallery.refresh":
        return {"ok": True, "data": refresh(), "error": ""}
    if cmd == "gallery.stats":
        return {"ok": True, "data": stats(), "error": ""}
    if cmd == "gallery.favorite":
        return {"ok": True, "data": favorite_asset(args.get("asset_id"), args.get("enabled")), "error": ""}
    if cmd == "gallery.favorite_group.create":
        return {"ok": True, "data": create_favorite_group(args.get("name")), "error": ""}
    if cmd == "gallery.favorite_group.list":
        return {"ok": True, "data": list_favorite_groups(), "error": ""}
    if cmd == "gallery.favorite_group.delete":
        return {"ok": True, "data": delete_favorite_group(args.get("group_id")), "error": ""}
    if cmd == "gallery.favorite_group.asset":
        return {"ok": True, "data": set_favorite_group_membership(
            args.get("asset_id"), args.get("group_id"), args.get("enabled")), "error": ""}
    if cmd == "gallery.tag":
        return {"ok": True, "data": tag_asset(args.get("asset_id"), args.get("tags")), "error": ""}
    if cmd == "gallery.meta":
        return {"ok": True, "data": update_metadata(args.get("asset_id"), args.get("updates")), "error": ""}
    if cmd == "gallery.edit":
        return {"ok": True, "data": edit_asset(args.get("asset_id"),
                args.get("edit_type", "flip"), args.get("prompt", "")), "error": ""}
    if cmd == "gallery.dedup.report":
        return {"ok": True, "data": dedup_report(), "error": ""}
    if cmd == "gallery.trash":
        return {"ok": True, "data": trash_asset(args.get("asset_id")), "error": ""}
    if cmd == "gallery.trash.list":
        return {"ok": True, "data": list_trash(), "error": ""}
    if cmd == "gallery.restore":
        return {"ok": True, "data": restore_asset(args.get("trash_id")), "error": ""}
    if cmd == "gallery.materialize":
        return {"ok": True, "data": materialize(args.get("studio_asset_id"), args.get("folder", "")), "error": ""}
    return {"ok": False, "data": {}, "error": "unknown gallery operation: %s" % cmd}
