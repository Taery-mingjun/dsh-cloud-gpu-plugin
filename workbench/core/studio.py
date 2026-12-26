# -*- coding: utf-8 -*-
"""云GPU开发工作台 · 功能层 ops 实现（全链路 16 个真机制 op，零第三方依赖）。

本模块是 core/handlers.py 之外的功能实现层：handlers 只做「cmd → 调这里」的薄转发，
CLI / MCP / HTTP 三处仍然只走 core.handlers.dispatch 一个入口（统合律）。

分区：
  A. 模型矩阵      model.matrix_query / model.select       真源 core/manifest.py extensions
  B. 平台驱动      provider.list / provider.health         真源 core/providers.py
  C. 账号与开卡    register / collect_points / open_card / deploy / stop_card
                   register 人工闸；其余走 core/amd_api.py（真实平台客户端）
                   与 core/deploy.py（真实 SSH 部署）；配置来自 data/config.json
  D. 出图出片      generate_image / generate_video / adjust  走 core/comfy.py（ComfyUI HTTP API）
  E. 审片          review.precheck / review_gate            状态落 data/studio_state.json
  F. 画布          canvas.nodes / canvas.edit               状态落 data/studio_state.json

判据纪律（与全仓一致）：
  - 外部服务不可达/无凭据 → ok=False + 状态 UNKNOWN，不假绿；错误文本不含凭据。
  - 人工闸（register / review_gate）不要 readback/decision 时返回 need_human=True 的结构化响应。
  - 状态文件只写 data/（store.DATA_DIR，测试可重定向），绝不写 userdata/。
  - 幂等：带 idem/request_id 的写操作在同 key 下返回同一结果，不重复副作用。
"""
import hashlib
import json
import math
import os
import struct
import threading
import time
import uuid

try:
    from core import store as _store_mod
except Exception:  # core/ 直接入 sys.path
    import store as _store_mod

STATE_FILE = "studio_state.json"
_EMPTY_STATE = {
    "register": {}, "card": {}, "items": [],
    "canvas": {"nodes": [], "edges": []}, "idem": {},
    "model_selection": {}, "deployment": {},
}
STAGES = ("unreviewed", "approved", "rejected", "asset")

# Serialize stateful operations across the full read-modify-write transaction within this process.
# Cross-process writers still require an OS/file lock or single-writer deployment.
_STATE_LOCK = threading.RLock()
_STATEFUL_OPS = frozenset((
    "register", "model.select", "open_card", "deploy", "stop_card",
    "generate_image", "generate_video", "adjust", "review_gate", "canvas.edit",
))


# ---------------- 基础工具 ----------------

def _ok(data):
    return {"ok": True, "data": data, "error": ""}


def _err(msg, data=None):
    return {"ok": False, "data": {} if data is None else data, "error": str(msg)}


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _state():
    """读 studio 运行态；缺省返回空结构（含深拷贝语义）。"""
    file = os.path.join(_store_mod.DATA_DIR, STATE_FILE)
    try:
        with open(file, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            for k, v in _EMPTY_STATE.items():
                data.setdefault(k, json.loads(json.dumps(v)))
            return data
    except (OSError, ValueError, UnicodeDecodeError):
        pass
    return json.loads(json.dumps(_EMPTY_STATE))


def _save(state):
    file = os.path.join(_store_mod.DATA_DIR, STATE_FILE)
    from core import atomic
    atomic.atomic_write_json(file, state)


def _cfg():
    return _store_mod.load_config()


def _manifest_module():
    try:
        from core import manifest as M
    except Exception:
        import manifest as M
    return M


def _matrix():
    """返回外部矩阵 Provider 元数据；基础软件不携带私有矩阵数据。"""
    from core import matrix_provider
    return matrix_provider.snapshot()


def _new_id(prefix):
    return "%s-%s" % (prefix, uuid.uuid4().hex[:8])


# ---------------- A. 模型矩阵 ----------------

_REQUIRED_TEMPLATE_FIELDS = (
    "model", "lora", "steps", "cfg", "sampler", "scheduler", "size", "perf", "gpu_requirement",
)


def op_model_matrix_query(args):
    """model.matrix_query：从独立 Provider 查询 GPU × precision 最优矩阵。"""
    from core import matrix_provider
    args = args if isinstance(args, dict) else {}
    gpu_id = args.get("gpu_id") or args.get("card_key")
    precision_tier = args.get("precision_tier") or args.get("precision")
    result = matrix_provider.query(gpu_id=gpu_id, precision_tier=precision_tier)
    if not result.get("ok"):
        return _err(
            result.get("error") or "matrix provider unavailable",
            {
                "status": result.get("status", "UNKNOWN"),
                "provider_id": result.get("provider_id", "unconfigured"),
                "gpu_id": gpu_id,
                "precision_tier": precision_tier,
                "items": result.get("items", []),
            },
        )
    return _ok({
        "status": result.get("status", "READY"),
        "provider_id": result.get("provider_id", "external"),
        "gpu_id": gpu_id,
        "precision_tier": precision_tier,
        "data": result.get("data", result.get("items", [])),
        "evidence_grade": result.get("evidence_grade", "UNKNOWN"),
    })


def op_model_select(args):
    """model.select：选取外部 Provider 对应 GPU×精细度的单一最优已验证模板。"""
    from core import matrix_provider
    args = args if isinstance(args, dict) else {}
    gpu_id = args.get("gpu_id") or args.get("card_key")
    precision_tier = args.get("precision_tier") or args.get("precision")
    if not isinstance(gpu_id, str) or not gpu_id.strip():
        return _err("gpu_id 必填", {"status": "UNKNOWN"})
    if not isinstance(precision_tier, str) or not precision_tier.strip():
        return _err("precision_tier 必填", {"status": "UNKNOWN", "gpu_id": gpu_id})
    gpu_id = gpu_id.strip()
    precision_tier = precision_tier.strip()
    result = matrix_provider.select(gpu_id, precision_tier)
    if not result.get("ok"):
        return _err(
            result.get("error") or "no verified matrix entry",
            {
                "status": result.get("status", "UNKNOWN"),
                "gpu_id": gpu_id,
                "precision_tier": precision_tier,
                "provider_id": result.get("provider_id", "unconfigured"),
            },
        )
    tpl = result.get("template")
    if not isinstance(tpl, dict):
        return _err("matrix provider returned invalid template", {"status": "UNKNOWN"})
    missing = [field for field in _REQUIRED_TEMPLATE_FIELDS if field not in tpl]
    unknown = [field for field in _REQUIRED_TEMPLATE_FIELDS if str(tpl.get(field, "UNKNOWN")) == "UNKNOWN"]
    if tpl.get("verified") is not True or missing or unknown:
        return _err(
            "matrix entry is not verified or has incomplete fields",
            {
                "status": "UNKNOWN",
                "gpu_id": gpu_id,
                "precision_tier": precision_tier,
                "verified": False,
                "missing_fields": missing,
                "unknown_fields": unknown,
            },
        )
    provider_id = result.get("provider_id", "external")
    matrix_version = result.get("matrix_version", "")
    digest = matrix_provider.template_hash(tpl)
    state = _state()
    previous = state.get("model_selection") or {}
    previous_identity = (
        previous.get("gpu_id") or previous.get("card_key"),
        previous.get("precision_tier"),
        previous.get("provider_id"),
        previous.get("matrix_version"),
        previous.get("template_hash"),
    )
    selected_identity = (gpu_id, precision_tier, provider_id, matrix_version, digest)
    state["model_selection"] = {
        "gpu_id": gpu_id,
        "card_key": gpu_id,  # legacy read compatibility
        "precision_tier": precision_tier,
        "provider_id": provider_id,
        "matrix_version": matrix_version,
        "template_hash": digest,
        "evidence_grade": result.get("evidence_grade", tpl.get("evidence_grade", "UNKNOWN")),
        "verified": True,
        "selected_at": _now(),
    }
    if previous_identity != selected_identity:
        # GPU、精细度、Provider 或模板版本变化后，旧部署结果不可复用。
        state["deployment"] = {}
    try:
        _save(state)
    except Exception as exc:
        return _err(
            "模型模板已验证，但选择状态写回失败（%s）" % type(exc).__name__,
            {"status": "UNKNOWN", "gpu_id": gpu_id, "precision_tier": precision_tier},
        )
    return _ok({
        "status": "READY",
        "gpu_id": gpu_id,
        "card_key": gpu_id,
        "precision_tier": precision_tier,
        "provider_id": provider_id,
        "matrix_version": matrix_version,
        "template_hash": digest,
        "template": tpl,
        "verified": True,
    })


# ---------------- B. 平台驱动 ----------------

def op_provider_list(args):
    try:
        from core import providers as P
    except Exception:
        import providers as P
    rows = P.list_platforms()
    return _ok({"platforms": rows, "count": len(rows),
                "verified": all(bool(r.get("verified")) for r in rows) if rows else False})


def op_provider_health(args):
    platform = args.get("platform")
    if not isinstance(platform, str) or not platform.strip():
        return _err("platform 必填", {"platforms": _platform_names()})
    platform = platform.strip()
    try:
        from core import providers as P
    except Exception:
        import providers as P
    row = P.describe_platform(platform)
    if row is None:
        return _err("未知平台: %s（可选: %s）" % (platform, ", ".join(_platform_names())),
                    {"status": "UNKNOWN", "platform": platform})
    res = P.health(platform)
    data = {
        "platform": platform,
        "status": (res.get("data") or {}).get("status", "UNKNOWN"),
        "ok": bool(res.get("ok")),
        "verified": bool((res.get("evidence") or {}).get("verified", False)),
        "reason": (res.get("evidence") or {}).get("reason", ""),
        "capabilities": row.get("capabilities", {}),
        "billing_model": row.get("billing_model", "unknown"),
        "evidence": res.get("evidence", {}),
    }
    if not res.get("ok"):
        return _err(res.get("error", "平台未就绪"), data)
    return _ok(data)


def _platform_names():
    try:
        from core import providers as P
    except Exception:
        import providers as P
    return sorted(P.DRIVERS.keys())


# ---------------- C. 账号与开卡 ----------------

def op_register(args):
    """register：人工注册闸。无 readback → need_human=True；有 readback → 落注册回执。"""
    cfg = _cfg()
    invite = args.get("invite_url") or cfg.get("invite_url", "")
    if not isinstance(invite, str) or not invite.startswith(("http://", "https://")):
        return _err("invite_url 不是合法 http(s) 链接", {"invite_url": invite})
    readback = args.get("readback")
    if not isinstance(readback, str) or not readback.strip():
        return _err(
            "need_human: 注册需本人在浏览器完成（打开 invite_url → 注册账号/过滑块 → 回填 readback）",
            {"need_human": True, "op": "register", "invite_url": invite,
             "on_human_done": "register(readback='注册完成', account='A')"})
    st = _state()
    account = str(args.get("account") or st.get("register", {}).get("account") or "A")
    st["register"] = {"registered": True, "account": account, "invite_url": invite,
                      "readback": readback.strip(), "ts": _now()}
    _save(st)
    return _ok({"registered": True, "account": account, "readback": readback.strip(),
                "invite_url": invite, "ts": st["register"]["ts"]})


def _client_has_credentials(client):
    """判断 AMDClient 是否拿到登录态；优先用显式接口，退化读构造状态。"""
    has = getattr(client, "has_credentials", None)
    if callable(has):
        return bool(has())
    return getattr(client, "_config_status", "ok") not in (
        "not_configured", "session_error", "cookie_error")


def _amd_client(args):
    """构造 AMD API 客户端；工作台不捕获、不保存浏览器 Cookie/会话。

    为兼容既有本地部署，只读取用户在工作台之外预先配置的 amd_cookie_file；
    不创建、不更新、不回写该文件。没有外部认证配置时明确返回 UNKNOWN。
    """
    try:
        from core import amd_api as A
    except Exception as exc:
        return None, _err("amd_api 模块未就绪（%s）" % type(exc).__name__)
    cfg = _cfg()
    base = args.get("base_url") or cfg.get("amd_base_url") or A.DEFAULT_BASE
    cookie_file = args.get("cookie_file") or cfg.get("amd_cookie_file") or None
    try:
        client = A.AMDClient(base_url=base, cookie_file=cookie_file)
    except Exception as exc:
        return None, _err("AMDClient 构造失败（%s）" % type(exc).__name__)
    if not _client_has_credentials(client):
        return None, _err(
            "AMD API 授权未配置：工作台不会捕获或保存浏览器会话。"
            "如继续使用旧版本地部署，请由用户在工作台之外自行配置既有认证文件；"
            "否则该平台 API 能力保持 UNKNOWN。",
            {"status": "not_configured", "platform": "amd"})
    return client, None

def op_collect_points(args):
    """只读取积分余额与活动清单；不代用户参加活动、领取或兑换。"""
    client, err = _amd_client(args)
    if err:
        return err
    if not hasattr(client, "collect_points"):
        return _err("amd_api.AMDClient 缺少 collect_points")
    res = client.collect_points()
    data = res.get("data") or {}
    points = data.get("points")
    if points is None:
        points = data.get("points_balance")
    if isinstance(points, str):
        try:
            points = float(points.strip())
        except ValueError:
            points = None

    try:
        valid_points = (
            isinstance(points, (int, float))
            and not isinstance(points, bool)
            and math.isfinite(float(points))
            and points >= 0
        )
    except (OverflowError, TypeError, ValueError):
        valid_points = False
    out = {
        "points": points if valid_points else None,
        "status": data.get("status") or ("ok" if res.get("ok") else "UNKNOWN"),
        "evidence": res.get("evidence", {}),
    }
    for k in ("summary", "voucher", "activities", "points_records", "voucher_records"):
        if k in data:
            out[k] = data[k]
    # Expose only the profile-complete boolean, never the raw user record.
    userinfo = data.get("user") or data.get("userinfo")
    if isinstance(userinfo, dict):
        stack = [userinfo]
        while stack:
            node = stack.pop()
            if isinstance(node, dict):
                for key in ("IsProfileComplete", "isProfileComplete", "profile_complete"):
                    if isinstance(node.get(key), bool):
                        out["userinfo"] = {"IsProfileComplete": node[key]}
                        stack = []
                        break
                else:
                    stack.extend(value for value in node.values() if isinstance(value, (dict, list)))
            elif isinstance(node, list):
                stack.extend(value for value in node if isinstance(value, (dict, list)))

    # Partial reads remain visibly partial; retain any usable balance instead of discarding it.
    if not res.get("ok"):
        return _err(res.get("error", "collect_points 读取不完整"), out)
    if not valid_points:
        out["status"] = "UNKNOWN"
        return _err("积分读取未返回有效的非负数值余额", out)
    return _ok(out)


def op_open_card(args):
    platform = str(args.get("platform") or "amd")
    if platform == "amd":
        client, err = _amd_client(args)
        if err:
            return err
        idem = args.get("idem") or args.get("request_id") or ""

        # H3 修复：先查已有卡状态，防重复开卡（重复 POST = 重复扣费）。
        st0 = _state()
        card = st0.get("card") or {}
        if card.get("platform") == "amd" and card.get("status") == "OPENED" and card.get("endpoint"):
            # 已开成：同 idem 或未指定新 idem 时直接返回既有端点，不再 POST。
            return _ok({"platform": "amd", "endpoint": card["endpoint"],
                        "status": "OPENED", "idempotent_hit": True,
                        "open_data": card.get("open_data"), "ts": card.get("ts")})

        def _refresh_endpoint():
            """重查一次 card_status，拿到端点就升级 PENDING→OPENED。"""
            log = client.card_status() if hasattr(client, "card_status") else {"ok": False}
            ep = None
            if log.get("ok") and hasattr(client, "parse_ssh_endpoint"):
                ep = client.parse_ssh_endpoint(log.get("data") or {})
            return ep, log

        if card.get("platform") == "amd" and card.get("status") == "PENDING":
            # PENDING 重试：只重查状态，绝不重复 POST。
            ep, log = _refresh_endpoint()
            if ep:
                card.update({"status": "OPENED", "endpoint": ep, "ts": _now(),
                             "idem": idem or card.get("idem")})
                _save(st0)
                return _ok({"platform": "amd", "endpoint": ep, "status": "OPENED",
                            "resumed_from": "PENDING", "open_data": card.get("open_data"),
                            "evidence": log.get("evidence", {})})
            return _err("开卡仍在处理中（端点未就绪），已重查状态未重复提交",
                        {"status": "PENDING", "action_received_by_platform": True,
                         "need_poll": True, "idem": card.get("idem"),
                         "status_data": (log.get("data") or {})})

        cfg = _cfg()
        try:
            template_id = int(args.get("template_id") or cfg.get("amd_template_id") or 1196)
        except (TypeError, ValueError):
            return _err("template_id 必须为整数")
        resource = args.get("resource_template") or cfg.get("amd_resource_template") or "resource-16c55g1u"
        res = client.open_card(template_id=template_id, resource_template=resource)
        if not res.get("ok"):
            return _err(res.get("error", "open_card 失败"),
                        {"status": (res.get("data") or {}).get("status", "UNKNOWN"),
                         "evidence": res.get("evidence", {})})
        # 开卡请求已被平台受理：立即落 PENDING 账，防止任何后续重试重复 POST。
        ep, log = _refresh_endpoint()
        st = _state()
        if ep:
            st["card"] = {"platform": "amd", "status": "OPENED", "endpoint": ep,
                          "open_data": res.get("data"), "idem": idem, "ts": _now()}
            _save(st)
            return _ok({"platform": "amd", "endpoint": ep, "status": "OPENED",
                        "open_data": res.get("data"), "evidence": res.get("evidence", {})})
        # 端点未就绪：落 PENDING 并明确告诉调用方"平台已受理，勿重试 POST"。
        st["card"] = {"platform": "amd", "status": "PENDING", "endpoint": None,
                      "open_data": res.get("data"), "idem": idem, "ts": _now()}
        _save(st)
        return _err("开卡请求已受理，SSH 端点尚未就绪（勿重复提交，重调本 op 只重查状态）",
                    {"status": "PENDING", "platform": "amd",
                     "action_received_by_platform": True, "need_poll": True,
                     "idem": idem, "open_data": res.get("data"),
                     "status_data": (log.get("data") or {}),
                     "evidence": res.get("evidence", {})})

    try:
        from core import providers as P
    except Exception as exc:
        return _err("providers 模块未就绪（%s）" % type(exc).__name__)
    d = P.get_driver(platform)
    if d is None:
        return _err("未知平台: %s（可选: %s）" % (platform, ", ".join(_platform_names())))
    spec = args.get("spec")
    if not isinstance(spec, dict):
        spec = {}
    res = d.create_instance(spec)
    if not res.get("ok"):
        return _err(res.get("error", "create_instance 未成功"),
                    {"platform": platform, "status": (res.get("data") or {}).get("status", "UNKNOWN"),
                     "evidence": res.get("evidence", {})})
    ep = None
    iid = (res.get("data") or {}).get("instance_id") or (res.get("data") or {}).get("uuid")
    if iid:
        r2 = d.get_ssh_endpoint(iid)
        if r2.get("ok"):
            ep = {"host": r2["data"].get("host"), "port": r2["data"].get("port"),
                  "user": r2["data"].get("user", "root")}
    return _ok({"platform": platform, "endpoint": ep, "status": "OPENED",
                "create_data": res.get("data"), "evidence": res.get("evidence", {})})


def op_deploy(args):
    try:
        from core import deploy as D
    except Exception as exc:
        return _err("deploy 模块未就绪（%s）" % type(exc).__name__)
    cfg = _cfg()
    host = args.get("host")
    port = args.get("port", 22)
    user = args.get("user", "root")
    if not host:
        ep = (_state().get("card") or {}).get("endpoint") or {}
        host = ep.get("host")
        port = ep.get("port", port)
        user = ep.get("user", user)
    if not host:
        return _err("缺少 host（args.host 或先 open_card 取得端点）", {"status": "UNKNOWN"})
    try:
        port = int(port)
    except (TypeError, ValueError):
        return _err("port 必须为整数")
    key_file = args.get("key_file") or cfg.get("ssh_key_file") or None
    remote_dir = args.get("remote_dir") or "/root/ComfyUI"
    comfy_url = args.get("comfy_url") or cfg.get("comfy_url") or None
    timeout = args.get("timeout", 600)
    state = _state()
    state["deployment"] = {
        "status": "DEPLOYING",
        "host": host,
        "port": port,
        "user": user,
        "remote_dir": remote_dir,
        "key_file_path": key_file or "",
        "started_at": _now(),
    }
    try:
        _save(state)
    except Exception as exc:
        return _err("部署前状态写回失败，未执行远端部署（%s）" % type(exc).__name__,
                    {"status": "UNKNOWN", "host": host, "port": port})

    try:
        res = D.deploy_comfy(host=host, port=port, user=user, key_file=key_file,
                             remote_dir=remote_dir, comfy_url=comfy_url, timeout=timeout)
    except TypeError:
        # 兼容 worker 签名差异：只传位置参数调用最常用的参数
        res = D.deploy_comfy(host, port, user, key_file, remote_dir)
    if not isinstance(res, dict) or not res.get("ok"):
        failed_state = _state()
        failed_state["deployment"] = {
            "status": "FAILED", "host": host, "port": port, "user": user,
            "remote_dir": remote_dir, "key_file_path": key_file or "", "failed_at": _now(),
        }
        try:
            _save(failed_state)
        except Exception:
            pass
        err = (res or {}).get("error", "deploy 未成功") if isinstance(res, dict) else "deploy 返回非 dict"
        data = res.get("data", {}) if isinstance(res, dict) else {}
        data.setdefault("status", "UNKNOWN")
        return _err(err, data)

    state = _state()
    state["deployment"] = {
        "status": "DEPLOYED",
        "host": host,
        "port": port,
        "user": user,
        "remote_dir": remote_dir,
        "key_file_path": key_file or "",
        "comfy_url": comfy_url or "",
        "deployed_at": _now(),
    }
    try:
        _save(state)
    except Exception as exc:
        return _err("部署已执行，但部署状态写回失败（%s）" % type(exc).__name__,
                    {"status": "UNKNOWN", "action_received_by_platform": True,
                     "host": host, "port": port, "remote_dir": remote_dir})
    return _ok({"status": "DEPLOYED", "host": host, "port": port, "data": res.get("data", {}),
                "evidence": res.get("evidence", {})})


def op_stop_card(args):
    platform = str(args.get("platform") or "amd")
    if platform == "amd":
        client, err = _amd_client(args)
        if err:
            return err
        if not hasattr(client, "stop_card"):
            return _err("amd_api.AMDClient 缺少 stop_card")
        res = client.stop_card()
        if res.get("ok"):
            st = _state()
            st["card"] = {"platform": "amd", "status": "RELEASED", "ts": _now()}
            _save(st)
            return _ok({"platform": "amd", "released": True, "data": res.get("data", {}),
                        "evidence": res.get("evidence", {})})
        return _err(res.get("error", "stop_card 失败"),
                    {"status": (res.get("data") or {}).get("status", "UNKNOWN"),
                     "evidence": res.get("evidence", {})})
    try:
        from core import providers as P
    except Exception as exc:
        return _err("providers 模块未就绪（%s）" % type(exc).__name__)
    d = P.get_driver(platform)
    if d is None:
        return _err("未知平台: %s" % platform)
    iid = args.get("instance_id")
    if not isinstance(iid, str) or not iid.strip():
        return _err("instance_id 必填（%s 停卡需要实例 ID）" % platform, {"platform": platform})
    res = d.stop_instance(iid)
    if not res.get("ok"):
        return _err(res.get("error", "stop_instance 未成功"),
                    {"platform": platform, "status": (res.get("data") or {}).get("status", "UNKNOWN"),
                     "evidence": res.get("evidence", {})})
    return _ok({"platform": platform, "instance_id": iid, "status": "STOPPED",
                "data": res.get("data", {}), "evidence": res.get("evidence", {})})


# ---------------- D. 出图出片 ----------------

def _comfy_client(args):
    try:
        from core import comfy as C
    except Exception as exc:
        return None, None, _err("comfy 模块未就绪（%s）" % type(exc).__name__)
    cfg = _cfg()
    base = args.get("comfy_url") or cfg.get("comfy_url") or getattr(C, "DEFAULT_BASE", "http://127.0.0.1:8188")
    return C, base, None


def _outputs_dir():
    d = os.path.join(_store_mod.DATA_DIR, "outputs")
    os.makedirs(d, exist_ok=True)
    return d


def _add_item(kind, path, meta, stage="unreviewed"):
    st = _state()
    item = {
        "id": _new_id("itm"),
        "kind": kind,
        "path": path,
        "stage": stage,
        "created_at": _now(),
    }
    item.update(meta)
    # M5 修复：产物落盘时把 sha256 写回条目，跨阶段查重才有真数据可用。
    if path and os.path.isfile(path):
        try:
            with open(path, "rb") as fh:
                item["sha256"] = hashlib.sha256(fh.read()).hexdigest()
        except OSError:
            item["sha256"] = None
    st["items"].append(item)
    _save(st)
    return item


def add_item_transactional(kind, path, meta, stage="unreviewed"):
    """供模块外的产物登记调用；与 dispatch 状态操作共用同一跨进程事务锁。"""
    with _STATE_LOCK, _store_mod.json_transaction_lock(STATE_FILE):
        render_key = meta.get("render_key") if isinstance(meta, dict) else None
        if render_key:
            existing = next((item for item in _state().get("items", [])
                             if item.get("kind") == kind
                             and item.get("path") == path
                             and item.get("render_key") == render_key), None)
            if existing:
                return existing
        return _add_item(kind, path, meta) if stage == "unreviewed" else _add_item(kind, path, meta, stage)


def _idem_get(key):
    if not key:
        return None
    return _state().get("idem", {}).get(str(key))


def _idem_put(key, result):
    if not key:
        return
    st = _state()
    st.setdefault("idem", {})[str(key)] = result
    _save(st)


def op_generate_image(args):
    prompt = args.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        return _err("prompt 必填（非空字符串）")
    idem = args.get("idem") or args.get("request_id")
    prev = _idem_get(idem)
    if prev:
        return prev
    C, base, err = _comfy_client(args)
    if err:
        return err
    from core import matrix_provider
    selection = _state().get("model_selection") or {}
    tpl = {}
    gpu_id = selection.get("gpu_id") or selection.get("card_key")
    precision_tier = selection.get("precision_tier")
    if selection.get("verified") is True and gpu_id and precision_tier:
        selected = matrix_provider.select(gpu_id, precision_tier)
        if (selected.get("ok") and
                matrix_provider.template_hash(selected.get("template") or {}) == selection.get("template_hash")):
            tpl = selected.get("template") or {}
    model = args.get("model") or tpl.get("model")
    if not isinstance(model, str) or not model.strip():
        return _err("未配置已验证模型模板；请先选择 GPU×精细度矩阵或显式提供 model", {"status": "UNKNOWN"})
    steps_value = args.get("steps") if args.get("steps") is not None else tpl.get("steps")
    cfg_value = args.get("cfg") if args.get("cfg") is not None else tpl.get("cfg")
    if not isinstance(steps_value, int) or steps_value <= 0:
        return _err("缺少有效 steps；请由已验证模板或调用参数提供", {"status": "UNKNOWN"})
    if not isinstance(cfg_value, (int, float)):
        return _err("缺少有效 cfg；请由已验证模板或调用参数提供", {"status": "UNKNOWN"})
    width = int(args.get("width") or 1024)
    height = int(args.get("height") or 1024)
    steps = int(steps_value)
    cfg_scale = float(cfg_value)
    seed = int(args.get("seed") or 0)
    prefix = args.get("prefix") or "img"
    client = C.ComfyClient(base_url=base)
    res = client.generate_image(
        prompt.strip(), _outputs_dir(), model=model, width=width, height=height,
        steps=steps, cfg=cfg_scale, seed=seed, prefix=prefix,
        negative=args.get("negative_prompt") or args.get("negative") or "",
        lora=args.get("lora", tpl.get("lora", "")), sampler_name=args.get("sampler", tpl.get("sampler", "euler")),
        scheduler=args.get("scheduler", tpl.get("scheduler", "normal")),
        lora_strength=args.get("lora_strength", 1.0),
        image_path=args.get("image") or args.get("image_path"),
        denoise=args.get("denoise", 0.65),
    )
    if not res.get("ok"):
        return _err(res.get("error", "generate_image 失败"),
                    {"status": (res.get("data") or {}).get("status", "UNKNOWN"),
                     "evidence": res.get("evidence", {})})
    d = res.get("data") or {}
    item = _add_item("image", d.get("path", ""), {
        "width": d.get("width"), "height": d.get("height"), "format": d.get("format", "png"),
        "prompt": prompt.strip(), "model": model, "seed": seed, "steps": steps, "cfg": cfg_scale,
        "prompt_id": d.get("prompt_id"), "params": {"model": model, "width": width, "height": height,
                                                   "steps": steps, "cfg": cfg_scale, "seed": seed},
    })
    out = _ok({"item": item, "path": item["path"], "width": item["width"], "height": item["height"],
               "format": item["format"], "prompt_id": d.get("prompt_id"), "evidence": res.get("evidence", {})})
    _idem_put(idem, out)
    return out


def op_generate_video(args):
    # M6 修复：原版先判 image 必填再解析 item_id，导致「只给 item_id」永远报
    # image 必填、item_id 分支不可达。改为先解析 item_id，再统一校验基准图。
    image = args.get("image")
    item_id = args.get("item_id")
    if item_id and not (isinstance(image, str) and image.strip() and os.path.isfile(image)):
        hit = _find_item(_state(), item_id)
        if hit and os.path.isfile(hit.get("path", "")):
            image = hit["path"]
    if not isinstance(image, str) or not image.strip():
        return _err("image 必填（基准图路径或有效 item_id）")
    if not os.path.isfile(image):
        return _err("基准图文件不存在: %s" % image)
    idem = args.get("idem") or args.get("request_id")
    prev = _idem_get(idem)
    if prev:
        return prev
    C, base, err = _comfy_client(args)
    if err:
        return err
    client = C.ComfyClient(base_url=base)
    # M6 修复：comfy.generate_video 的参数名是 length（帧数），不认 frames。
    # 旧版直接把 frames 传进去 → 被忽略 → 永远用默认 33 帧。
    if args.get("frames") is not None and args.get("length") is None:
        kwargs_frames = int(args["frames"])
    else:
        kwargs_frames = None
    kwargs = {}
    for k in ("prompt", "negative", "model", "workflow", "width", "height", "length", "fps", "steps", "cfg", "seed", "prefix"):
        if args.get(k) is not None:
            kwargs[k] = args[k]
    if kwargs_frames is not None and "length" not in kwargs:
        kwargs["length"] = kwargs_frames
    res = client.generate_video(image, _outputs_dir(), **kwargs)
    if not res.get("ok"):
        return _err(res.get("error", "generate_video 失败"),
                    {"status": (res.get("data") or {}).get("status", "UNKNOWN"),
                     "evidence": res.get("evidence", {})})
    d = res.get("data") or {}
    item = _add_item("video", d.get("path", ""), {
        "width": d.get("width"), "height": d.get("height"), "format": d.get("format", "video"),
        "duration": d.get("duration"), "prompt": args.get("prompt", ""), "image": image,
        "prompt_id": d.get("prompt_id"), "params": kwargs,
    })
    out = _ok({"item": item, "path": item["path"], "format": item["format"],
               "duration": item.get("duration"), "width": d.get("width"), "height": d.get("height"),
               "prompt_id": d.get("prompt_id"), "evidence": res.get("evidence", {})})
    _idem_put(idem, out)
    return out


def _find_item(st, item_id):
    for it in st.get("items", []):
        if it.get("id") == item_id:
            return it
    return None


def op_adjust(args):
    """adjust：按人工反馈改 prompt/参数并重生成，写新 item（parent=原 item），幂等。"""
    idem = args.get("idem") or args.get("request_id")
    prev = _idem_get(idem)
    if prev:
        return prev
    st = _state()
    item_id = args.get("item_id")
    base_item = _find_item(st, item_id) if item_id else None
    if item_id and base_item is None:
        return _err("item_id 不存在: %s" % item_id, {"item_id": item_id})
    prompt = args.get("prompt")
    feedback = args.get("feedback", "")
    if (not isinstance(prompt, str) or not prompt.strip()) and base_item is not None:
        base_prompt = base_item.get("prompt", "")
        if not base_prompt:
            return _err("原 item 无 prompt，需显式给 prompt")
        prompt = (base_prompt + " " + str(feedback)).strip() if feedback else base_prompt
    if not isinstance(prompt, str) or not prompt.strip():
        return _err("prompt 必填（或给 item_id + feedback）")
    C, base, err = _comfy_client(args)
    if err:
        return err
    params = dict((base_item or {}).get("params") or {})
    model = args.get("model") or params.get("model") or "qwen_image_2.1_bf16"
    width = int(args.get("width") or params.get("width") or 1024)
    height = int(args.get("height") or params.get("height") or 1024)
    steps = int(args.get("steps") or params.get("steps") or 4)
    cfg_scale = float(args.get("cfg") if args.get("cfg") is not None else (params.get("cfg") or 1.0))
    seed = int(args.get("seed") if args.get("seed") is not None else ((base_item or {}).get("seed", 0) + 1))
    client = C.ComfyClient(base_url=base)
    res = client.generate_image(prompt.strip(), _outputs_dir(), model=model, width=width,
                                height=height, steps=steps, cfg=cfg_scale, seed=seed,
                                prefix=args.get("prefix") or "adj")
    if not res.get("ok"):
        return _err(res.get("error", "adjust 重生成失败"),
                    {"status": (res.get("data") or {}).get("status", "UNKNOWN"),
                     "evidence": res.get("evidence", {})})
    d = res.get("data") or {}
    item = _add_item("image", d.get("path", ""), {
        "width": d.get("width"), "height": d.get("height"), "format": d.get("format", "png"),
        "prompt": prompt.strip(), "model": model, "seed": seed, "steps": steps, "cfg": cfg_scale,
        "prompt_id": d.get("prompt_id"), "parent": item_id, "feedback": feedback,
        "params": {"model": model, "width": width, "height": height, "steps": steps, "cfg": cfg_scale, "seed": seed},
    })
    out = _ok({"item": item, "path": item["path"], "seed": seed, "prompt": prompt.strip(),
               "parent": item_id, "prompt_id": d.get("prompt_id"), "evidence": res.get("evidence", {})})
    _idem_put(idem, out)
    return out


# ---------------- E. 审片 ----------------

def _png_dims(path):
    try:
        with open(path, "rb") as fh:
            head = fh.read(24)
        if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
            w, h = struct.unpack(">II", head[16:24])
            return w, h
    except OSError:
        pass
    return None, None


def _ffprobe(path):
    """ffprobe 时长/分辨率；不可用返回 None（不假报数值）。"""
    import shutil
    import subprocess
    exe = shutil.which("ffprobe")
    if not exe:
        env_exe = os.environ.get("FFPROBE_PATH", "")
        if env_exe and os.path.isfile(env_exe):
            exe = env_exe
    if not exe:
        return None
    try:
        p = subprocess.run(
            [exe, "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height,duration:format=duration", "-of", "json", path],
            capture_output=True, text=True, timeout=20)
        if p.returncode != 0:
            return {"error": "ffprobe rc=%d" % p.returncode}
        j = json.loads(p.stdout or "{}")
        s = (j.get("streams") or [{}])[0]
        dur = (j.get("format") or {}).get("duration", s.get("duration"))
        try:
            dur = float(dur) if dur is not None else None
        except ValueError:
            dur = None
        return {"width": s.get("width"), "height": s.get("height"), "duration": dur}
    except Exception as exc:
        return {"error": type(exc).__name__}


def op_review_precheck(args):
    """review.precheck：对 stage 内每项做文件存在/尺寸比例/sha256 重复/ffprobe 四项预审。"""
    stage = args.get("stage") or "unreviewed"
    if stage not in STAGES:
        return _err("stage 非法: %r（可选 %s）" % (stage, ", ".join(STAGES)))
    st = _state()
    items = [it for it in st.get("items", []) if it.get("stage") == stage]
    seen_hashes = {}
    for it in st.get("items", []):
        if it.get("stage") != stage and it.get("sha256"):
            seen_hashes[it["sha256"]] = it.get("id")
    rows = []
    flagged = 0
    for it in items:
        path = it.get("path", "")
        checks = {"file_exists": bool(path) and os.path.isfile(path), "size_bytes": None,
                  "sha256": None, "duplicate_of": None, "ratio_ok": None, "ffprobe": None,
                  "ffprobe_available": True}
        if checks["file_exists"]:
            try:
                with open(path, "rb") as fh:
                    raw = fh.read()
                checks["size_bytes"] = len(raw)
                checks["sha256"] = hashlib.sha256(raw).hexdigest()
            except OSError as exc:
                checks["error"] = type(exc).__name__
        if checks["sha256"]:
            dup = seen_hashes.get(checks["sha256"])
            if dup and dup != it.get("id"):
                checks["duplicate_of"] = dup
            seen_hashes.setdefault(checks["sha256"], it.get("id"))
        if it.get("kind") == "image":
            w, h = _png_dims(path) if checks["file_exists"] else (None, None)
            checks["dimensions"] = [w, h] if w else None
            want_w, want_h = it.get("width"), it.get("height")
            if w and want_w and want_h:
                checks["ratio_ok"] = (w == int(want_w) and h == int(want_h))
            elif not checks["file_exists"]:
                checks["ratio_ok"] = False
            else:
                # M5 修复：文件在但读不出尺寸（非 PNG / 坏 PNG）→ 无法验证，标旗不放行。
                # 伦理：识别不了不等于没问题，绝不 None 放行。
                checks["ratio_ok"] = False
                checks["size_unverifiable"] = True
        else:
            probe = _ffprobe(path) if checks["file_exists"] else None
            checks["ffprobe"] = probe
            if probe is None:
                checks["ffprobe_available"] = False
        verdict = "pass"
        if not checks["file_exists"] or checks["duplicate_of"] or checks["ratio_ok"] is False:
            verdict = "flag"
        if it.get("kind") == "video" and checks["file_exists"] and checks["ffprobe"] is None:
            verdict = "flag"
        if it.get("kind") == "video" and isinstance(checks["ffprobe"], dict) and checks["ffprobe"].get("error"):
            verdict = "flag"
        if verdict == "flag":
            flagged += 1
        rows.append({"id": it.get("id"), "kind": it.get("kind"), "path": path,
                     "checks": checks, "verdict": verdict})
    return _ok({"stage": stage, "count": len(rows), "flagged": flagged,
                "unflagged": len(rows) - flagged, "items": rows})


def op_review_gate(args):
    """review_gate：人工裁决闸。无 decision → need_human；有 → 把 items 流转到目标 stage。"""
    st = _state()
    items = st.get("items", [])
    decision = args.get("decision")
    ids = args.get("items")
    if decision not in ("approved", "rejected"):
        pending = [it.get("id") for it in items if it.get("stage") == "unreviewed"]
        return _err(
            "need_human: 需要人工审片裁决（decision=approved|rejected, items=[...]）",
            {"need_human": True, "op": "review_gate", "unreviewed": pending,
             "on_human_done": "review_gate(decision='approved'|'rejected', items=[id...])"})
    if not isinstance(ids, list) or not ids:
        return _err("items 必填（要裁决的产物 id 列表）", {"need_human": True, "op": "review_gate",
                                                       "unreviewed": [it.get("id") for it in items if it.get("stage") == "unreviewed"]})
    # 先完整校验，再统一写入；避免部分成功和重复裁决已离开待审队列的产物。
    missing = [i for i in ids if _find_item(st, i) is None]
    if missing:
        return _err("以下 item_id 不存在: %s" % ", ".join(map(str, missing)), {"missing": missing})
    selected = list(dict.fromkeys(ids))
    invalid_stage = [
        {"id": item_id, "stage": _find_item(st, item_id).get("stage")}
        for item_id in selected
        if _find_item(st, item_id).get("stage") != "unreviewed"
    ]
    if invalid_stage:
        return _err("只能裁决 unreviewed 阶段的产物", {"invalid_stage": invalid_stage})
    for it in items:
        if it.get("id") in selected:
            it["stage"] = decision
            it["reviewed_at"] = _now()
    _save(st)
    return _ok({"decision": decision, "items": selected, "count": len(selected),
                "stages": {i: _find_item(st, i).get("stage") for i in selected}})


# ---------------- F. 画布 ----------------

def op_canvas_nodes(args):
    canvas = _state().get("canvas", {"nodes": [], "edges": []})
    return _ok({"nodes": canvas.get("nodes", []), "edges": canvas.get("edges", []),
                "node_count": len(canvas.get("nodes", [])), "edge_count": len(canvas.get("edges", []))})


_CANVAS_OPS = ("add", "update", "upsert", "delete", "connect", "disconnect")


def op_canvas_edit(args):
    node_id = args.get("node_id")
    op = args.get("op")
    if op not in _CANVAS_OPS:
        return _err("op 非法: %r（可选 %s）" % (op, ", ".join(_CANVAS_OPS)))
    st = _state()
    canvas = st.setdefault("canvas", {"nodes": [], "edges": []})
    nodes = canvas.setdefault("nodes", [])
    edges = canvas.setdefault("edges", [])
    if op in ("add", "upsert", "update"):
        node = args.get("node") if isinstance(args.get("node"), dict) else {}
        nid = node_id or node.get("id") or _new_id("node")
        existing = next((n for n in nodes if n.get("id") == nid), None)
        if op == "add" and existing is not None:
            return _err("节点已存在: %s" % nid, {"node_id": nid})
        if op in ("update", "upsert") and existing is None and op == "update":
            return _err("节点不存在: %s" % nid, {"node_id": nid})
        if existing is None:
            new_node = dict(node)
            # 身份由路由参数/已解析 nid 决定，不能被 node payload 偷换。
            new_node["id"] = nid
            new_node.setdefault("type", args.get("type", "node"))
            new_node.setdefault("kind", args.get("kind"))
            new_node.setdefault("x", args.get("x", 0))
            new_node.setdefault("y", args.get("y", 0))
            new_node.setdefault("data", args.get("data", {}))
            nodes.append(new_node)
        else:
            for k in ("type", "kind", "x", "y", "title", "data"):
                if k in args and args[k] is not None:
                    existing[k] = args[k]
            if node:
                # 更新节点内容，但节点身份不可变；边引用依赖此 ID。
                existing.update({k: v for k, v in node.items() if k != "id"})
            existing["id"] = nid
            new_node = existing
        _save(st)
        return _ok({"node": new_node, "nodes": nodes, "edges": edges})
    if op == "delete":
        if not node_id:
            return _err("delete 需要 node_id")
        before = len(nodes)
        canvas["nodes"] = [n for n in nodes if n.get("id") != node_id]
        canvas["edges"] = [e for e in edges if e.get("from") != node_id and e.get("to") != node_id]
        if len(canvas["nodes"]) == before:
            return _err("节点不存在: %s" % node_id)
        _save(st)
        return _ok({"deleted": node_id, "nodes": canvas["nodes"], "edges": canvas["edges"]})
    if op == "connect":
        src, dst = args.get("from"), args.get("to")
        if not src or not dst:
            return _err("connect 需要 from 与 to")
        if not any(n.get("id") == src for n in nodes) or not any(n.get("id") == dst for n in nodes):
            return _err("connect 端点不存在: from=%r to=%r" % (src, dst))
        edge = {"id": _new_id("edge"), "from": src, "to": dst}
        if args.get("label"):
            edge["label"] = args["label"]
        edges.append(edge)
        _save(st)
        return _ok({"edge": edge, "nodes": nodes, "edges": edges})
    # disconnect
    eid = node_id or args.get("edge_id")
    if not eid:
        return _err("disconnect 需要 node_id（edge id）")
    before = len(edges)
    canvas["edges"] = [e for e in edges if e.get("id") != eid]
    if len(canvas["edges"]) == before:
        return _err("边不存在: %s" % eid)
    _save(st)
    return _ok({"disconnected": eid, "nodes": nodes, "edges": canvas["edges"]})


# ---------------- 注册表：cmd → 实现 ----------------

OPS = {
    "model.matrix_query": op_model_matrix_query,
    "model.select": op_model_select,
    "provider.list": op_provider_list,
    "provider.health": op_provider_health,
    "register": op_register,
    "collect_points": op_collect_points,
    "open_card": op_open_card,
    "deploy": op_deploy,
    "stop_card": op_stop_card,
    "generate_image": op_generate_image,
    "generate_video": op_generate_video,
    "adjust": op_adjust,
    "review.precheck": op_review_precheck,
    "review_gate": op_review_gate,
    "canvas.nodes": op_canvas_nodes,
    "canvas.edit": op_canvas_edit,
}


def dispatch(cmd, args=None):
    fn = OPS.get(cmd)
    if fn is None:
        return _err("studio unknown cmd: %s" % cmd)
    try:
        if cmd in _STATEFUL_OPS:
            with _STATE_LOCK, _store_mod.json_transaction_lock(STATE_FILE):
                return fn(args or {})
        return fn(args or {})
    except Exception as exc:
        # 不把异常原文回传 API/MCP/CLI；可能包含路径、凭据或上游响应片段。
        return _err("%s 执行异常（%s）" % (cmd, type(exc).__name__))
