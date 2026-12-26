# -*- coding: utf-8 -*-
"""云GPU开发工作台 · AMD Radeon Cloud 平台客户端（真实实现，纯标准库）。

能力：
    - 积分 / 券 / 活动 / 积分流水读取（collect_points）
    - 开实例卡（open_card）、查状态（card_status）、停卡并轮询确认（stop_card）
    - 读取 / 预置 SSH 公钥（get_ssh_key / upload_ssh_key）
    - 从状态响应解析 SSH 端点（parse_ssh_endpoint）
    - 模块自检（selftest）

传输：
    - 默认 HTTP 传输 urlopen_http：urllib.request + http.cookiejar，
      可挂 MozillaCookieJar（Netscape 格式）cookie 文件；
    - 可注入 http(method, url, body=None, headers=None) ->
      (status:int, payload_any, headers_dict)，用于离线测试，此时无需 cookie 文件。

返回结构统一为：{"ok": bool, "data": dict, "error": str, "evidence": dict}。
凭据只来自构造参数，任何返回 / 错误文本都不回显 cookie 值。
"""

import http.cookiejar as cookiejar
import json
import math
import os
import re
import time
import urllib.error
import urllib.request

DEFAULT_BASE = "https://developer.amd.com.cn"
DEFAULT_TEMPLATE_ID = 1196
DEFAULT_RESOURCE_TEMPLATE = "resource-16c55g1u"
DEFAULT_TIMEOUT = 15

_COOKIE_ERROR_HINT = (
    "未配置 amd_cookie_file：请在 config.json 中配置 amd_cookie_file"
    "（Netscape 格式 cookie 文件路径）"
)

# 积分读取端点：(响应键, 方法, 路径, 请求体)
POINTS_ENDPOINTS = (
    ("summary", "GET", "/api/api/User/GetCurrentUserDataSummary", None),
    ("user", "GET", "/api/api/User/GetUserInfo", None),
    ("voucher_config", "GET", "/api/api/User/GetLabVoucherExchangeConfig", None),
    ("activities", "GET", "/api/api/DevpointsReward/GetActivities", None),
    ("points_records", "POST", "/api/api/User/GetUserPointsRecords",
     {"PageIndex": 1, "PageSize": 20}),
)

# 积分余额候选字段（按优先级）
_POINTS_FIELDS = (
    "points", "Points", "balance", "Balance",
    "availablePoints", "AvailablePoints",
    "currentPoints", "CurrentPoints",
    "userPoints", "UserPoints",
    "usablePoints", "UsablePoints",
    "remainingPoints", "RemainingPoints",
    "pointsBalance", "PointsBalance",
    "totalPoints", "TotalPoints",
    "TotalPointsEarned", "totalPointsEarned",
)

_HOST_KEYS = ("ssh_host", "host", "ip")
_PORT_KEYS = ("ssh_port", "port")
_USER_KEYS = ("ssh_user", "user", "username")

_SSH_CMD_RE = re.compile(
    r"ssh\s+(?:([A-Za-z0-9._-]+)@)?([A-Za-z0-9._:-]+)\s+-p\s+(\d+)"
)

# 错误文本 / 响应文本里的敏感字段脱敏（Cookie / session / token 等）
_SENSITIVE_RE = re.compile(
    r"(?i)\b((?:set-)?cookie|authorization|proxy-authorization|"
    r"session(?:id)?|token|api[_-]?key|password)"
    r"[\"']?\s*[:=]\s*[\"']?[^\s,;\"'&}\]]+"
)


def _result(ok, data=None, error="", evidence=None):
    """统一四键返回。"""
    if isinstance(data, dict):
        d = data
    elif data is None:
        d = {}
    else:
        d = {"value": data}
    return {
        "ok": bool(ok),
        "data": d,
        "error": "" if ok else str(error),
        "evidence": evidence if isinstance(evidence, dict) else {},
    }


def _redact_text(text, secrets=()):
    """去掉文本里的 cookie/token 模式与已知密钥值。"""
    if not isinstance(text, str):
        text = str(text)
    for secret in secrets or ():
        if secret and len(str(secret)) >= 3:
            text = text.replace(str(secret), "[REDACTED]")
    return _SENSITIVE_RE.sub(lambda m: m.group(1) + "=[REDACTED]", text)


def _decode_body(raw):
    """bytes -> str；失败时返回空串。"""
    if isinstance(raw, (bytes, bytearray)):
        try:
            return raw.decode("utf-8", errors="replace")
        except Exception:
            return ""
    if isinstance(raw, str):
        return raw
    return ""


def _maybe_json(text):
    """尽力把响应文本解析为 JSON，失败则原样返回文本。"""
    if not isinstance(text, str):
        return text
    stripped = text.strip()
    if not stripped:
        return ""
    try:
        return json.loads(stripped)
    except ValueError:
        return text


def urlopen_http(method, url, headers=None, body_json=None, timeout=15,
                 opener=None, cookie_file=None):
    """默认 HTTP 传输：返回 (status:int, data:Any, error:str)。

    - opener 可传入已挂 HTTPCookieProcessor 的 opener；
    - cookie_file 为 Netscape 格式 cookie 文件路径；给出空值或加载失败时
      返回配置缺失错误（status=0, data=None, error=...）；
    - 网络异常不外抛，统一折成 (0, None, 错误文本)。
    """
    if opener is None:
        if not cookie_file or not str(cookie_file).strip():
            return (0, None, _COOKIE_ERROR_HINT)
        path = os.path.expanduser(str(cookie_file))
        try:
            jar = cookiejar.MozillaCookieJar(path)
            jar.load(ignore_discard=True, ignore_expires=True)
        except Exception as exc:
            return (0, None, "cookie 文件加载失败: %s" % type(exc).__name__)
        opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(jar)
        )

    hdrs = dict(headers or {})
    data = None
    if body_json is not None:
        data = json.dumps(body_json, ensure_ascii=False).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")

    req = urllib.request.Request(url, data=data, headers=hdrs,
                                 method=str(method).upper())
    try:
        with opener.open(req, timeout=timeout) as resp:
            status = getattr(resp, "status", None)
            if status is None:
                status = resp.getcode()
            text = _decode_body(resp.read())
            return (int(status), _maybe_json(text), "")
    except urllib.error.HTTPError as exc:
        text = _decode_body(exc.read())
        err = "HTTP %d" % exc.code
        if text.strip():
            err += ": " + text.strip()[:500]
        return (int(exc.code), _maybe_json(text), err)
    except Exception as exc:  # URLError / socket.timeout / OSError ...
        return (0, None, "%s: %s" % (type(exc).__name__, exc))


def _iter_nodes(payload):
    """广度优先遍历嵌套 dict / list，产出每个 dict（防环上限）。"""
    queue = [payload]
    seen = 0
    while queue:
        node = queue.pop(0)
        seen += 1
        if seen > 5000:
            break
        if isinstance(node, dict):
            yield node
            for value in node.values():
                if isinstance(value, (dict, list)):
                    queue.append(value)
        elif isinstance(node, list):
            for item in node:
                if isinstance(item, (dict, list)):
                    queue.append(item)


def _iter_dicts(payload):
    return _iter_nodes(payload)


def _iter_strings(payload):
    if isinstance(payload, str):
        yield payload
    elif isinstance(payload, dict):
        for value in payload.values():
            for s in _iter_strings(value):
                yield s
    elif isinstance(payload, list):
        for item in payload:
            for s in _iter_strings(item):
                yield s


def _as_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            num = float(text)
        except ValueError:
            return None
        if num.is_integer():
            return int(num)
        return num
    return None


def _extract_points(responses):
    """从有序响应列表 [(source_key, payload), ...] 里解析积分余额。"""
    for source, payload in responses:
        for field in _POINTS_FIELDS:
            for node in _iter_nodes(payload):
                if field in node:
                    value = _as_number(node.get(field))
                    if value is not None:
                        return value, field, source
    return None, "", ""


def _as_port(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 < value < 65536 else None
    if isinstance(value, str) and value.strip().isdigit():
        num = int(value.strip())
        return num if 0 < num < 65536 else None
    return None


def _pick_host(node):
    for key in _HOST_KEYS:
        value = node.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _pick_port(node):
    for key in _PORT_KEYS:
        if key in node:
            port = _as_port(node.get(key))
            if port is not None:
                return port
    return None


def _pick_user(node):
    for key in _USER_KEYS:
        value = node.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def parse_ssh_endpoint(status_json):
    """从状态响应里提取 SSH 端点，返回 {"host","port","user"} 或 None。

    支持：
      - 字段：ssh_host / host / ip + ssh_port / port + user（缺省 root，缺省端口 22）
      - 字符串内 "ssh root@HOST -p PORT" 模式
    """
    data = status_json
    if isinstance(data, str):
        text = data.strip()
        if not text:
            return None
        parsed = _maybe_json(text)
        if isinstance(parsed, str):
            m = _SSH_CMD_RE.search(parsed)
            if m:
                return {"host": m.group(2), "port": int(m.group(3)),
                        "user": m.group(1) or "root"}
            return None
        data = parsed

    # 1) 字符串里的 ssh 命令模式
    for text in _iter_strings(data):
        m = _SSH_CMD_RE.search(text)
        if m:
            return {"host": m.group(2), "port": int(m.group(3)),
                    "user": m.group(1) or "root"}

    # 2) 字段形式：优先 host + port 同字典，其次只有 host（端口默认 22）
    host_only = None
    for node in _iter_dicts(data):
        host = _pick_host(node)
        if not host:
            continue
        port = _pick_port(node)
        user = _pick_user(node) or "root"
        if port is not None:
            return {"host": host, "port": port, "user": user}
        if host_only is None:
            host_only = {"host": host, "port": 22, "user": user}
    return host_only


def _validate_public_key(public_key):
    """校验 SSH 公钥格式；返回 (ok, error)。"""
    if not isinstance(public_key, str) or not public_key.strip():
        return False, "SSH 公钥为空"
    key = public_key.strip()
    if "\n" in key or "\r" in key:
        return False, "SSH 公钥须为单行"
    if not key.startswith("ssh-"):
        return False, "SSH 公钥须以 ssh- 开头（如 ssh-ed25519 ...）"
    parts = key.split()
    if len(parts) < 2:
        return False, "SSH 公钥缺少密钥体"
    if not parts[0].startswith("ssh-") or len(parts[0]) <= 4:
        return False, "SSH 公钥类型非法"
    return True, ""


class AMDClient(object):
    """AMD Radeon Cloud 平台客户端（纯标准库，可注入传输）。"""

    def __init__(self, base_url=DEFAULT_BASE, cookie_file=None, http=None,
                 timeout=15, sleep=None, cookie_jar=None):
        base = base_url if base_url else DEFAULT_BASE
        self.base_url = str(base).rstrip("/")
        self.timeout = timeout
        self._sleep = sleep if callable(sleep) else time.sleep
        self._transport = None
        self._opener = None
        self._secrets = []
        self._config_error = ""
        self._config_status = ""


        if cookie_jar is not None and cookie_file:
            self._config_status = "cookie_error"
            self._config_error = "cookie_jar 与 cookie_file 不能同时配置"
            return

        if cookie_jar is not None and not isinstance(cookie_jar, cookiejar.CookieJar):
            self._config_status = "cookie_error"
            self._config_error = "cookie_jar 类型无效"
            return

        if http is not None:
            self._transport = http
            # 注入式传输自行负责请求发送；这里只读取 Cookie 值用于错误文本脱敏。
            jar = cookie_jar
            if jar is None and cookie_file:
                try:
                    jar = cookiejar.MozillaCookieJar(
                        os.path.expanduser(str(cookie_file))
                    )
                    jar.load(ignore_discard=True, ignore_expires=True)
                except Exception:
                    jar = None
            if jar is not None:
                self._secrets = [c.value for c in jar if c.value]
            return

        if cookie_jar is None and not cookie_file:
            self._config_status = "not_configured"
            self._config_error = _COOKIE_ERROR_HINT
            return

        path = os.path.expanduser(str(cookie_file)) if cookie_file else ""
        try:
            jar = cookie_jar
            if jar is None:
                jar = cookiejar.MozillaCookieJar(path)
                jar.load(ignore_discard=True, ignore_expires=True)
            self._secrets = [c.value for c in jar if c.value]
            self._opener = urllib.request.build_opener(
                urllib.request.HTTPCookieProcessor(jar)
            )
            self._transport = self._default_http
        except Exception as exc:
            self._config_status = "cookie_error"
            source = "cookie jar" if cookie_jar is not None else "cookie 文件"
            self._config_error = (
                "%s 加载失败: %s" % (source, type(exc).__name__)
            )

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------

    def _redact(self, text):
        return _redact_text(text, self._secrets)

    def _default_http(self, method, url, body=None, headers=None):
        """把 urlopen_http 适配成注入式 http 三元组协议。"""
        status, data, err = urlopen_http(
            method, url, headers=headers, body_json=body,
            timeout=self.timeout, opener=self._opener,
        )
        resp_headers = {"error": err} if err else {}
        return (status, data, resp_headers)

    def _error_excerpt(self, payload, limit=300):
        try:
            if isinstance(payload, str):
                text = payload
            elif isinstance(payload, (dict, list)):
                text = json.dumps(payload, ensure_ascii=False, default=str)
            elif payload is None:
                text = ""
            else:
                text = str(payload)
        except Exception:
            text = ""
        text = self._redact(text).strip()
        if len(text) > limit:
            text = text[:limit] + "..."
        return text

    def _call(self, method, path, body=None):
        method = str(method).upper()
        path = str(path)
        evidence = {"method": method, "path": path}

        if self._config_error:
            evidence["reason"] = self._config_status
            return _result(False, {"status": self._config_status},
                           self._redact(self._config_error), evidence)

        url = self.base_url + path
        headers = {
            "Accept": "application/json",
            "Referer": self.base_url + "/",
            "Origin": self.base_url,
            "User-Agent": "forge-amd-client/1.0",
        }
        if body is not None:
            headers["Content-Type"] = "application/json"

        started = time.monotonic()
        try:
            ret = self._transport(method, url, body=body, headers=headers)
            if isinstance(ret, tuple) and len(ret) >= 3:
                status, payload, resp_headers = ret[0], ret[1], ret[2]
            elif isinstance(ret, tuple) and len(ret) == 2:
                status, payload, resp_headers = ret[0], ret[1], {}
            else:
                raise ValueError("http transport must return (status, payload, headers)")
        except Exception as exc:
            evidence["elapsed_ms"] = round((time.monotonic() - started) * 1000.0, 2)
            msg = self._redact("%s: %s" % (type(exc).__name__, exc))
            return _result(False, {"status": "network_error"},
                           "网络异常: " + msg, evidence)

        evidence["elapsed_ms"] = round((time.monotonic() - started) * 1000.0, 2)
        resp_headers = resp_headers if isinstance(resp_headers, dict) else {}
        try:
            status = int(status)
        except (TypeError, ValueError):
            status = 0
        evidence["http_status"] = status

        if isinstance(payload, (bytes, bytearray)):
            payload = payload.decode("utf-8", errors="replace")

        if status == 0:
            err_text = resp_headers.get("error") or "network error"
            return _result(False, {"status": "network_error"},
                           "网络异常: " + self._redact(str(err_text)), evidence)

        if status < 200 or status >= 300:
            excerpt = self._error_excerpt(payload)
            msg = "HTTP %d: %s" % (status, excerpt) if excerpt else "HTTP %d" % status
            data = {
                "status": "http_error",
                "http_status": status,
                "error_excerpt": excerpt,
            }
            return _result(False, data, msg, evidence)

        if isinstance(payload, str):
            text = payload.strip()
            if not text:
                payload = {}
            else:
                try:
                    payload = json.loads(text)
                except ValueError:
                    return _result(
                        False,
                        {"status": "invalid_json", "http_status": status},
                        "响应不是合法 JSON",
                        evidence,
                    )

        if isinstance(payload, dict):
            data = payload
        elif isinstance(payload, list):
            data = {"items": payload}
        else:
            data = {"value": payload}

        # H2 修复：2xx 也可能是业务失败（平台返回 success=false / code!=0）。
        # 识别不了（字段缺失）保持原行为，不能瞎判；有明确失败信号才判红。
        biz_error = _business_error(data)
        if biz_error:
            evidence["business_error"] = True
            return _result(False, {"status": "business_error", "http_status": status,
                                   "error_excerpt": biz_error[:300]}, biz_error, evidence)
        return _result(True, data, "", evidence)

    # ------------------------------------------------------------------
    # 公开 API
    # ------------------------------------------------------------------

    def collect_points(self):
        """读取积分 / 券 / 活动 / 积分流水，并尽力解析积分余额。"""
        if self._config_error:
            return _result(False, {"status": self._config_status},
                           self._redact(self._config_error),
                           {"endpoints": [], "elapsed_ms": 0.0})

        started = time.monotonic()
        data = {"status": "ok", "data_json": {}}
        endpoints_ev = []
        failures = []
        ordered = []

        for key, method, path, body in POINTS_ENDPOINTS:
            res = self._call(method, path, body)
            ev = res.get("evidence") or {}
            endpoints_ev.append({
                "key": key,
                "method": method,
                "path": path,
                "http_status": ev.get("http_status"),
                "elapsed_ms": ev.get("elapsed_ms", 0.0),
                "ok": bool(res.get("ok")),
            })
            if res["ok"]:
                data[key] = res["data"]
                data["data_json"][key] = res["data"]
                ordered.append((key, res["data"]))
            else:
                failures.append("%s: %s" % (key, res["error"]))
                data[key] = None
                data[key + "_error"] = res["error"]

        balance, field, source = _extract_points(ordered)
        data["points_balance"] = balance
        data["points"] = balance
        data["points_field"] = field
        data["points_source"] = source

        total_ms = round((time.monotonic() - started) * 1000.0, 2)
        evidence = {
            "endpoints": endpoints_ev,
            "elapsed_ms": total_ms,
            "points_field": field,
            "points_source": source,
        }
        if failures:
            data["status"] = "partial" if ordered else "error"
            return _result(False, data, self._redact("; ".join(failures)), evidence)
        return _result(True, data, "", evidence)

    def open_card(self, template_id=DEFAULT_TEMPLATE_ID,
                  resource_template=DEFAULT_RESOURCE_TEMPLATE):
        """POST /radeon/api/notebook/request 开实例卡。"""
        body = {
            "pod_type": "one-click",
            "resource_template": resource_template,
            "instance_type": "jupyter",
            "use_pvc": True,
            "ssh_enabled": True,
            "template_id": template_id,
        }
        res = self._call("POST", "/radeon/api/notebook/request", body)
        ev = dict(res.get("evidence") or {})
        ev["request_body"] = dict(body)
        data = dict(res.get("data") or {})
        data["request_body"] = dict(body)
        if res["ok"]:
            data["response"] = res["data"]
        return _result(res["ok"], data, res["error"], ev)

    def card_status(self):
        """GET /radeon/api/notebook/status 查询实例卡状态。"""
        res = self._call("GET", "/radeon/api/notebook/status")
        if not res["ok"]:
            return res
        raw = res["data"]
        data = dict(raw) if isinstance(raw, dict) else {"value": raw}
        data["response"] = raw
        return _result(True, data, "", res["evidence"])

    def stop_card(self, poll_interval=3.0, timeout=120.0):
        """DELETE 当前实例卡，并轮询 card_status 直到 not_found / 空实例。"""
        try:
            interval = float(poll_interval)
        except (TypeError, ValueError):
            interval = 3.0
        try:
            total_timeout = float(timeout)
        except (TypeError, ValueError):
            total_timeout = 120.0
        if interval < 0:
            interval = 0.0

        started = time.monotonic()
        evidence = {
            "polls": 0,
            "poll_interval": interval,
            "timeout": total_timeout,
            "elapsed_s": 0.0,
        }

        res = self._call("DELETE", "/radeon/api/notebook/current")
        if not res["ok"]:
            ev = dict(res.get("evidence") or {})
            ev.update(evidence)
            res["evidence"] = ev
            return res

        evidence["http_status"] = res["evidence"].get("http_status")

        if interval > 0:
            max_polls = max(1, int(math.ceil(max(total_timeout, 0.0) / interval)))
        else:
            max_polls = 1

        sleeps = 0
        polls = 0
        last_state = ""
        last_error = ""
        last_payload = None

        for index in range(max_polls):
            if index > 0 and interval > 0:
                self._sleep(interval)
                sleeps += 1
            sres = self.card_status()
            polls += 1
            if not sres["ok"]:
                # 平台无实例时 status 常返回 404 + not_found：按停止完成处理
                http_status = (sres.get("evidence") or {}).get("http_status")
                if http_status == 404 and _contains_not_found(sres.get("data")):
                    evidence["polls"] = polls
                    evidence["elapsed_s"] = round(sleeps * interval, 3)
                    evidence["elapsed_ms"] = round(
                        (time.monotonic() - started) * 1000.0, 2
                    )
                    data = {
                        "status": "not_found",
                        "deleted": True,
                        "last_status": "not_found",
                        "last_response": sres.get("data"),
                    }
                    return _result(True, data, "", evidence)
                last_error = sres["error"]
                last_state = ""
                continue
            payload = sres["data"].get("response", sres["data"])
            last_payload = payload
            last_state = _extract_status(payload)
            if _is_gone(payload):
                evidence["polls"] = polls
                evidence["elapsed_s"] = round(sleeps * interval, 3)
                evidence["elapsed_ms"] = round(
                    (time.monotonic() - started) * 1000.0, 2
                )
                data = {
                    "status": "not_found",
                    "deleted": True,
                    "last_status": last_state,
                    "last_response": payload,
                }
                return _result(True, data, "", evidence)

        evidence["polls"] = polls
        evidence["elapsed_s"] = round(sleeps * interval, 3)
        evidence["elapsed_ms"] = round((time.monotonic() - started) * 1000.0, 2)
        data = {
            "status": last_state or "unknown",
            "deleted": False,
            "last_status": last_state,
            "last_error": last_error,
            "last_response": last_payload,
        }
        error = "停止超时：轮询 %d 次仍未确认实例结束（最后状态: %s）" % (
            polls, last_state or "unknown",
        )
        return _result(False, data, error, evidence)

    def get_ssh_key(self):
        """GET /radeon/api/profile/ssh-key 读取已预置 SSH 公钥。"""
        res = self._call("GET", "/radeon/api/profile/ssh-key")
        if not res["ok"]:
            return res
        raw = res["data"]
        data = dict(raw) if isinstance(raw, dict) else {"value": raw}
        data["response"] = raw
        return _result(True, data, "", res["evidence"])

    def upload_ssh_key(self, public_key):
        """POST /radeon/api/profile/ssh-key 预置 SSH 公钥（先本地校验）。"""
        key = public_key.strip() if isinstance(public_key, str) else ""
        valid, err = _validate_public_key(key)
        if not valid:
            return _result(
                False,
                {"status": "invalid_public_key"},
                err,
                {"method": "POST", "path": "/radeon/api/profile/ssh-key",
                 "sent": False},
            )
        res = self._call("POST", "/radeon/api/profile/ssh-key",
                         {"ssh_public_key": key})
        if not res["ok"]:
            return res
        raw = res["data"]
        data = dict(raw) if isinstance(raw, dict) else {"value": raw}
        data["response"] = raw
        data["ssh_public_key"] = key
        return _result(True, data, "", res["evidence"])

    @staticmethod
    def parse_ssh_endpoint(status_json):
        """静态别名：解析状态响应里的 SSH 端点。"""
        return parse_ssh_endpoint(status_json)


def _extract_status(payload):
    """从状态响应里提取状态字符串。"""
    if isinstance(payload, dict):
        for key in ("status", "Status", "state", "State"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
            if isinstance(value, dict):
                for inner_key in ("status", "Status", "state", "phase",
                                  "StatusText", "statusText"):
                    inner = value.get(inner_key)
                    if isinstance(inner, str) and inner.strip():
                        return inner.strip()
        for container in ("response", "data", "Data", "notebook", "Notebook",
                          "instance", "instance_info", "result"):
            if container in payload and isinstance(payload[container], (dict, list)):
                inner = _extract_status(payload[container])
                if inner:
                    return inner
    elif isinstance(payload, list):
        for item in payload:
            inner = _extract_status(item)
            if inner:
                return inner
    return ""


def _business_error(payload):
    """从 2xx 响应体识别平台业务失败。返回错误原文（非空=失败）；无明确失败信号返回空串。

    纪律（不假绿也不假红）：
      - success 明确为 False → 失败；success 明确为 True → 不判失败；
      - success 缺失时看数字 code：非 0/200 → 失败；
      - 字段都不存在（接口未承诺）→ 不判失败，保持原行为。
    """
    if not isinstance(payload, dict):
        return ""
    msg = ""
    for key in ("message", "Message", "msg", "error", "errorMessage", "ErrorMessage", "detail"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip() and value.strip().lower() not in ("ok", "success"):
            msg = value.strip()
            break
    success = payload.get("success", payload.get("Success"))
    if isinstance(success, bool):
        return (msg or "平台返回 success=false") if success is False else ""
    if isinstance(success, str):
        flag = success.strip().lower()
        if flag in ("false", "0", "fail", "failed", "error"):
            return msg or ("平台返回 success=%s" % success)
        if flag in ("true", "1", "ok", "success"):
            return ""
    code = payload.get("code", payload.get("Code"))
    if isinstance(code, int) and not isinstance(code, bool) and code not in (0, 200):
        return msg or ("平台返回 code=%d" % code)
    return ""


def _contains_not_found(payload):
    if isinstance(payload, str):
        text = payload.lower()
        return "not_found" in text or "not found" in text
    if isinstance(payload, dict):
        return any(_contains_not_found(v) for v in payload.values())
    if isinstance(payload, list):
        return any(_contains_not_found(v) for v in payload)
    return False


def _is_gone(payload):
    """判定停卡完成：状态 not_found 或实例为空。"""
    if payload is None:
        return True
    if isinstance(payload, str):
        text = payload.strip().lower()
        if not text:
            return True
        return ("not_found" in text) or ("not found" in text) or (text == "{}")
    if isinstance(payload, (list, tuple)):
        return len(payload) == 0
    if not isinstance(payload, dict):
        return False
    if not payload:
        return True

    core = payload
    if isinstance(payload.get("response"), (dict, list)):
        core = payload["response"]
        if isinstance(core, dict) and not core:
            return True

    status = _extract_status(core)
    normalized = status.strip().lower().replace("-", "_").replace(" ", "_")
    if normalized == "not_found":
        return True
    if _contains_not_found(core):
        return True
    # H2 修复：不再凭「没有实例标志键」就判已释放。
    # 陌生信封（如 {"uuid":..., "phase":"Running"}）必须继续轮询到超时，
    # 绝不把「识别不了」当成「已经停了」。只有显式 not_found / 空实例才判真。
    return False


def selftest():
    """模块自检（离线，注入假 http）：返回统一四键 dict。"""
    checks = []

    def check(name, cond):
        checks.append((name, bool(cond)))

    def http_ok(method, url, body=None, headers=None):
        return (200, {"status": "ok", "Points": 7}, {})

    res = AMDClient(base_url="http://selftest.invalid", http=http_ok)._call("GET", "/x")
    check("call_ok_json", res["ok"] and res["data"].get("Points") == 7)

    def http_text(method, url, body=None, headers=None):
        return (200, '{"status": "ok", "points": 3}', {})

    res = AMDClient(base_url="http://selftest.invalid", http=http_text)._call("GET", "/x")
    check("call_parse_text_json", res["ok"] and res["data"].get("points") == 3)

    def http_500(method, url, body=None, headers=None):
        return (500, {"error": "Cookie: session=SECRET_SELFTEST"}, {})

    res = AMDClient(base_url="http://selftest.invalid", http=http_500)._call("GET", "/x")
    blob = json.dumps(res, ensure_ascii=False)
    check("http_500_fail", (not res["ok"]) and "500" in res["error"])
    check("http_500_no_cookie", "SECRET_SELFTEST" not in blob)

    def http_boom(method, url, body=None, headers=None):
        raise OSError("boom")

    res = AMDClient(base_url="http://selftest.invalid", http=http_boom)._call("GET", "/x")
    check("network_exception_fail", (not res["ok"]) and "boom" in res["error"])

    res = AMDClient(cookie_file=None, http=None).card_status()
    check("not_configured", (not res["ok"])
          and res["data"].get("status") == "not_configured"
          and "amd_cookie_file" in res["error"])

    calls = []

    def http_record(method, url, body=None, headers=None):
        calls.append((method, url, body))
        return (200, {"ok": True}, {})

    client = AMDClient(base_url="http://selftest.invalid", http=http_record)
    res = client.upload_ssh_key("not-a-key")
    check("ssh_key_invalid_no_request", (not res["ok"]) and not calls)
    key = "ssh-" + "ed25519 " + "AAAAC3" + "NzaC1lZDI1NTE5" + "AAAAITestKey self"
    res = client.upload_ssh_key(key)
    check("ssh_key_valid_post",
          res["ok"] and bool(calls) and calls[-1][0] == "POST"
          and calls[-1][2] == {"ssh_public_key": key})

    ep = parse_ssh_endpoint({"ssh_host": "10.0.0.1", "ssh_port": 2222})
    check("parse_endpoint_fields",
          ep == {"host": "10.0.0.1", "port": 2222, "user": "root"})
    ep = parse_ssh_endpoint({"message": "ssh root@10.0.0.2 -p 30022"})
    check("parse_endpoint_command",
          ep == {"host": "10.0.0.2", "port": 30022, "user": "root"})

    state = {"polls": 0}
    sleeps = []

    def http_stop(method, url, body=None, headers=None):
        if method == "DELETE":
            return (200, {"status": "deleting"}, {})
        if method == "GET":
            state["polls"] += 1
            if state["polls"] == 1:
                return (200, {"status": "running"}, {})
            return (200, {"status": "not_found"}, {})
        return (404, {"detail": "not found"}, {})

    client = AMDClient(base_url="http://selftest.invalid", http=http_stop,
                       sleep=sleeps.append)
    res = client.stop_card(poll_interval=3.0, timeout=30.0)
    check("stop_card_polls",
          res["ok"] and res["evidence"].get("polls") == 2 and sleeps == [3.0])

    total = len(checks)
    passed = sum(1 for _, ok in checks if ok)
    lines = [("PASS " if ok else "FAIL ") + name for name, ok in checks]
    return _result(
        passed == total,
        {"passed": passed, "total": total, "lines": lines},
        "" if passed == total else "selftest failed: %d/%d" % (passed, total),
        {"passed": passed, "total": total},
    )


if __name__ == "__main__":
    print(json.dumps(selftest(), ensure_ascii=False, indent=2))
