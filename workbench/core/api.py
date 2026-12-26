# -*- coding: utf-8 -*-
"""云GPU开发工作台 路由层（worker A）。

契约 §2：`ROUTES = [(method, path_regex, handler_name), ...]`；handler 命名 h_<action>。
写操作校验 header X-Forge-Token（走 core.secrets.get_token：环境变量 > .env > config 迁移 > 自动生成），读操作开放。
flywheel 两个路由挂 worker C 的纯函数 consume()/compute_rates()，C 文件缺席时
try/except ImportError 兜底返回明确错误，不让服务崩。
"""
import hashlib
import hmac
import json
import os
import re
import threading
import uuid
from datetime import datetime, timedelta, timezone

from core import store
from core import secrets as _secrets

# 服务启动时刻（供 health.uptime_s），由 app 侧设置
START_TIME = None
_PROJECT_MEDIA_LOCK = threading.RLock()

# 跳级迁移允许下一步（ADR-006）；409 响应在 detail.allowed_next 中给出。
ALLOWED_PRODUCTION_NEXT = {
    "batch_created": ["start_production"],
    "producing": ["submit_review"],
    "reviewing": ["return_to_production", "finalize"],
    "completed": [],
}
PROJECT_MEDIA_ACTIONS = ("approved", "rejected", "soft_delete", "restore")
BATCH_STAGES = ("unreviewed", "approved", "rejected", "asset", "recycle")
DEFAULT_PAGE_LIMIT = 20
MAX_PAGE_LIMIT = 100

# worker C 的 flywheel 模块：存在则 import 真实纯函数，缺席则置 None 并给明确错误
_flywheel = None
_flywheel_error = None
try:
    from core import flywheel as _flywheel  # noqa: F401
except ImportError as exc:  # worker C 尚未落盘
    _flywheel_error = "flywheel module unavailable: %s" % exc
except Exception as exc:  # C 文件存在但其自身有错（语法/依赖）：同样兜底，服务不崩
    _flywheel_error = "flywheel module load error: %s" % exc


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _json_bytes(payload, status_label="ok"):
    """所有 handler 统一返回 (http_status:int, payload:dict)。"""
    return payload


# ---------------- 路由表（契约 §2 全 14 条） ----------------

ROUTES = [
    ("GET",    r"^/api/health$",                 "h_health"),
    ("GET",    r"^/api/home/status$",           "h_home_status"),
    ("GET",    r"^/api/projects$",               "h_projects_get"),
    ("GET",    r"^/api/portfolio/tree$",          "h_portfolio_tree"),
    ("GET",    r"^/api/gallery/assets$",          "h_gallery_assets"),
    ("GET",    r"^/api/gallery/asset$",           "h_gallery_asset"),
    ("POST",   r"^/api/projects$",               "h_projects_post"),
    ("GET",    r"^/api/batches$",                "h_batches"),
    ("GET",    r"^/api/backup/status$",           "h_backup_status"),
    ("POST",   r"^/api/backup/run$",              "h_backup_run"),
    ("POST",   r"^/api/backup/verify$",           "h_backup_verify"),
    ("POST",   r"^/api/backup/restore/preview$", "h_backup_restore_preview"),
    ("POST",   r"^/api/backup/restore$",        "h_backup_restore"),
    ("POST",   r"^/api/project-media/action$",   "h_project_media_action"),
    ("POST",   r"^/api/project-media/batch-action$", "h_project_media_batch_action"),
    ("POST",   r"^/api/production/check-name$",  "h_production_check_name"),
    ("POST",   r"^/api/production/claim$",       "h_production_claim"),
    ("GET",    r"^/api/production/batch$",       "h_production_batch_get"),
    ("POST",   r"^/api/production/batch$",       "h_production_batch"),
    ("GET",    r"^/api/experience$",             "h_experience"),
    ("GET",    r"^/api/methodology$",             "h_methodology"),
    ("GET",    r"^/api/experience/search$",      "h_experience_search"),
    ("GET",    r"^/api/capability-packages$",      "h_capability_packages"),
    ("GET",    r"^/api/capability-package$",       "h_capability_package"),
    ("GET",    r"^/api/recipes$",                "h_recipes"),
    ("GET",    r"^/api/workflows$",              "h_workflows"),
    ("GET",    r"^/api/public-defaults/workflows$", "h_public_workflow_templates"),
    ("GET",    r"^/api/public-defaults/workflow$", "h_public_workflow_template"),
    ("GET",    r"^/api/matrix$",                 "h_matrix_status"),
    ("GET",    r"^/api/matrix/query$",           "h_matrix_query"),
    ("GET",    r"^/api/workflow/[^/]+$",         "h_workflow_get"),
    ("GET",    r"^/api/config$",                 "h_config_get"),
    ("GET",    r"^/api/data-updates/status$",       "h_data_update_status"),
    ("GET",    r"^/api/leaderboard$",                 "h_leaderboard_list"),
    ("POST",   r"^/api/leaderboard/submit$",          "h_leaderboard_submit"),
    ("POST",   r"^/api/data-updates/check$",        "h_data_update_check"),
    ("POST",   r"^/api/data-updates/settings$",     "h_data_update_settings"),
    ("POST",   r"^/api/data-updates/rollback$",     "h_data_update_rollback"),
    ("POST",   r"^/api/config$",                 "h_config_post"),
    ("GET",    r"^/api/agent_spec$",             "h_agent_spec"),
    ("GET",    r"^/api/agent_conformance/spec$",  "h_agent_conformance_spec"),
    ("GET",    r"^/api/agent_tools/manifest$",    "h_agent_tools_manifest"),
    # ---- 向导产品化路由（WIZARD-CONTRACT §4，lead 集成接线） ----
    ("GET",    r"^/api/wizard/status$",          "h_wizard_status"),
    ("POST",   r"^/api/wizard/next$",            "h_wizard_next"),
    ("POST",   r"^/api/wizard/reset$",           "h_wizard_reset"),
    ("GET",    r"^/api/adapters$",               "h_adapters"),
    # ---- 四套常驻机制（MECHANISMS-CONTRACT §6 V9，lead 集成接线） ----
    ("GET",    r"^/api/platform-sessions$",        "h_platform_sessions"),
    ("GET",    r"^/api/platform-sessions/([a-z][a-z0-9_-]{1,31})/status$", "h_platform_session_status"),
    ("POST",   r"^/api/platform-sessions/modelscope/api-token$", "h_modelscope_api_token"),
    ("POST",   r"^/api/platform-sessions/modelscope/api-token/delete$", "h_modelscope_api_token_delete"),
    ("GET",    r"^/api/platform-sessions/modelscope/hardware$", "h_modelscope_hardware"),
    ("GET",    r"^/api/cookie/status$",          "h_cookie_status"),
    ("GET",    r"^/api/cookie/probe$",           "h_cookie_probe"),
    ("GET",    r"^/api/sched/status$",           "h_sched_status"),
    ("POST",   r"^/api/sched/tick$",             "h_sched_tick"),
    ("POST",   r"^/api/doctor$",                 "h_doctor"),
    ("GET",    r"^/api/flywheel/rates$",         "h_flywheel_rates"),
    ("POST",   r"^/api/flywheel/consume$",       "h_flywheel_consume"),
    # ---- 产品化启动面板（PRODUCT-CONTRACT §3/§5，lead 集成接线） ----
    ("GET",    r"^/api/product/entry$",          "h_product_entry"),
    # ---- 功能层通用入口（/api/op：POST 带 token，cmd 为 manifest 里的 op 名） ----
    ("POST",   r"^/api/op$",                     "h_op"),
]


# ---------------- 鉴权（写操作） ----------------

def check_token(headers):
    """返回 (ok:bool)。token 走 secrets.get_token（环境变量 > .env > config 迁移 > 自动生成）。

    注意：若 config 里仍是旧明文，get_token 会迁移并清空 config.json；clear_disk=False
    避免与并发写 config 的 handler 竞态（磁盘清理由 autoconfig/run 启动阶段统一做）。
    """
    # L4 修复：HTTP 头名大小写不敏感（RFC 7230），旧版只认 3 种精确拼写，
    # X-FORGE-TOKEN / x-forge-token 之外的混写会误判 401。
    supplied = None
    lowered = {}
    for key, val in headers.items():
        lowered[key.lower()] = val
    for key in ("x-forge-token", "x_forge_token"):
        if key in lowered:
            supplied = lowered[key]
            break
    cfg = store.load_config()
    expected = _secrets.get_token(cfg, clear_disk=False)
    return supplied is not None and hmac.compare_digest(str(supplied), str(expected))


# ---------------- handlers ----------------

def h_health(ctx):
    """GET /api/health → {ok:true,version,uptime_s}"""
    import time
    uptime = 0
    if START_TIME is not None:
        uptime = max(0, int(time.time() - START_TIME))
    return 200, {"ok": True, "version": store.load_config().get("version", "0.0.1"), "uptime_s": uptime}


def h_home_status(ctx):
    """GET /api/home/status → 服务、平台授权与前置条件摘要；不返回认证材料或个人资料原文。"""
    _, health = h_health(ctx)
    provider = _wizard_dispatch("provider.health", {"platform": "amd"})
    provider_data = provider.get("data") if isinstance(provider, dict) else {}
    provider_data = provider_data if isinstance(provider_data, dict) else {}

    points_result = _wizard_dispatch("collect_points", {"platform": "amd"})
    points_data = points_result.get("data") if isinstance(points_result, dict) else {}
    points_data = points_data if isinstance(points_data, dict) else {}
    userinfo = points_data.get("userinfo")
    profile_complete = None
    if isinstance(userinfo, dict):
        for key in ("IsProfileComplete", "isProfileComplete", "profile_complete"):
            if key in userinfo and isinstance(userinfo[key], bool):
                profile_complete = userinfo[key]
                break

    balance = points_data.get("points")
    activities = points_data.get("activities")
    safe_activities = []
    if isinstance(activities, list):
        for item in activities[:8]:
            if not isinstance(item, dict):
                continue
            safe_activities.append({
                key: item[key] for key in ("title", "name", "description", "points", "url", "status")
                if isinstance(item.get(key), (str, int, float, bool))
            })

    return 200, {
        "service": {
            "ok": bool(health.get("ok")),
            "version": health.get("version", ""),
            "uptime_s": health.get("uptime_s", 0),
        },
        "amd": {
            "status": provider_data.get("status", "UNKNOWN"),
            "verified": provider_data.get("verified") is True,
            "reason": provider_data.get("reason") or (provider.get("error", "") if isinstance(provider, dict) else ""),
            "capabilities": provider_data.get("capabilities", {}),
        },
        "prerequisites": {
            "profile_complete": profile_complete,
            "points_status": points_data.get("status", "UNKNOWN"),
            "points": balance if isinstance(balance, (int, float)) and not isinstance(balance, bool) else None,
            "activities": safe_activities,
            "reason": "" if points_result.get("ok") else str(points_result.get("error", "积分信息暂不可读取")),
        },
    }

def h_portfolio_tree(ctx):
    from core import portfolio_tree
    return 200, portfolio_tree.dispatch("portfolio.tree.get", {})


def h_gallery_assets(ctx):
    from core import gallery
    query = ctx.get("query") or {}
    def one(name, default=None):
        value = query.get(name) if isinstance(query, dict) else None
        if isinstance(value, list):
            return value[0] if value else default
        return default if value is None else value
    kind = one("kind")
    search = one("q")
    try:
        limit = int(one("limit", 1000))
        return 200, gallery.list_assets(kind=kind, query=search, limit=limit, seed_examples=False)
    except (ValueError, gallery.GalleryError) as exc:
        return 400, {"ok": False, "status": "REJECTED", "error": str(exc)}


def h_gallery_asset(ctx):
    from core import gallery
    query = ctx.get("query") or {}
    asset_id = query.get("asset_id") if isinstance(query, dict) else None
    if isinstance(asset_id, list):
        asset_id = asset_id[0] if asset_id else None
    try:
        item = gallery.get_asset(asset_id)
        media = gallery.media_file(asset_id)
        item["sha256"] = gallery._file_sha256(media["path"])
        item["size_bytes"] = media["size"]
        item["media_type"] = media["content_type"]
        return 200, {"ok": True, "item": item}
    except gallery.GalleryError as exc:
        return 404, {"ok": False, "status": "NOT_FOUND", "error": str(exc)}


def h_projects_get(ctx):
    """GET /api/projects → {items:[{id,name,status,created_at}]}"""
    return 200, {"items": store.load_projects()}


def h_projects_post(ctx):
    """POST /api/projects {name} → 跨进程安全创建项目。需 token。"""
    body = ctx.get("body") or {}
    name = body.get("name")
    if not isinstance(name, str) or not name.strip():
        return 400, {"error": "name required"}
    item = {
        "id": "prj-" + uuid.uuid4().hex[:8],
        "name": name.strip(),
        "status": "active",
        "created_at": _now_iso(),
    }
    store.mutate_json("projects.json", [], lambda projects: projects.append(item))
    return 200, item


def _project_media_identity(batch, media):
    """Compatibility wrapper; identity logic lives in the shared media module."""
    from core.media_identity import project_media_identity
    return project_media_identity(batch, media)


def _media_key(batch):
    for key in ("media", "images", "thumbs", "shots"):
        if isinstance(batch.get(key), list):
            return key
    return "media"


def _query_one(query, key, default=""):
    value = query.get(key, default) if isinstance(query, dict) else default
    if isinstance(value, list):
        return value[0] if value else default
    return value if value is not None else default


def _media_in_stage(media, stage):
    if not isinstance(media, dict):
        return False
    deleted = bool(media.get("deleted_at"))
    if stage == "recycle":
        return deleted
    if deleted:
        return False
    return (media.get("review_status") or "unreviewed") == stage


def h_batches(ctx):
    """GET /api/batches?project=&stage=&page=&limit= → 富化只读条目。

    不传 page/limit 时保持旧全量 {"items": [...]} 行为以兼容既有测试。
    """
    query = ctx.get("query") or {}
    project = _query_one(query, "project")
    stage = _query_one(query, "stage")
    page_raw = _query_one(query, "page", None)
    limit_raw = _query_one(query, "limit", None)
    if stage and stage not in BATCH_STAGES:
        return 400, {"ok": False, "error": "unsupported stage"}
    paginated = page_raw not in (None, "") or limit_raw not in (None, "")
    page, limit = 1, DEFAULT_PAGE_LIMIT
    if paginated:
        try:
            if page_raw not in (None, ""):
                page = int(page_raw)
            if limit_raw not in (None, ""):
                limit = int(limit_raw)
        except (TypeError, ValueError):
            return 400, {"ok": False, "error": "page and limit must be integers"}
        if page < 1 or limit < 1:
            return 400, {"ok": False, "error": "page and limit must be positive integers"}
        limit = min(limit, MAX_PAGE_LIMIT)
    batches = store.load_batches()
    if project:
        batches = [b for b in batches if isinstance(b, dict) and str(b.get("project", "")) == str(project)]
    enriched = []
    for batch in batches:
        if not isinstance(batch, dict):
            continue
        row = dict(batch)
        key = _media_key(row)
        media_rows = []
        for raw in row.get(key, []):
            media = {"url": raw} if isinstance(raw, str) else dict(raw) if isinstance(raw, dict) else None
            if media is None:
                continue
            media["_media_id"] = _project_media_identity(row, media)
            from core.media_identity import asset_id_from_media
            asset_id = asset_id_from_media(media)
            if asset_id:
                media["_asset_id"] = asset_id
            media_rows.append(media)
        row[key] = media_rows
        if stage:
            row[key] = [media for media in media_rows if _media_in_stage(media, stage)]
            if not row[key]:
                continue
        enriched.append(row)
    if not paginated:
        return 200, {"items": enriched}
    total = len(enriched)
    start = (page - 1) * limit
    items = enriched[start:start + limit]
    return 200, {"items": items, "total": total, "page": page,
                 "limit": limit, "hasMore": start + len(items) < total}


def h_backup_status(ctx):
    from core import backup
    return 200, backup.status()


def h_backup_run(ctx):
    from core import backup
    try:
        return 200, {"ok": True, "backup": backup.run_backup()}
    except backup.BackupError as exc:
        return 400, {"ok": False, "error": str(exc)}


def h_backup_verify(ctx):
    from core import backup
    result = backup.verify_backup()
    return (200 if result.get("ok") else 409), result



def h_backup_restore_preview(ctx):
    from core import backup
    body = ctx.get("body") or {}
    try:
        return 200, backup.preview_restore(body.get("destination"))
    except backup.BackupError as exc:
        return 400, {"ok": False, "error": str(exc)}


def h_backup_restore(ctx):
    from core import backup
    body = ctx.get("body") or {}
    try:
        return 200, backup.restore_backup(body.get("destination"))
    except backup.BackupError as exc:
        return 409, {"ok": False, "error": str(exc)}


def _apply_project_media_action(batches, item):
    """单条项目作品审核/回收的纯逻辑；单条与批量路由共用，行为不放宽。

    返回 {"status": int, "payload": dict}；失败时不改动 batches。
    """
    project_id = str(item.get("project_id") or "").strip()
    batch_id = str(item.get("batch_id") or "").strip()
    media_id = str(item.get("media_id") or "").strip()
    action = item.get("action")
    if not project_id or not batch_id or not media_id:
        return {"status": 400, "payload": {"ok": False, "error": "project_id, batch_id and media_id are required"}}
    if action not in PROJECT_MEDIA_ACTIONS:
        return {"status": 400, "payload": {"ok": False, "error": "unsupported action"}}
    matches = []
    for batch_index, batch in enumerate(batches):
        if not isinstance(batch, dict) or str(batch.get("id") or "") != batch_id or str(batch.get("project") or "") != project_id:
            continue
        key = _media_key(batch)
        for media_index, raw in enumerate(batch.get(key, [])):
            media = {"url": raw} if isinstance(raw, str) else raw
            if isinstance(media, dict) and _project_media_identity(batch, media) == media_id:
                matches.append((batch_index, key, media_index, media))
    if len(matches) != 1:
        return {"status": 409, "payload": {"ok": False, "error": "media identity missing or ambiguous; no changes made", "matches": len(matches)}}
    bi, key, mi, media = matches[0]
    current = media.get("review_status", "unreviewed")
    deleted = bool(media.get("deleted_at"))
    matched_batch = batches[bi]
    production = matched_batch.get("production") if isinstance(matched_batch.get("production"), dict) else None
    if production and action in ("approved", "rejected") and production.get("status") != "reviewing":
        production_status = production.get("status")
        return {"status": 409, "payload": {
            "ok": False, "error": "production batch must be in reviewing state",
            "status": production_status,
            "detail": {"allowed_next": ALLOWED_PRODUCTION_NEXT.get(production_status, [])},
        }}
    if action in ("approved", "rejected"):
        if deleted:
            return {"status": 409, "payload": {"ok": False, "error": "deleted media must be restored before review"}}
        if current not in ("unreviewed", action):
            return {"status": 409, "payload": {"ok": False, "error": "media has already received a different review decision", "review_status": current}}
        media["review_status"] = action
        media["reviewed_at"] = _now_iso()
    elif action == "soft_delete":
        if deleted:
            return {"status": 409, "payload": {"ok": False, "error": "media is already in recycle bin"}}
        media["deleted_at"] = _now_iso()
    else:
        if not deleted:
            return {"status": 409, "payload": {"ok": False, "error": "media is not deleted"}}
        media.pop("deleted_at", None)
        media["restored_at"] = _now_iso()
    batches[bi][key][mi] = media
    return {"status": 200, "payload": {"ok": True, "item": dict(media), "media_id": media_id, "action": action}}


def _ui_session_token(headers):
    """只用于计算 actor_hash；绝不把原始会话 token 写盘或回显。"""
    from http.cookies import SimpleCookie
    from core import review_auth
    raw = ""
    if hasattr(headers, "get"):
        raw = headers.get("Cookie", "") or headers.get("cookie", "")
    try:
        parsed = SimpleCookie()
        parsed.load(str(raw))
        morsel = parsed.get(review_auth.COOKIE_NAME)
        return morsel.value if morsel is not None else ""
    except Exception:
        return ""


def _append_project_media_audit(events):
    """append-only 逐条记账；actor_hash 为 sha256(ui_session_token)。"""
    if not events:
        return
    from core import atomic
    path = os.path.join(store.DATA_DIR, "project_media_audit.jsonl")
    os.makedirs(store.DATA_DIR, exist_ok=True)
    lines = "".join(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n"
                    for event in events)
    atomic.append_text_locked(path, lines)


def h_project_media_action(ctx):
    """跨进程串行化审核/回收操作；保留可恢复和审计语义。"""
    from core import review_auth
    headers = ctx.get("headers") or {}
    if not review_auth.is_ui_session(headers):
        return 403, {"ok": False, "data": {"need_human": True},
                     "error": "human UI confirmation required",
                     "code": "HUMAN_CONFIRMATION_REQUIRED"}
    body = ctx.get("body") or {}
    project_id = str(body.get("project_id") or "").strip()
    batch_id = str(body.get("batch_id") or "").strip()
    media_id = str(body.get("media_id") or "").strip()
    action = body.get("action")
    if not project_id or not batch_id or not media_id:
        return 400, {"ok": False, "error": "project_id, batch_id and media_id are required"}
    if action not in PROJECT_MEDIA_ACTIONS:
        return 400, {"ok": False, "error": "unsupported action"}

    with _PROJECT_MEDIA_LOCK:
        outcome = store.mutate_json(
            "batches.json", [],
            lambda batches: _apply_project_media_action(batches, body),
        )
        if not outcome or outcome["status"] != 200:
            return (outcome or {}).get("status", 500), (outcome or {}).get("payload", {"ok": False, "error": "batch mutation failed"})
        event = {
            "at": _now_iso(), "action": action, "project_id": project_id,
            "batch_id": batch_id, "media_id": media_id,
            "review_status": outcome["payload"]["item"].get("review_status", "unreviewed"),
            "outcome": "success", "reason": "",
            "actor_hash": hashlib.sha256(_ui_session_token(headers).encode("utf-8")).hexdigest(),
        }
        _append_project_media_audit([event])
        return 200, outcome["payload"]


def h_project_media_batch_action(ctx):
    """WebUI-only 批量审核：单事务逐条执行，全成功 200 / 部分 207 / 全失败 409。"""
    from core import review_auth
    headers = ctx.get("headers") or {}
    if not review_auth.is_ui_session(headers) or not check_token(headers):
        return 403, {"ok": False, "data": {"need_human": True},
                     "error": "human UI confirmation required",
                     "code": "HUMAN_CONFIRMATION_REQUIRED"}
    body = ctx.get("body") or {}
    items = body.get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= 100:
        return 400, {"ok": False, "error": "items must be an array of 1..100 entries"}
    reason = body.get("reason", "")
    if reason is None:
        reason = ""
    if not isinstance(reason, str) or len(reason) > 500:
        return 400, {"ok": False, "error": "reason must be a string of at most 500 chars"}
    actor_hash = hashlib.sha256(_ui_session_token(headers).encode("utf-8")).hexdigest()
    normalized = []
    for item in items:
        if not isinstance(item, dict):
            normalized.append({"project_id": "", "batch_id": "", "media_id": "", "action": None})
        else:
            normalized.append({
                "project_id": str(item.get("project_id") or "").strip(),
                "batch_id": str(item.get("batch_id") or "").strip(),
                "media_id": str(item.get("media_id") or "").strip(),
                "action": item.get("action"),
            })
    audit_events = []

    def mutate(batches):
        results = []
        for item in normalized:
            outcome = _apply_project_media_action(batches, item)
            status = outcome["status"]
            payload = outcome["payload"]
            entry = {"media_id": item["media_id"], "status": status}
            if status != 200:
                entry["error"] = payload.get("error", "action failed")
            results.append(entry)
            review_status = (payload["item"].get("review_status", "unreviewed")
                             if status == 200 and isinstance(payload.get("item"), dict)
                             else payload.get("review_status", ""))
            audit_events.append({
                "at": _now_iso(), "action": item["action"],
                "project_id": item["project_id"], "batch_id": item["batch_id"],
                "media_id": item["media_id"], "review_status": review_status,
                "outcome": "success" if status == 200 else "failed",
                "reason": reason, "actor_hash": actor_hash,
            })
        return results

    with _PROJECT_MEDIA_LOCK:
        results = store.mutate_json("batches.json", [], mutate)
    _append_project_media_audit(audit_events)
    succeeded = sum(1 for entry in results if entry["status"] == 200)
    failed = len(results) - succeeded
    ok = failed == 0
    status_code = 200 if failed == 0 else (207 if succeeded > 0 else 409)
    response = {"ok": ok, "results": results, "succeeded": succeeded, "failed": failed}
    if status_code == 409:
        response["error"] = "all batch actions failed"
    return status_code, response


def h_production_check_name(ctx):
    """Validate the private production naming *rule*, never store prompt text."""
    body = ctx.get("body") or {}
    filename = body.get("filename")
    if not isinstance(filename, str) or not filename.strip():
        return 400, {"ok": False, "error": "filename is required"}
    filename = filename.strip()
    pattern = r"^(AMD|A10|CPU)_(img|vid)_[^_]+(_[^_]+){3,5}_s\d{4,}_\d{5}\.(png|jpg|webp|mp4)$"
    valid = re.fullmatch(pattern, filename, flags=re.IGNORECASE) is not None
    return 200, {
        "ok": True, "valid": valid, "filename": filename,
        "rule": "<卡>_<类型>_<角色>_<动作>_<服装>_<场景>_s<SEED>_<序号>.<ext>",
        "reason": "" if valid else "命名不符合生产规则：检查卡型、类型、字段、seed、5 位序号和扩展名",
    }


def h_production_claim(ctx):
    """跨进程安全的生产领取/释放；同一资源只允许一个有效 owner。"""
    body = ctx.get("body") or {}
    action = body.get("action")
    key = str(body.get("key") or "").strip()
    owner = str(body.get("owner") or "").strip()
    if action not in ("claim", "release") or not key or not owner:
        return 400, {"ok": False, "error": "action=claim|release, key and owner are required"}
    now = datetime.now(timezone.utc)

    def mutate(claims):
        if not isinstance(claims, dict):
            claims = {}
        active = {}
        for claim_key, claim in claims.items():
            try:
                expires = datetime.fromisoformat(str(claim.get("expires_at", "")).replace("Z", "+00:00"))
            except (TypeError, ValueError, AttributeError):
                continue
            if expires > now:
                active[claim_key] = claim
        claims.clear()
        claims.update(active)
        if action == "claim":
            try:
                ttl = int(body.get("ttl_seconds", 14400))
            except (TypeError, ValueError):
                return 400, {"ok": False, "error": "ttl_seconds must be an integer"}
            if isinstance(body.get("ttl_seconds", 14400), bool) or ttl < 60 or ttl > 14400:
                return 400, {"ok": False, "error": "ttl_seconds must be between 60 and 14400"}
            existing = claims.get(key)
            if existing:
                if existing.get("owner") == owner:
                    return 200, {"ok": True, "claim": existing, "reused": True}
                return 409, {"ok": False, "error": "claim is held by another owner", "owner": existing.get("owner"), "expires_at": existing.get("expires_at")}
            claim = {"key": key, "owner": owner, "token": uuid.uuid4().hex,
                     "claimed_at": now.isoformat(), "expires_at": (now + timedelta(seconds=ttl)).isoformat()}
            claims[key] = claim
            return 200, {"ok": True, "claim": claim, "reused": False}
        existing = claims.get(key)
        token = str(body.get("claim_token") or "")
        if not existing or existing.get("owner") != owner or not token or not hmac.compare_digest(str(existing.get("token", "")), token):
            return 409, {"ok": False, "error": "claim not found or owner/token mismatch"}
        del claims[key]
        return 200, {"ok": True, "released": key, "done": bool(body.get("done", False))}

    with _PROJECT_MEDIA_LOCK:
        status, payload = store.mutate_json("production_claims.json", {}, mutate)
        if status == 200 and action == "release":
            audit_path = os.path.join(store.DATA_DIR, "production_claim_audit.jsonl")
            os.makedirs(store.DATA_DIR, exist_ok=True)
            event = {"at": _now_iso(), "action": "release", "key": key, "owner": owner, "done": payload["done"]}
            with open(audit_path, "a", encoding="utf-8") as audit:
                from core import atomic
                atomic.append_text_locked(audit_path, json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
        return status, payload


def _production_batch_audit(event):
    from core import atomic
    path = os.path.join(store.DATA_DIR, "production_batch_audit.jsonl")
    atomic.append_text_locked(
        path, json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n"
    )


def h_production_batch_get(ctx):
    query = ctx.get("query") or {}
    batch_id = query.get("batch_id", [""])[0] if isinstance(query.get("batch_id"), list) else query.get("batch_id", "")
    if not batch_id:
        return 400, {"ok": False, "error": "batch_id is required"}
    for batch in store.load_batches():
        if isinstance(batch, dict) and str(batch.get("id") or "") == str(batch_id):
            return 200, {"ok": True, "batch": batch}
    return 404, {"ok": False, "error": "batch not found"}


def _stage_conflict(message, status):
    """跳级迁移 409：detail.allowed_next 给出机读的允许下一步。"""
    return 409, {"ok": False, "error": message, "status": status,
                 "detail": {"allowed_next": ALLOWED_PRODUCTION_NEXT.get(status, [])}}


def h_production_batch(ctx):
    """One batch loop: claimed -> batch_created -> producing -> reviewing -> completed."""
    body = ctx.get("body") or {}
    action = body.get("action")
    project_id = str(body.get("project_id") or "").strip()
    batch_id = str(body.get("batch_id") or "").strip()
    owner = str(body.get("owner") or "").strip()
    if action not in ("create", "start", "record_output", "submit_review", "rework", "finalize"):
        return 400, {"ok": False, "error": "unsupported production batch action"}
    with _PROJECT_MEDIA_LOCK, store.json_transaction_lock("batches.json"), store.json_transaction_lock("production_claims.json"):
        batches = store.load_batches()
        if action == "create":
            if not project_id or not owner:
                return 400, {"ok": False, "error": "project_id and owner are required"}
            if not any(isinstance(p, dict) and str(p.get("id")) == project_id for p in store.load_projects()):
                return 404, {"ok": False, "error": "project not found"}
            claim_key = str(body.get("claim_key") or project_id).strip()
            claims = store._read_json("production_claims.json", {})
            claim = claims.get(claim_key) if isinstance(claims, dict) else None
            token = str(body.get("claim_token") or "")
            try:
                expires = datetime.fromisoformat(str((claim or {}).get("expires_at", "")).replace("Z", "+00:00"))
            except (TypeError, ValueError):
                expires = datetime.min.replace(tzinfo=timezone.utc)
            if not claim or claim.get("owner") != owner or not token or not hmac.compare_digest(str(claim.get("token", "")), token) or expires <= datetime.now(timezone.utc):
                return 409, {"ok": False, "error": "active project claim with matching owner/token is required"}
            name = str(body.get("name") or "").strip()
            if not name:
                return 400, {"ok": False, "error": "batch name is required"}
            batch = {
                "id": "batch-" + uuid.uuid4().hex[:10], "project": project_id,
                "name": name, "created_at": _now_iso(), "media": [],
                "production": {"schema_version": "1.0", "status": "batch_created",
                    "owner": owner, "claim_key": claim_key, "created_at": _now_iso(),
                    "started_at": None, "submitted_at": None, "completed_at": None,
                    "review_round": 0, "last_transition": "create"},
            }
            batches.append(batch)
            store.save_batches(batches)
            _production_batch_audit({"at": _now_iso(), "action": "create", "project_id": project_id, "batch_id": batch["id"], "owner": owner})
            return 201, {"ok": True, "batch": batch}
        if not batch_id:
            return 400, {"ok": False, "error": "batch_id is required"}
        matches = [(i, b) for i, b in enumerate(batches) if isinstance(b, dict) and str(b.get("id") or "") == batch_id]
        if len(matches) != 1:
            return (404 if not matches else 409), {"ok": False, "error": "batch missing or ambiguous"}
        index, batch = matches[0]
        if project_id and str(batch.get("project") or "") != project_id:
            return 404, {"ok": False, "error": "batch not found in project"}
        production = batch.get("production")
        if not isinstance(production, dict) or production.get("schema_version") != "1.0":
            return 409, {"ok": False, "error": "batch has no supported production manifest"}
        if not owner or production.get("owner") != owner:
            return 403, {"ok": False, "error": "matching batch owner is required"}
        status = production.get("status")
        media_key = _media_key(batch)
        media = batch.get(media_key) if isinstance(batch.get(media_key), list) else []
        if action == "start":
            if status != "batch_created":
                return _stage_conflict("only batch_created can start production", status)
            production["status"] = "producing"
            production["started_at"] = _now_iso()
        elif action == "record_output":
            if status != "producing":
                return _stage_conflict("outputs can only be recorded while producing", status)
            output = body.get("output")
            if not isinstance(output, dict):
                return 400, {"ok": False, "error": "output object is required"}
            locator = str(output.get("url") or output.get("path") or output.get("src") or "").strip()
            if not locator:
                return 400, {"ok": False, "error": "output url/path/src is required"}
            item = dict(output)
            item.setdefault("media_id", "out-" + uuid.uuid4().hex[:12])
            item.setdefault("name", os.path.basename(locator.split("?", 1)[0]))
            item.setdefault("review_status", "unreviewed")
            if any(isinstance(existing, dict) and str(existing.get("media_id")) == str(item["media_id"]) for existing in media):
                return 409, {"ok": False, "error": "duplicate output media_id"}
            media.append(item)
            batch[media_key] = media
        elif action == "submit_review":
            if status != "producing":
                return _stage_conflict("only producing batches can be submitted for review", status)
            if not media:
                return 409, {"ok": False, "error": "cannot submit an empty batch"}
            production["status"] = "reviewing"
            production["submitted_at"] = _now_iso()
            production["review_round"] = int(production.get("review_round") or 0) + 1
        elif action == "rework":
            if status != "reviewing":
                return _stage_conflict("only reviewing batches can return to production", status)
            decisions = [m.get("review_status", "unreviewed") for m in media if isinstance(m, dict) and not m.get("deleted_at")]
            if not decisions or "rejected" not in decisions or "unreviewed" in decisions:
                return 409, {"ok": False, "error": "rework requires rejected outputs and no unreviewed outputs", "review_statuses": decisions}
            production["status"] = "producing"
            production["last_rework_at"] = _now_iso()
            for item in media:
                if isinstance(item, dict) and not item.get("deleted_at") and item.get("review_status") == "rejected":
                    item.setdefault("review_history", []).append({"decision": "rejected", "at": item.get("reviewed_at")})
                    item["review_status"] = "unreviewed"
                    item.pop("reviewed_at", None)
        elif action == "finalize":
            if status != "reviewing":
                return _stage_conflict("only reviewing batches can be finalized", status)
            decisions = [m.get("review_status", "unreviewed") for m in media if isinstance(m, dict) and not m.get("deleted_at")]
            if not decisions or any(value != "approved" for value in decisions):
                return 409, {"ok": False, "error": "all active outputs must be approved before finalization", "review_statuses": decisions}
            production["status"] = "completed"
            production["completed_at"] = _now_iso()
        production["last_transition"] = action
        batch["production"] = production
        batches[index] = batch
        store.save_batches(batches)
        if action == "finalize":
            claims = store._read_json("production_claims.json", {})
            claim_key = production.get("claim_key")
            held = claims.get(claim_key) if isinstance(claims, dict) else None
            if held and held.get("owner") == production.get("owner"):
                del claims[claim_key]
                store._write_json("production_claims.json", claims)
                _production_batch_audit({"at": _now_iso(), "action": "claim_auto_release", "key": claim_key, "owner": production.get("owner"), "done": True})
        _production_batch_audit({"at": _now_iso(), "action": action, "project_id": batch.get("project"), "batch_id": batch_id, "owner": production.get("owner"), "status": production.get("status")})
        return 200, {"ok": True, "batch": batch}

def h_experience(ctx):
    """GET /api/experience → {items:[EB卡...]}"""
    return 200, {"items": store.load_experience()}


def h_experience_search(ctx):
    """GET /api/experience/search?q=<词> → {items:[EB卡...]}"""
    query = ctx.get("query") or {}
    q = query.get("q", [""])[0] if isinstance(query.get("q"), list) else query.get("q", "")
    return 200, {"items": store.search_experience(q)}


def h_capability_packages(ctx):
    from core import creative_capability_packages as packages
    return 200, packages.list_packages()


def h_capability_package(ctx):
    from core import creative_capability_packages as packages
    query = ctx.get("query") or {}
    def one(name):
        value = query.get(name) if isinstance(query, dict) else None
        return value[0] if isinstance(value, list) and value else (None if isinstance(value, list) else value)
    package_id, version = one("package_id"), one("version")
    try:
        return 200, packages.get_package(package_id, version)
    except (ValueError, FileNotFoundError):
        return 404, {"ok": False, "status": "NOT_FOUND", "error": "capability package not found"}
    except Exception as exc:
        return 503, {"ok": False, "status": "UNKNOWN", "error": "capability package verification unavailable", "detail": type(exc).__name__}


def h_recipes(ctx):
    """GET /api/recipes → product defaults merged with current user recipes."""
    from core import public_defaults
    return 200, public_defaults.list_recipes()


def h_public_workflow_templates(ctx):
    from core import public_defaults
    return 200, public_defaults.list_workflow_templates()


def h_public_workflow_template(ctx):
    from core import public_defaults
    query = ctx.get("query") or {}
    recipe_id = query.get("recipe_id") if isinstance(query, dict) else None
    if isinstance(recipe_id, list):
        recipe_id = recipe_id[0] if recipe_id else None
    return 200, public_defaults.get_workflow_template(recipe_id)


def h_workflows(ctx):
    """GET /api/workflows → {items:[{id,name,phase_count}]}"""
    items = [
        {"id": wf.get("id", ""), "name": wf.get("name", ""), "phase_count": len(wf.get("phases", []))}
        for wf in store.load_workflows() if isinstance(wf, dict)
    ]
    return 200, {"items": items}


def h_workflow_get(ctx):
    """GET /api/workflow/<id> → {id,name,phases:[六字段...]}"""
    wf_id = ctx.get("path_params", {}).get("id", "")
    wf = store.get_workflow(wf_id)
    if wf is None:
        return 404, {"error": "workflow not found", "id": wf_id}
    return 200, {
        "id": wf.get("id", ""),
        "name": wf.get("name", ""),
        "phases": wf.get("phases", []),
    }


# M4 修复：旧版 h_flywheel_consume / h_flywheel_rates（直接调 _flywheel.*）已删除。
# 两 op 统一走下方 _wizard_dispatch 版本，与 CLI / MCP 三入口同源（统合律），
# 避免同名函数覆盖造成死代码与路由重复。


def h_config_get(ctx):
    """GET /api/config → 脱敏配置（token 显示 ***）。"""
    cfg = store.load_config()
    masked = dict(cfg)
    masked["token"] = "***"
    return 200, masked


def h_config_post(ctx):
    """POST /api/config 部分字段 → {ok:true,updated:[...]}。需 token。"""
    body = ctx.get("body") or {}
    if not isinstance(body, dict):
        return 400, {"error": "body must be object"}
    ok, updated = store.save_config_partial(body)
    return 200, {"ok": ok, "updated": updated}


def h_agent_conformance_spec(ctx):
    from core import conformance
    return 200, conformance.get_spec()


def h_agent_tools_manifest(ctx):
    from core import conformance
    return 200, conformance.get_agent_tools_manifest()


def h_methodology(ctx):
    from core import methodology
    return 200, methodology.list_methods()


def h_matrix_status(ctx):
    from core import matrix_provider
    return 200, matrix_provider.snapshot()


def h_matrix_query(ctx):
    from core import matrix_provider
    query = ctx.get("query") or {}
    def one(name):
        value = query.get(name) if isinstance(query, dict) else None
        return value[0] if isinstance(value, list) and value else (None if isinstance(value, list) else value)
    return 200, matrix_provider.query(
        gpu_id=one("gpu_id"), precision_tier=one("precision_tier"),
        task_type=one("task_type"), quality_tier=one("quality_tier"),
    )


def h_leaderboard_list(ctx):
    from core import leaderboard
    query = ctx.get("query") or {}
    task_type = query.get("task_type") if isinstance(query, dict) else None
    if isinstance(task_type, list):
        task_type = task_type[0] if task_type else None
    return 503, leaderboard.list_rankings(task_type)


def h_leaderboard_submit(ctx):
    from core import leaderboard
    result = leaderboard.submit(ctx.get("body") or {})
    return (202 if result.get("ok") else 400), result


def h_data_update_status(ctx):
    from core import data_updates
    return 200, data_updates.status()


def h_data_update_check(ctx):
    from core import data_updates
    result = data_updates.check_for_updates()
    return (200 if result.get("ok") else 503), result


def h_data_update_settings(ctx):
    from core import data_updates
    body = ctx.get("body") or {}
    try:
        settings = data_updates.save_settings(
            auto_update=body.get("auto_update"),
            sources=body.get("sources"),
            notice_dismissed=body.get("notice_dismissed"),
        )
        return 200, {"ok": True, "settings": settings, "status": data_updates.status()}
    except (ValueError, data_updates.UpdateError) as exc:
        return 400, {"ok": False, "error": str(exc)}


def h_data_update_rollback(ctx):
    from core import data_updates
    result = data_updates.rollback()
    return (200 if result.get("ok") else 409), result


def h_agent_spec(ctx):
    """GET /api/agent_spec → 完整 manifest（与 MCP/CLI 同源，统合律）。

    从 dispatch("agent.manifest") 取 core/manifest.build_manifest 的单一真源，
    不再手写简化版。保留 entry/goal/anchors/phases 四字段兼容既有测试。
    """
    r = _wizard_dispatch("agent.manifest", {})
    if not (isinstance(r, dict) and r.get("ok")):
        return 503, {"error": "agent.manifest unavailable: %s" % r.get("error", "")}
    spec = dict(r.get("data") or {})
    spec.setdefault("entry", "python run.py")
    return 200, spec


def _wizard_dispatch(cmd, args, _caller="agent"):
    """统一走 core.handlers.dispatch（CLI/MCP/HTTP 共用的唯一逻辑入口，统合律）。"""
    try:
        from core import handlers
        return handlers.dispatch(cmd, args, _caller=_caller)
    except Exception as exc:
        return {"ok": False, "data": None,
                "error": "wizard handler unavailable (%s)" % type(exc).__name__}


def h_product_entry(ctx):
    """GET /api/product/entry → 零技术客户的大白话启动面板数据。"""
    r = _wizard_dispatch("product.entry", {})
    return (200 if r.get("ok") else 503), r


def h_wizard_status(ctx):
    """GET /api/wizard/status → 当前步+各步状态。"""
    r = _wizard_dispatch("wizard.status", {})
    return (200 if r.get("ok") else 503), r


def h_wizard_next(ctx):
    """POST /api/wizard/next → 跑当前步行为尺→绿则推进。"""
    body = ctx.get("body", {})
    if not isinstance(body, dict):
        return 400, {"ok": False, "error": "request body must be an object"}
    if "readback" in body or "evidence" in body:
        return 400, {"ok": False, "error": "client-supplied completion evidence is not accepted"}
    r = _wizard_dispatch("wizard.next", {"n": body.get("n")})
    if r.get("ok"):
        return 200, r
    status = ((r.get("data") or {}).get("status")
              if isinstance(r.get("data"), dict) else None)
    return (409 if status in ("FAIL", "UNKNOWN") else 422), r


def h_wizard_reset(ctx):
    """POST /api/wizard/reset → 重置状态机（留备份）。"""
    r = _wizard_dispatch("wizard.reset", {})
    return (200 if r.get("ok") else 503), r


def h_adapters(ctx):
    """GET /api/adapters → adapter 注册表与就绪态。"""
    r = _wizard_dispatch("adapter.list", {})
    return (200 if r.get("ok") else 503), r


def h_platform_sessions(ctx):
    from core import platform_sessions
    return 200, {"items": platform_sessions.list_platforms()}


def h_modelscope_api_token(ctx):
    """验证成功后才加密保存；Token 不回显、不写日志。"""
    body = ctx.get("body", {}) or {}
    token = body.get("token")
    if not isinstance(token, str) or not token.strip() or len(token) > 8192:
        return 422, {"ok": False, "error": "ModelScope API Token 为空或长度无效"}
    try:
        from core.session_vault import EncryptedSessionVault
        vault = EncryptedSessionVault()
        vault.validate_configuration()
        from core.modelscope_api import ModelScopeClient
        result = ModelScopeClient(token=token.strip()).whoami()
        if result.get("status") != "FRESH":
            return 422, {"ok": False, "status": result.get("status", "UNKNOWN"),
                         "error": result.get("error", "无法验证 ModelScope API Token")}
        vault.save_api_token(token)
        return 200, {"ok": True, "status": "FRESH",
                     "user": result.get("user", {}),
                     "message": "Token 已验证并加密保存"}
    except Exception as exc:
        return 503, {"ok": False, "status": "UNKNOWN",
                     "error": "Token 保存失败（%s）" % type(exc).__name__}


def h_modelscope_api_token_delete(ctx):
    try:
        from core.session_vault import EncryptedSessionVault
        deleted = EncryptedSessionVault().delete_api_token()
        return 200, {"ok": True, "deleted": deleted}
    except Exception as exc:
        return 503, {"ok": False, "error": "Token 删除失败（%s）" % type(exc).__name__}


def h_modelscope_hardware(ctx):
    """只读列出魔搭当前账号可用的 Studio 硬件档位；不创建、不启动、不扣费。"""
    try:
        from core.session_vault import EncryptedSessionVault
        token = EncryptedSessionVault().load_api_token()
        from core.modelscope_api import ModelScopeClient
        result = ModelScopeClient(token=token).list_studio_hardware(sdk_type="gradio")
        return (200 if result.get("status") == "FRESH" else 503), result
    except Exception as exc:
        return 503, {"status": "UNKNOWN", "items": [],
                     "error": "ModelScope 硬件读取失败（%s）" % type(exc).__name__}


def h_platform_session_status(ctx):
    from core import platform_sessions
    platform = ctx.get("path_params", {}).get("id", "")
    result = platform_sessions.probe_session(platform)
    return 200, {"ok": result["ok"], "platform": platform,
                 "status": result["status"], "error": result.get("error", ""),
                 "checked_at": result.get("checked_at")}




def h_cookie_status(ctx):
    r = _wizard_dispatch("cookie.status", {})
    return (200 if r.get("ok") else 503), r


def h_cookie_probe(ctx):
    r = _wizard_dispatch("cookie.probe", {})
    return (200 if r.get("ok") else 503), r


def h_sched_status(ctx):
    r = _wizard_dispatch("sched.status", {})
    return (200 if r.get("ok") else 503), r


def h_sched_tick(ctx):
    r = _wizard_dispatch("sched.tick", {"now": ctx.get("body", {}).get("now")})
    return (200 if r.get("ok") else 422), r


def h_doctor(ctx):
    r = _wizard_dispatch("doctor.diagnose", {"symptom": ctx.get("body", {}).get("symptom", "")})
    return (200 if r.get("ok") else 422), r


def h_flywheel_rates(ctx):
    r = _wizard_dispatch("flywheel.rates", {})
    return (200 if r.get("ok") else 503), r


def h_flywheel_consume(ctx):
    """M4 修复：平铺事件与 {"event":{...}} 包装都接受；只有 dict 才当 event 取用。"""
    body = ctx.get("body", {}) or {}
    ev = body.get("event")
    event = ev if isinstance(ev, dict) else body
    r = _wizard_dispatch("flywheel.consume", {"event": event})
    return (200 if r.get("ok") else 422), r


def h_op(ctx):
    """POST /api/op → 调 core.handlers.dispatch(cmd, args)。

    body: {"cmd": "<op 名>", "args": {...}}；输入错误使用统一业务 envelope。
    """
    body = ctx.get("body", {})
    if not isinstance(body, dict):
        return 400, {"ok": False, "data": {}, "error": "request body must be an object"}
    cmd = body.get("cmd")
    if not isinstance(cmd, str) or not cmd.strip():
        return 400, {"ok": False, "data": {}, "error": "missing cmd"}
    args = body.get("args", {})
    if not isinstance(args, dict):
        return 400, {"ok": False, "data": {}, "error": "args must be an object"}
    from core.permissions import human_confirmation_error, requires_human_confirmation
    caller = "agent"
    if requires_human_confirmation(cmd.strip(), args):
        from core import review_auth
        if not review_auth.is_ui_session(ctx.get("headers") or {}):
            return 403, {"ok": False, "data": human_confirmation_error(cmd.strip()),
                         "error": "human UI confirmation required",
                         "code": "HUMAN_CONFIRMATION_REQUIRED"}
        caller = "webui"
    r = _wizard_dispatch(cmd.strip(), args, _caller=caller)
    if (not isinstance(r, dict) or not isinstance(r.get("ok"), bool)
            or "data" not in r or not isinstance(r.get("error"), str)):
        return 500, {"ok": False, "data": {}, "error": "dispatch returned an invalid result envelope"}
    # 仅 E_CONFLICT_VERSION 精确映射 409；其余 ok:false 保持既有 422 语义。
    if (not r["ok"] and isinstance(r.get("data"), dict)
            and r["data"].get("code") == "E_CONFLICT_VERSION"):
        return 409, r
    return (200 if r["ok"] else 422), r


# ---------------- 分发 ----------------

def find_route(method, path):
    """返回 (handler_name, path_params) 或 (None, {})。"""
    for m, pattern, handler in ROUTES:
        if m != method:
            continue
        match = re.match(pattern, path)
        if match:
            params = {}
            if "workflow/" in pattern:
                import urllib.parse
                params["id"] = urllib.parse.unquote(path.rsplit("/", 1)[-1])
            elif match.groups():
                params["id"] = match.group(1)
            return handler, params
    return None, {}


def dispatch(method, path, query, headers, raw_body):
    """HTTP 层调用：解析 body、鉴权、找 handler、执行，统一返 (status, payload)。

    写操作（POST）在此统一校验 X-Forge-Token；未带/错误 → 401。
    """
    body = {}
    if raw_body:
        try:
            decoded = raw_body.decode("utf-8") if isinstance(raw_body, bytes) else raw_body
        except UnicodeDecodeError:
            return 400, {"error": {"code": "INVALID_JSON", "message": "request body must be UTF-8 JSON"}}
        if decoded.strip():
            try:
                body = json.loads(decoded)
            except ValueError:
                return 400, {"error": {"code": "INVALID_JSON", "message": "request body is not valid JSON"}}
            if not isinstance(body, dict):
                return 400, {"error": {"code": "INVALID_BODY", "message": "request body must be a JSON object"}}
    if method == "POST" and not check_token(headers):
        return 401, {"error": "invalid or missing X-Forge-Token"}
    handler_name, path_params = find_route(method, path)
    if handler_name is None:
        return 404, {"error": "no route", "method": method, "path": path}
    handler = globals().get(handler_name)
    if handler is None:
        return 500, {"error": "handler missing: %s" % handler_name}
    ctx = {"body": body, "query": query, "headers": headers, "path_params": path_params}
    try:
        return handler(ctx)
    except Exception:
        # Never reflect exception text to an HTTP client: it may contain credentials,
        # filesystem paths, request data, or upstream response fragments.
        return 500, {"error": "internal server error"}
