# -*- coding: utf-8 -*-
"""平台官方入口与只读授权状态探测；不提供浏览器登录捕获或 Cookie 存储。"""
import os
import re
from dataclasses import dataclass
from typing import Callable, Dict, Optional


@dataclass(frozen=True)
class PlatformSessionSpec:
    platform: str
    display_name: str
    login_url: str
    cookie_file: str
    probe: Optional[Callable] = None
    visible: bool = True


_SPECS: Dict[str, PlatformSessionSpec] = {}
_KEY_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")


def register_platform(spec: PlatformSessionSpec, replace=False):
    if not isinstance(spec, PlatformSessionSpec):
        raise TypeError("spec must be PlatformSessionSpec")
    key = spec.platform
    if not isinstance(key, str) or not _KEY_RE.fullmatch(key):
        raise ValueError("invalid platform id")
    if not isinstance(spec.login_url, str) or not spec.login_url.startswith("https://"):
        raise ValueError("login_url must use HTTPS")
    if not isinstance(spec.cookie_file, str) or not spec.cookie_file:
        raise ValueError("credential file key required")
    if key in _SPECS and not replace:
        raise ValueError("platform already registered: " + key)
    _SPECS[key] = spec
    return spec


def get_platform(platform):
    return _SPECS.get(platform) if isinstance(platform, str) else None


def list_platforms():
    """只返回官方登录入口和是否具备只读状态探测，不暴露本地认证路径。"""
    return [{
        "platform": spec.platform,
        "display_name": spec.display_name,
        "login_url": spec.login_url,
        "status": "UNKNOWN",
        "probe_ready": callable(spec.probe),
    } for spec in _SPECS.values() if spec.visible]


def probe_session(platform, credential_file=None):
    spec = get_platform(platform)
    if spec is None:
        return {"ok": False, "status": "UNKNOWN", "error": "unknown platform"}
    if not callable(spec.probe):
        return {"ok": False, "status": "UNKNOWN", "error": "status probe not configured"}
    if platform in ("amd", "amd_cn") and not credential_file:
        try:
            from core import store
            cfg = store.load_config()
            credential_file = cfg.get("amd_cookie_file")
        except Exception:
            credential_file = None
    if platform in ("amd", "amd_cn") and not credential_file:
        return {"ok": False, "status": "UNKNOWN", "error": "external AMD authorization is not configured"}
    try:
        result = spec.probe(credential_file)
    except Exception as exc:
        return {"ok": False, "status": "UNKNOWN",
                "error": "probe failed: " + type(exc).__name__}
    if not isinstance(result, dict) or result.get("status") not in ("FRESH", "STALE", "UNKNOWN"):
        return {"ok": False, "status": "UNKNOWN", "error": "probe returned invalid result"}
    return {
        "ok": result["status"] == "FRESH",
        "status": result["status"],
        "checked_at": result.get("checked_at"),
        "error": str(result.get("error", ""))[:160],
    }


def _probe_amd_session(credential_file):
    """只读验证工作台之外预先配置的 AMD 认证文件；不捕获、不写入。"""
    if not credential_file:
        return {"status": "UNKNOWN", "error": "external authorization is not configured"}
    try:
        from core.amd_api import AMDClient
        client = AMDClient(cookie_file=credential_file)
        result = client._call("GET", "/api/api/User/GetUserInfo")
    except Exception as exc:
        return {"status": "UNKNOWN", "error": type(exc).__name__}
    if not result.get("ok"):
        data = result.get("data") or {}
        if data.get("status") == "http_error" and data.get("http_status") in (401, 403):
            return {"status": "STALE", "error": "平台拒绝当前授权"}
        return {"status": "UNKNOWN", "error": "AMD 授权探测未得到明确结果"}
    stack = [result.get("data")]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if isinstance(node.get("IsProfileComplete"), bool):
                return {"status": "FRESH"}
            stack.extend(value for value in node.values() if isinstance(value, (dict, list)))
        elif isinstance(node, list):
            stack.extend(value for value in node if isinstance(value, (dict, list)))
    return {"status": "UNKNOWN", "error": "GetUserInfo 缺少身份确认字段"}


register_platform(PlatformSessionSpec(
    platform="amd_cn", display_name="AMD 云开发平台（国内 CN）",
    login_url="https://developer.amd.com.cn/", cookie_file="amd_cookie_file",
    probe=_probe_amd_session))
register_platform(PlatformSessionSpec(
    platform="amd", display_name="AMD CN（兼容别名）",
    login_url="https://developer.amd.com.cn/", cookie_file="amd_cookie_file",
    probe=_probe_amd_session, visible=False))
register_platform(PlatformSessionSpec(
    platform="amd_com", display_name="AMD 云开发平台（海外 COM）",
    login_url="https://devcloud.amd.com/", cookie_file="amd_com_credential",
    visible=True))
register_platform(PlatformSessionSpec(
    platform="modelscope", display_name="魔搭 ModelScope",
    login_url="https://www.modelscope.cn/", cookie_file="modelscope_api_token",
    probe=lambda _unused: _probe_modelscope_session()))
 
 
def _probe_modelscope_session():
    """ModelScope OpenAPI Token 探测；网页 Cookie 不作为 API 身份凭据。"""
    try:
        from core.session_vault import EncryptedSessionVault
        from core.modelscope_api import ModelScopeClient
        token = EncryptedSessionVault().load_api_token()
        return ModelScopeClient(token=token).whoami()
    except Exception as exc:
        return {"status": "UNKNOWN", "error": type(exc).__name__}
