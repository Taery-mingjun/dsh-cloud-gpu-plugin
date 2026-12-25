# -*- coding: utf-8 -*-
"""云GPU开发工作台 · 平台生命周期契约 provider 抽象层（单一文件，纯标准库，零依赖）。

导出：
    ComputeTarget    统一接口基类：platform / display_name / billing_model / capabilities /
                     docs_url / verified + list_instances() / get_instance() / get_ssh_endpoint() /
                     create_instance() / start_instance() / stop_instance() / release_instance() /
                     snapshot_instance() / health()
    DRIVERS          注册表 {platform: driver 类}，含 amd / autodl / runpod / modelscope
    list_platforms() / get_driver(platform, env=None, transport=None, http=None) /
    describe_platform(platform) / health(platform)

统一返回结构（所有方法一律返回四键）：
    {"ok": bool, "data": {...}, "error": str, "evidence": {...}}

纪律（与 CONTRACT / PRODUCT-CONTRACT 的 UNKNOWN 口径一致）：
  1. 无凭据 / 未实测一律 ok=False，data["status"]="UNKNOWN"，
     evidence={"verified": False, "reason": "no credentials" | "not live-verified", ...}；
     绝不把未实测写成 ready/ok=True。
  2. 凭据只从环境变量读：AMD_TOKEN / AUTODL_TOKEN / RUNPOD_API_KEY / MODELSCOPE_TOKEN。
     不读任何文件（data/.env 一律不碰）；返回值、error、evidence 均不回显 token 值。
  3. 默认 transport 是 offline_transport：恒返回 UNKNOWN，绝不发起真实网络请求。
     注入 transport 的协议为 callable(request) -> dict，request =
     {"method", "url", "headers", "body"}（headers 含鉴权头，仅传给 transport，不进返回值）；
     返回 {"ok": bool, "status": str, "data": ..., "error": str, "verified": bool}，
     只有带 verified=True 且 status 非 UNKNOWN 的成功响应才被视为实测成功（ok=True）。
  4. release_instance 必须显式 confirm=True 才触发 transport；缺省/假值一律返回 ok=False 并说明需要确认。
  5. 本层未对真实平台发起过任何调用；所有 driver verified=False，所有 live 端点仅声明契约。
"""

import os
import urllib.parse

# ---- 凭据环境变量名（唯一来源）----
ENV_AMD = "AMD_TOKEN"
ENV_AUTODL = "AUTODL_TOKEN"
ENV_RUNPOD = "RUNPOD_API_KEY"
ENV_MODELSCOPE = "MODELSCOPE_TOKEN"

# capabilities 必须齐的键
CAPABILITY_KEYS = (
    "ssh_rpc", "public_port", "create", "start", "stop", "release", "snapshot", "gpu_specs",
)

# 平台已知的非 UNKNOWN 终态/成功态（仅用于规范化；不预置任何"已就绪"）
_KNOWN_OK_STATUSES = frozenset(("OK", "READY", "RUNNING", "SUCCESS", "HEALTHY", "CREATED", "STOPPED", "TERMINATED"))


def offline_transport(request):
    """默认 transport：离线替身，恒返回 UNKNOWN，不发起任何网络请求。"""
    return {"ok": False, "status": "UNKNOWN", "error": "offline: live API call not enabled"}


def _result(ok, data, error, evidence):
    return {"ok": bool(ok), "data": data, "error": "" if ok else str(error), "evidence": evidence}


class ComputeTarget(object):
    """平台生命周期统一接口基类。子类只声明元数据与请求形状；未接入的操作返回 UNKNOWN。"""

    platform = ""
    display_name = ""
    billing_model = "unknown"
    capabilities = {}
    docs_url = ""
    verified = False                 # 本层永不动它；实测提升需另走 live 验证流程
    credential_env = None
    auth_scheme = ""
    endpoints = ()                   # ((method, path), ...) 仅文档/描述用
    notes = ""

    def __init__(self, env=None, transport=None):
        self._env = os.environ if env is None else env
        self.transport = transport if transport is not None else offline_transport
        self.token = self._read_token()

    # ---- 凭据 ----
    def _read_token(self):
        name = self.credential_env
        if not name:
            return None
        try:
            val = self._env.get(name)
        except Exception:
            return None
        if isinstance(val, str) and val.strip():
            return val.strip()
        return None

    def has_credentials(self):
        return self.token is not None

    # ---- 统一结果构造 ----
    def _redact(self, value):
        """递归清理 transport 可能反射回来的凭据，覆盖错误、数据与证据。"""
        secret = self.token
        if not secret:
            return value
        if isinstance(value, str):
            return value.replace(secret, "[REDACTED]")
        if isinstance(value, (bytes, bytearray)):
            return bytes(value).replace(secret.encode("utf-8"), b"[REDACTED]")
        if isinstance(value, dict):
            return {self._redact(k) if isinstance(k, str) else k: self._redact(v)
                    for k, v in value.items()}
        if isinstance(value, list):
            return [self._redact(item) for item in value]
        if isinstance(value, tuple):
            return tuple(self._redact(item) for item in value)
        if isinstance(value, (set, frozenset)):
            # 集合不可 JSON 序列化；脱敏时归一为 list，避免凭据藏在集合里漏出。
            return [self._redact(item) for item in value]
        return value

    def _fail(self, error, reason="not live-verified", detail=None, extra_data=None, extra_evidence=None):
        # 只脱敏 transport 反射的不可信内容（_normalize/_ok 处），不在此 blanket 脱敏：
        # 内部错误文案是可信文本，短 token 会把正常文案逐字打碎。
        data = {"status": "UNKNOWN", "platform": self.platform}
        if extra_data:
            data.update(extra_data)
        ev = {"verified": False, "reason": reason, "platform": self.platform}
        if detail is not None:
            ev["detail"] = detail
        if extra_evidence:
            ev.update(extra_evidence)
        return _result(False, data, error, ev)

    def _ok(self, data, status, evidence_extra=None):
        safe_data = self._redact(data)
        out = dict(safe_data) if isinstance(safe_data, dict) else {"payload": safe_data}
        out["status"] = status
        out.setdefault("platform", self.platform)
        ev = {"verified": True, "reason": "transport verified", "platform": self.platform}
        if evidence_extra:
            ev.update(self._redact(evidence_extra))
        return _result(True, out, "", ev)

    def _no_cred_reason(self):
        if self.credential_env and self.token is None:
            return "no credentials", "环境变量 %s 未设置" % self.credential_env
        return "not live-verified", "not integrated"

    def _unimplemented(self, op):
        reason, detail = self._no_cred_reason()
        return self._fail("%s: %s 未接入（UNKNOWN；%s）" % (self.platform, op, detail),
                          reason=reason, detail=detail)

    # ---- 传输层 ----
    def _auth_headers(self):
        raise NotImplementedError("driver 未实现 _auth_headers")

    def _request(self, method, url, body=None):
        """发一次声明式请求；无凭据直接 UNKNOWN，绝不调用 transport。"""
        if self.credential_env and self.token is None:
            return self._fail("no credentials: 环境变量 %s 未设置" % self.credential_env,
                              reason="no credentials")
        request = {
            "method": method,
            "url": url,
            "headers": dict(self._auth_headers()),
            "body": body,
        }
        try:
            resp = self.transport(request)
        except Exception as exc:
            # 只回显异常类型，避免异常文本夹带请求头/凭据
            return self._fail("transport 调用异常: %s" % type(exc).__name__, detail=type(exc).__name__)
        return self._normalize(resp)

    def _normalize(self, resp):
        if not isinstance(resp, dict):
            return self._fail("transport 返回值不是 dict", detail=type(resp).__name__)
        if not resp.get("ok"):
            tstatus = resp.get("status", "UNKNOWN")
            err = self._redact(str(resp.get("error") or "transport 返回 ok=False"))
            tstatus = self._redact(tstatus)
            return self._fail(err, detail="transport_status=%s" % tstatus,
                              extra_evidence={"transport_status": tstatus})
        if resp.get("verified") is not True:
            tstatus = self._redact(resp.get("status") or "UNKNOWN")
            return self._fail(
                "transport 返回 ok=True 但未带 verified=True：注入夹具/未实测不构成实测",
                reason="not live-verified", detail="verified!=true",
                extra_evidence={"transport_status": tstatus})
        data = resp.get("data")
        status = resp.get("status")
        if not status and isinstance(data, dict):
            status = data.get("status")
        if not status or str(status).upper() not in _KNOWN_OK_STATUSES:
            return self._fail("transport 未给出确定的成功 status",
                              detail="status=%s" % self._redact(status or "UNKNOWN"))
        return self._ok(data if data is not None else {}, str(status),
                        {"transport_status": str(status)})

    def _require_instance_id(self, instance_id):
        if not isinstance(instance_id, str) or not instance_id.strip():
            return self._fail("%s: 缺少 instance_id（必填）" % self.platform, detail="invalid instance_id")
        return None

    # ---- 统一接口（默认实现：未接入 → UNKNOWN）----
    def list_instances(self, params=None):
        return self._unimplemented("list_instances")

    def get_instance(self, instance_id):
        return self._unimplemented("get_instance")

    def get_ssh_endpoint(self, instance_id):
        return self._unimplemented("get_ssh_endpoint")

    def create_instance(self, spec):
        return self._unimplemented("create_instance")

    def start_instance(self, instance_id):
        return self._unimplemented("start_instance")

    def stop_instance(self, instance_id):
        return self._unimplemented("stop_instance")

    def snapshot_instance(self, instance_id, name=None):
        if not self.capabilities.get("snapshot"):
            return self._fail("%s: snapshot 能力不支持（capabilities.snapshot=False）" % self.platform,
                              detail="unsupported", extra_data={"unsupported": "snapshot"})
        return self._unimplemented("snapshot_instance")

    def release_instance(self, instance_id, confirm=False):
        if confirm is not True:
            return self._fail(
                "%s: release_instance 需要显式确认 confirm=True（释放实例不可逆，防误调用）" % self.platform,
                detail="confirm required", extra_data={"requires_confirm": True})
        return self._unimplemented("release_instance")

    def health(self):
        return self._unimplemented("health")


# ============================================================
# 1) AMD Radeon Cloud / W7900D
# ============================================================
# docs_url 取自仓库既有研究记录（work/7900_pack/AMD-PORTFOLIO-RESEARCH.md）并经 2026-12-21 HTTP 200 确认；
# 不沿用 task 未给出的占位 URL，也不新造 URL。
class AMDRadeonCloudDriver(ComputeTarget):
    platform = "amd"
    display_name = "AMD Radeon Cloud (W7900D)"
    billing_model = "unknown"
    capabilities = {
        "ssh_rpc": True,        # 只能 SSH RPC
        "public_port": False,   # 无公网端口转发
        "create": False,
        "start": False,
        "stop": False,
        "release": False,
        "snapshot": False,
        "gpu_specs": False,
    }
    docs_url = "https://amd-aim.github.io/radeon-cloud-docs/zh-cn/api/templates/"
    verified = False
    credential_env = ENV_AMD
    auth_scheme = "未接入（本层只声明契约；不读登录态/凭据文件）"
    endpoints = ()
    notes = (
        "只声明契约与能力：W7900D 无公网端口转发，只能 SSH RPC；生命周期通过既有 7900 脚本 "
        "work/7900_pack/scripts/open_card.py 与 amd_collect.py（本文件不重写、不调用）。"
    )


# ============================================================
# 2) AutoDL 容器实例 Pro API
# ============================================================
class AutoDLDriver(ComputeTarget):
    platform = "autodl"
    display_name = "AutoDL 容器实例 Pro"
    billing_model = "payg"
    capabilities = {
        "ssh_rpc": True,
        "public_port": True,
        "create": True,
        "start": True,
        "stop": True,
        "release": True,
        "snapshot": True,
        "gpu_specs": False,
    }
    docs_url = "https://docs.autodl.com/api/instance_pro_api"
    verified = False
    credential_env = ENV_AUTODL
    auth_scheme = "Authorization: <token>（不带 Bearer；需企业认证）"
    base_url = "https://api.autodl.com"
    endpoints = (
        ("POST", "/api/v1/dev/instance/pro/create"),
        ("POST", "/api/v1/dev/instance/pro/list"),
        ("GET", "/api/v1/dev/instance/pro/snapshot"),   # 官方：获取实例详情（带请求体）
        ("GET", "/api/v1/dev/instance/pro/status"),
        ("POST", "/api/v1/dev/instance/pro/power_on"),
        ("POST", "/api/v1/dev/instance/pro/power_off"),
        ("POST", "/api/v1/dev/instance/pro/release"),
        ("POST", "/api/v1/dev/instance/pro/image/save"),
    )
    notes = "Pro API 需企业认证；官方要求 release 前先关机。gpu_specs 未接入。"

    def _auth_headers(self):
        return {"Authorization": self.token, "Content-Type": "application/json"}

    def _url(self, path):
        return self.base_url + path

    def _id_body(self, instance_id, extra=None):
        body = {"instance_uuid": str(instance_id)}
        if extra:
            body.update(extra)
        return body

    def list_instances(self, params=None):
        params = params or {}
        try:
            page_index = int(params.get("page_index", 1))
            page_size = int(params.get("page_size", 10))
        except (TypeError, ValueError):
            return self._fail("autodl: page_index/page_size 必须为整数", detail="invalid params")
        body = {"page_index": page_index, "page_size": page_size}
        return self._request("POST", self._url("/api/v1/dev/instance/pro/list"), body)

    def get_instance(self, instance_id):
        bad = self._require_instance_id(instance_id)
        if bad:
            return bad
        return self._request("GET", self._url("/api/v1/dev/instance/pro/snapshot"), self._id_body(instance_id))

    def get_status(self, instance_id):
        bad = self._require_instance_id(instance_id)
        if bad:
            return bad
        return self._request("GET", self._url("/api/v1/dev/instance/pro/status"), self._id_body(instance_id))

    def get_ssh_endpoint(self, instance_id):
        bad = self._require_instance_id(instance_id)
        if bad:
            return bad
        res = self._request("GET", self._url("/api/v1/dev/instance/pro/snapshot"), self._id_body(instance_id))
        if not res["ok"]:
            return res
        d = res["data"]
        host = d.get("proxy_host") or d.get("ssh_host")
        port = d.get("ssh_port")
        if not host or not port:
            return self._fail("autodl: 响应缺少 proxy_host/ssh_port，无法给出 SSH 端点", detail="parse ssh failed")
        return self._ok(
            {"host": host, "port": port, "user": "root", "command": d.get("ssh_command", "")},
            res["data"].get("status", "OK"), {"source": "snapshot"})

    def create_instance(self, spec):
        if not isinstance(spec, dict):
            return self._fail("autodl: spec 必须是 dict", detail="invalid spec")
        required = ("req_gpu_amount", "expand_system_disk_by_gb", "gpu_spec_uuid", "image_uuid", "cuda_v_from")
        missing = [k for k in required if k not in spec]
        if missing:
            return self._fail("autodl: spec 缺必填字段: %s" % ", ".join(missing),
                              detail="invalid spec", extra_data={"missing": missing})
        return self._request("POST", self._url("/api/v1/dev/instance/pro/create"), dict(spec))

    def start_instance(self, instance_id):
        bad = self._require_instance_id(instance_id)
        if bad:
            return bad
        return self._request("POST", self._url("/api/v1/dev/instance/pro/power_on"),
                             self._id_body(instance_id, {"payload": "gpu"}))

    def stop_instance(self, instance_id):
        bad = self._require_instance_id(instance_id)
        if bad:
            return bad
        return self._request("POST", self._url("/api/v1/dev/instance/pro/power_off"), self._id_body(instance_id))

    def release_instance(self, instance_id, confirm=False):
        if confirm is not True:
            return self._fail(
                "autodl: release_instance 需要显式确认 confirm=True（释放实例不可逆，防误调用）",
                detail="confirm required", extra_data={"requires_confirm": True})
        bad = self._require_instance_id(instance_id)
        if bad:
            return bad
        return self._request("POST", self._url("/api/v1/dev/instance/pro/release"), self._id_body(instance_id))

    def snapshot_instance(self, instance_id, name=None):
        bad = self._require_instance_id(instance_id)
        if bad:
            return bad
        if not isinstance(name, str) or not name.strip():
            return self._fail("autodl: snapshot_instance 需要非空 image_name（name=）", detail="image_name required")
        return self._request("POST", self._url("/api/v1/dev/instance/pro/image/save"),
                             self._id_body(instance_id, {"image_name": name.strip()}))

    def health(self):
        return self._request("POST", self._url("/api/v1/dev/instance/pro/list"),
                             {"page_index": 1, "page_size": 1})


# ============================================================
# 3) RunPod REST v2
# ============================================================
class RunPodDriver(ComputeTarget):
    platform = "runpod"
    display_name = "RunPod (REST v2)"
    billing_model = "per-second"
    capabilities = {
        "ssh_rpc": True,
        "public_port": True,
        "create": True,
        "start": True,
        "stop": True,
        "release": True,
        "snapshot": False,      # v2 无 snapshot 等价能力
        "gpu_specs": False,
    }
    docs_url = "https://docs.runpod.io/api-reference-v2/migrate-from-v1"
    verified = False
    credential_env = ENV_RUNPOD
    auth_scheme = "Authorization: Bearer <key>"
    base_url = "https://api.runpod.io/v2"
    endpoints = (
        ("GET", "/v2/pods"),
        ("POST", "/v2/pods"),
        ("GET", "/v2/pods/{id}"),
        ("PATCH", "/v2/pods/{id}"),
        ("DELETE", "/v2/pods/{id}"),
        ("POST", "/v2/pods/{id}/action"),   # start/stop/restart：官方 v2 页面
    )
    notes = (
        "v1 https://rest.runpod.io/v1 已于 2026-11-15 退役；v2 无 snapshot 等价能力，标 False；"
        "gpu_specs 未接入。"
    )

    def _auth_headers(self):
        return {"Authorization": "Bearer " + self.token, "Content-Type": "application/json"}

    def _pod_url(self, instance_id):
        return self.base_url + "/pods/" + urllib.parse.quote(str(instance_id), safe="")

    def list_instances(self, params=None):
        url = self.base_url + "/pods"
        if params:
            query = urllib.parse.urlencode(params)
            if query:
                url = url + "?" + query
        return self._request("GET", url)

    def get_instance(self, instance_id):
        bad = self._require_instance_id(instance_id)
        if bad:
            return bad
        return self._request("GET", self._pod_url(instance_id))

    def get_ssh_endpoint(self, instance_id):
        bad = self._require_instance_id(instance_id)
        if bad:
            return bad
        res = self._request("GET", self._pod_url(instance_id))
        if not res["ok"]:
            return res
        d = res["data"]
        ssh = d.get("ssh") if isinstance(d.get("ssh"), dict) else {}
        ep = ssh.get("proxy") if isinstance(ssh.get("proxy"), dict) else ssh.get("direct")
        if not isinstance(ep, dict) or not ep.get("host"):
            return self._fail("runpod: 响应缺少 ssh.proxy/direct 端点", detail="parse ssh failed")
        return self._ok(
            {"host": ep.get("host"), "port": ep.get("port"), "user": ep.get("username", ""),
             "command": ep.get("command", "")},
            res["data"].get("status", "OK"), {"source": "pod"})

    def create_instance(self, spec):
        if not isinstance(spec, dict) or not spec:
            return self._fail("runpod: spec 必须是非空 dict", detail="invalid spec")
        return self._request("POST", self.base_url + "/pods", dict(spec))

    def start_instance(self, instance_id):
        bad = self._require_instance_id(instance_id)
        if bad:
            return bad
        return self._request("POST", self._pod_url(instance_id) + "/action", {"action": "start"})

    def stop_instance(self, instance_id):
        bad = self._require_instance_id(instance_id)
        if bad:
            return bad
        return self._request("POST", self._pod_url(instance_id) + "/action", {"action": "stop"})

    def release_instance(self, instance_id, confirm=False):
        if confirm is not True:
            return self._fail(
                "runpod: release_instance 需要显式确认 confirm=True（释放实例不可逆，防误调用）",
                detail="confirm required", extra_data={"requires_confirm": True})
        bad = self._require_instance_id(instance_id)
        if bad:
            return bad
        return self._request("DELETE", self._pod_url(instance_id))

    def snapshot_instance(self, instance_id, name=None):
        return self._fail("runpod: snapshot 不支持（REST v2 无快照等价能力）",
                          detail="unsupported", extra_data={"unsupported": "snapshot"})

    def health(self):
        return self._request("GET", self.base_url + "/pods")


# ============================================================
# 4) 魔搭 ModelScope（占位）
# ============================================================
class ModelScopeDriver(ComputeTarget):
    platform = "modelscope"
    display_name = "魔搭 ModelScope（占位）"
    billing_model = "unknown"
    capabilities = {
        "ssh_rpc": False,
        "public_port": False,
        "create": False,
        "start": False,
        "stop": False,
        "release": False,
        "snapshot": False,
        "gpu_specs": False,
    }
    docs_url = "https://modelscope.cn/posts/1487"
    verified = False
    credential_env = ENV_MODELSCOPE
    auth_scheme = "未公开（占位）"
    endpoints = ()
    notes = (
        "GPU 实例 API 未实测、官方未见公开实例生命周期 API；"
        "托管 MCP 广场需 PyPI 包 + uvx（见 docs_url），与本 provider 同为 UNKNOWN。"
    )

    def _unimplemented(self, op):
        reason, detail = self._no_cred_reason()
        return self._fail(
            "modelscope: %s 占位 UNKNOWN（GPU 实例生命周期 API 未实测；官方未见公开 API；%s）" % (op, detail),
            reason=reason, detail="placeholder" if reason != "no credentials" else detail)


# ============================================================
# 注册表与统一入口
# ============================================================
DRIVERS = {
    "amd": AMDRadeonCloudDriver,
    "autodl": AutoDLDriver,
    "runpod": RunPodDriver,
    "modelscope": ModelScopeDriver,
}


def get_driver(platform, env=None, transport=None, http=None):
    """按 platform 返回 driver 实例；未注册平台返回 None（不抛异常）。

    env: 映射，默认 os.environ；只从这里读凭据环境变量（不读文件）。
    transport: 可注入 callable(request) -> dict，默认 offline_transport（不联网）。
    http: transport 的别名；两者都传时以 transport 为准。
    """
    if not isinstance(platform, str):
        return None
    cls = DRIVERS.get(platform)
    if cls is None:
        return None
    call = transport if transport is not None else http
    return cls(env=env, transport=call)


def list_platforms():
    """返回全部平台摘要：[{platform, display_name, billing_model, capabilities, verified, docs_url}]。"""
    rows = []
    for platform in DRIVERS:
        d = get_driver(platform)
        rows.append({
            "platform": d.platform,
            "display_name": d.display_name,
            "billing_model": d.billing_model,
            "capabilities": dict(d.capabilities),
            "verified": bool(d.verified),
            "docs_url": d.docs_url,
        })
    return rows


def describe_platform(platform):
    """未注册平台返回 None。"""
    d = get_driver(platform)
    if d is None:
        return None
    return {
        "platform": d.platform,
        "display_name": d.display_name,
        "billing_model": d.billing_model,
        "capabilities": dict(d.capabilities),
        "verified": bool(d.verified),
        "docs_url": d.docs_url,
        "auth_scheme": d.auth_scheme,
        "credential_env": d.credential_env,
        "endpoints": [{"method": m, "path": p} for m, p in d.endpoints],
        "notes": d.notes,
        "status": "UNKNOWN",
    }


def health(platform, env=None, transport=None, http=None):
    """平台健康检查入口；未注册平台返回 UNKNOWN（ok=False）。"""
    d = get_driver(platform, env=env, transport=transport, http=http)
    if d is None:
        return _result(False, {"status": "UNKNOWN", "platform": platform},
                       "未知平台: %s" % platform,
                       {"verified": False, "reason": "not registered", "platform": platform})
    return d.health()


if __name__ == "__main__":
    for row in list_platforms():
        print("%-10s verified=%s billing=%s docs=%s" % (
            row["platform"], row["verified"], row["billing_model"], row["docs_url"]))
