# -*- coding: utf-8 -*-
"""ComfyUI 客户端（纯标准库）。

面向 W7900D 上 ComfyUI 的标准节点命名：
  CheckpointLoaderSimple / CLIPTextEncode / KSampler / EmptyLatentImage /
  VAEDecode / SaveImage / LoadImage / WanImageToVideo / SaveWEBM

模板文件（``assets/workflows/t2i.json``、``assets/workflows/i2v.json``）里节点 id 与本模块
常量 ``NODE_IDS`` / ``VIDEO_NODE_IDS`` 一致；若实例的节点 id / 类名不同，需按模板改
（i2v 模板的 ``_meta.note`` 给出提示，ComfyUI 的 ``GET /object_info`` 可列出实例实际节点）。

所有对外方法返回统一信封::

    {"ok": bool, "data": {...}, "error": str, "evidence": {...}}

失败时 ``data`` 至少含 ``{"status": "UNKNOWN"}``，绝不假报成功。
``download_view`` 例外：直接返回 bytes，失败抛 ``ComfyError``。
"""
import json
import math
import mimetypes
import os
import shutil
import struct
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

DEFAULT_BASE = "http://127.0.0.1:8188"

# L13：图生视频默认模型必须是视频 checkpoint，不能沿用文生图 model。
# 具体文件名随实例部署而变（未实测），由 config.video_model / 调用方 model 覆盖；
# 这里的默认仅保证语义正确（视频类），不假报某个精确文件名已验证。
DEFAULT_VIDEO_MODEL = "wan2.2_i2v_fp8.safetensors"

# 仓库根：本文件位于 <repo>/core/comfy.py
_REPO_ROOT = Path(__file__).resolve().parent.parent
_WORKFLOWS_DIR = _REPO_ROOT / "assets" / "workflows"

# t2i.json 的节点 id 约定
NODE_IDS = {
    "ckpt": "1",
    "positive": "2",
    "negative": "3",
    "sampler": "4",
    "latent": "5",
    "decode": "6",
    "save": "7",
}
# i2v.json 的节点 id 约定
VIDEO_NODE_IDS = {
    "image": "1",
    "ckpt": "2",
    "positive": "3",
    "negative": "4",
    "i2v": "5",
    "sampler": "6",
    "decode": "7",
    "save": "8",
}

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

# ffprobe 查找顺序：环境变量 FFPROBE_PATH（客户机自定义装法）→ PATH → 常见路径。
# 不写死任何一台机器的绝对路径。
FFPROBE_CANDIDATES = (
    os.environ.get("FFPROBE_PATH", ""),
    "/usr/bin/ffprobe",
    "/usr/local/bin/ffprobe",
    "C:\\ffmpeg\\bin\\ffprobe.exe",
)

_VIDEO_EXTS = (".mp4", ".webm", ".gif", ".webp")


class ComfyError(Exception):
    """ComfyUI 调用失败。``status`` 为 HTTP 状态码（网络不可达为 0）。"""

    def __init__(self, message, status=0, evidence=None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.evidence = evidence or {}


def _now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _decode_json(payload):
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8", errors="replace")
    if not payload:
        return None
    return json.loads(payload)


def _atomic_write_bytes(path, data):
    """原子写：同目录临时文件 + fsync + os.replace。返回最终路径字符串。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_comfy_", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, str(path))
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return str(path)


def _safe_stem(text, default="out"):
    """把任意字符串收成可做文件名的一段。"""
    text = str(text or "").strip()
    keep = []
    for ch in text:
        if ch.isalnum() or ch in ("-", "_", "."):
            keep.append(ch)
        else:
            keep.append("_")
    out = "".join(keep).strip("._") or default
    return out[:64]


def parse_png_header(data):
    """解析 PNG 头，返回 (width, height)；非 PNG 返回 None。"""
    if not isinstance(data, (bytes, bytearray)):
        return None
    if len(data) < 24 or bytes(data[:8]) != PNG_SIGNATURE:
        return None
    if bytes(data[12:16]) != b"IHDR":
        return None
    width, height = struct.unpack(">II", bytes(data[16:24]))
    return width, height


def sniff_video_format(data, filename=""):
    """按字节头判视频/动图容器格式：mp4 / webp / gif / webm / unknown。"""
    data = bytes(data[:64]) if data else b""
    if len(data) >= 12 and data[4:8] == b"ftyp":
        return "mp4"
    if len(data) >= 12 and data[0:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"\x1a\x45\xdf\xa3":
        return "webm"
    ext = os.path.splitext(str(filename or ""))[1].lower().lstrip(".")
    if ext in ("mp4", "webp", "gif", "webm"):
        return ext
    return "unknown"


def find_ffprobe():
    """优先 PATH 里的 ffprobe，其次常见路径。找不到返回 None。"""
    found = shutil.which("ffprobe")
    if found:
        return found
    for candidate in FFPROBE_CANDIDATES:
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def probe_video(path, filename=""):
    """用 ffprobe 读视频时长/分辨率；ffprobe 缺失时只按字节头判格式。"""
    info = {
        "ffprobe_available": False,
        "ffprobe_path": "",
        "format": "unknown",
        "width": "UNKNOWN",
        "height": "UNKNOWN",
        "duration": "UNKNOWN",
    }
    try:
        with open(path, "rb") as fh:
            head = fh.read(64)
    except OSError as exc:
        info["error"] = "%s: %s" % (type(exc).__name__, exc)
        return info
    info["format"] = sniff_video_format(head, filename)

    exe = find_ffprobe()
    if not exe:
        return info
    info["ffprobe_available"] = True
    info["ffprobe_path"] = exe
    try:
        proc = subprocess.run(
            [
                exe, "-v", "error", "-print_format", "json",
                "-show_format", "-show_streams", str(path),
            ],
            capture_output=True, timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        info["error"] = "%s: %s" % (type(exc).__name__, exc)
        return info
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        info["error"] = "ffprobe rc=%d: %s" % (proc.returncode, err[-400:])
        return info
    try:
        parsed = json.loads(proc.stdout.decode("utf-8", errors="replace") or "{}")
    except ValueError as exc:
        info["error"] = "ffprobe json: %s" % exc
        return info

    streams = parsed.get("streams") or []
    for stream in streams:
        if stream.get("codec_type") == "video":
            if stream.get("width"):
                info["width"] = int(stream["width"])
            if stream.get("height"):
                info["height"] = int(stream["height"])
            if stream.get("duration") not in (None, "N/A"):
                try:
                    info["duration"] = float(stream["duration"])
                except (TypeError, ValueError):
                    pass
            if stream.get("codec_name"):
                info["codec"] = stream["codec_name"]
            break
    fmt = parsed.get("format") or {}
    if fmt.get("duration") not in (None, "N/A"):
        try:
            info["duration"] = float(fmt["duration"])
        except (TypeError, ValueError):
            pass
    if fmt.get("format_name"):
        info["format_name"] = fmt["format_name"]
        if info["format"] == "unknown":
            first = str(fmt["format_name"]).split(",")[0]
            if "mp4" in fmt["format_name"]:
                info["format"] = "mp4"
            elif "webm" in fmt["format_name"]:
                info["format"] = "webm"
            elif "gif" in fmt["format_name"]:
                info["format"] = "gif"
            elif "webp" in fmt["format_name"]:
                info["format"] = "webp"
            elif first:
                info["format"] = first
    return info


def _collect_output_files(outputs):
    """从 history.outputs 里收集带 filename 的文件项（按节点 id 排序，确定性）。"""
    files = []
    if not isinstance(outputs, dict):
        return files

    def _node_key(key):
        text = str(key)
        return (0, int(text), "") if text.isdigit() else (1, 0, text)

    for node_id in sorted(outputs.keys(), key=_node_key):
        node_out = outputs[node_id]
        if not isinstance(node_out, dict):
            continue
        for _key, items in sorted(node_out.items()):
            if not isinstance(items, list):
                continue
            for item in items:
                if isinstance(item, dict) and item.get("filename"):
                    entry = dict(item)
                    entry.setdefault("type", "output")
                    entry.setdefault("subfolder", "")
                    entry["_node_id"] = str(node_id)
                    files.append(entry)
    return files


def _fetch_outputs_from_history(data, prompt_id):
    """从 /history/<id> 响应里取该 prompt 的 outputs dict（无则 None）。"""
    if not isinstance(data, dict):
        return None
    entry = data.get(prompt_id)
    if entry is None:
        # 兼容直接把单条 history 条目平铺返回的实例
        if "outputs" in data:
            entry = data
        else:
            return None
    if not isinstance(entry, dict):
        return None
    outputs = entry.get("outputs")
    if isinstance(outputs, dict) and outputs:
        return outputs
    return None


class ComfyClient:
    """ComfyUI HTTP 客户端。

    参数
    ----
    base_url : str
        形如 ``http://127.0.0.1:8188``。
    timeout : float
        单次 HTTP 请求超时（秒）。
    http : callable | None
        注入式传输层：``http(method, url, body_bytes_or_None, headers_dict=None)
        -> (status:int, payload:bytes, headers:dict)``；默认用 urllib.request 发真实请求。
        传输层抛异常时本类归一成 status=0，不向上抛。
    sleep : callable | None
        轮询等待函数，默认 ``time.sleep``；测试可注入。
    clock : callable | None
        单调时钟，默认 ``time.monotonic``；测试可与 sleep 一起注入做超时用例。
    """

    def __init__(self, base_url=DEFAULT_BASE, timeout=30.0, http=None, sleep=None, clock=None):
        base = (base_url or DEFAULT_BASE).strip()
        self.base_url = base.rstrip("/")
        if isinstance(timeout, bool):
            raise ValueError("timeout must be a finite positive number")
        try:
            self.timeout = float(timeout)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("timeout must be a finite positive number") from exc
        if not math.isfinite(self.timeout) or self.timeout <= 0:
            raise ValueError("timeout must be a finite positive number")
        self._http = http if http is not None else self._default_http
        self._sleep = sleep if sleep is not None else time.sleep
        self._clock = clock if clock is not None else time.monotonic

    # ------------------------------------------------------------------ transport
    def _default_http(self, method, url, body=None, headers=None):
        req = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.status, resp.read(), dict(resp.headers.items())
        except urllib.error.HTTPError as exc:
            try:
                payload = exc.read()
            except Exception:
                payload = b""
            hdrs = dict(exc.headers.items()) if exc.headers else {}
            return exc.code, payload, hdrs

    def _request(self, method, path, body=None, headers=None):
        url = self.base_url + path
        try:
            result = self._http(method, url, body, headers)
        except Exception as exc:  # 传输层异常 → status 0
            err = "%s: %s" % (type(exc).__name__, exc)
            return 0, b"", {"_error": err}, url
        try:
            status, payload, resp_headers = result
        except Exception as exc:
            err = "bad http result %r: %s" % (type(exc).__name__, exc)
            return 0, b"", {"_error": err}, url
        if payload is None:
            payload = b""
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        resp_headers = dict(resp_headers or {})
        return int(status), payload, resp_headers, url

    def _get_json(self, path):
        status, payload, headers, url = self._request("GET", path, None, {"Accept": "application/json"})
        evidence = {"url": url, "status": status, "at": _now_iso(), "bytes": len(payload or b"")}
        if status == 0:
            err = headers.get("_error") or "http status 0 (unreachable)"
            return False, None, err, evidence
        if not (200 <= status < 300):
            text = (payload or b"")[:300].decode("utf-8", errors="replace")
            evidence["body_head"] = text
            return False, None, "HTTP %d from %s: %s" % (status, url, text), evidence
        try:
            data = _decode_json(payload)
        except ValueError as exc:
            evidence["body_head"] = (payload or b"")[:300].decode("utf-8", errors="replace")
            return False, None, "invalid JSON from %s: %s" % (url, exc), evidence
        return True, data, "", evidence

    def _post_json(self, path, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        status, payload, headers, url = self._request(
            "POST", path, body,
            {"Content-Type": "application/json", "Accept": "application/json"},
        )
        evidence = {"url": url, "status": status, "at": _now_iso(), "request_bytes": len(body),
                    "response_bytes": len(payload or b"")}
        if status == 0:
            err = headers.get("_error") or "http status 0 (unreachable)"
            return False, None, err, evidence
        if not (200 <= status < 300):
            text = (payload or b"")[:500].decode("utf-8", errors="replace")
            evidence["body_head"] = text
            return False, None, "HTTP %d from %s: %s" % (status, url, text), evidence
        try:
            data = _decode_json(payload)
        except ValueError as exc:
            evidence["body_head"] = (payload or b"")[:300].decode("utf-8", errors="replace")
            return False, None, "invalid JSON from %s: %s" % (url, exc), evidence
        return True, data, "", evidence

    def _post_bytes(self, path, body, headers):
        status, payload, resp_headers, url = self._request("POST", path, body, headers)
        evidence = {"url": url, "status": status, "at": _now_iso(), "request_bytes": len(body or b""),
                    "response_bytes": len(payload or b"")}
        if status == 0:
            err = resp_headers.get("_error") or "http status 0 (unreachable)"
            return False, None, err, evidence
        if not (200 <= status < 300):
            text = (payload or b"")[:500].decode("utf-8", errors="replace")
            evidence["body_head"] = text
            return False, None, "HTTP %d from %s: %s" % (status, url, text), evidence
        try:
            data = _decode_json(payload)
        except ValueError as exc:
            evidence["body_head"] = (payload or b"")[:300].decode("utf-8", errors="replace")
            return False, None, "invalid JSON from %s: %s" % (url, exc), evidence
        return True, data, "", evidence

    # ------------------------------------------------------------------ simple APIs
    def system_stats(self):
        """GET /system_stats。"""
        ok, data, err, evidence = self._get_json("/system_stats")
        if not ok:
            return {"ok": False, "data": {"status": "UNKNOWN"}, "error": err, "evidence": evidence}
        return {"ok": True, "data": data if isinstance(data, dict) else {"value": data},
                "error": "", "evidence": evidence}

    def queue_status(self):
        """GET /queue。"""
        ok, data, err, evidence = self._get_json("/queue")
        if not ok:
            return {"ok": False, "data": {"status": "UNKNOWN"}, "error": err, "evidence": evidence}
        return {"ok": True, "data": data if isinstance(data, dict) else {"value": data},
                "error": "", "evidence": evidence}

    def history(self, prompt_id):
        """GET /history/<prompt_id>。"""
        prompt_id = str(prompt_id or "")
        if not prompt_id:
            return {"ok": False, "data": {"status": "UNKNOWN"}, "error": "prompt_id is empty",
                    "evidence": {"at": _now_iso()}}
        ok, data, err, evidence = self._get_json("/history/" + urllib.parse.quote(prompt_id, safe=""))
        evidence["prompt_id"] = prompt_id
        if not ok:
            return {"ok": False, "data": {"status": "UNKNOWN"}, "error": err, "evidence": evidence}
        return {"ok": True, "data": data if isinstance(data, dict) else {},
                "error": "", "evidence": evidence}

    def submit_graph(self, graph):
        """POST /prompt，body 为 {"prompt": graph, "client_id": uuid}。

        返回 {"ok": bool, "prompt_id": str|None, "data": {...}, "error": str, "evidence": {...}}。
        """
        evidence = {"base_url": self.base_url, "at": _now_iso()}
        if not isinstance(graph, dict) or not graph:
            return {"ok": False, "prompt_id": None, "data": {"status": "UNKNOWN"},
                    "error": "graph must be a non-empty dict", "evidence": evidence}
        client_id = str(uuid.uuid4())
        body_obj = {"prompt": graph, "client_id": client_id}
        ok, data, err, ev = self._post_json("/prompt", body_obj)
        evidence.update(ev)
        evidence["client_id"] = client_id
        if not ok:
            return {"ok": False, "prompt_id": None, "data": {"status": "UNKNOWN"},
                    "error": err, "evidence": evidence}
        if not isinstance(data, dict):
            return {"ok": False, "prompt_id": None, "data": {"status": "UNKNOWN"},
                    "error": "invalid /prompt response (not an object)", "evidence": evidence}
        prompt_id = data.get("prompt_id")
        node_errors = data.get("node_errors")
        evidence["prompt_id"] = prompt_id
        evidence["number"] = data.get("number")
        if node_errors:
            evidence["node_errors"] = node_errors
            return {"ok": False, "prompt_id": prompt_id, "data": data,
                    "error": "ComfyUI node_errors: %s" % json.dumps(node_errors, ensure_ascii=False)[:500],
                    "evidence": evidence}
        if not prompt_id:
            return {"ok": False, "prompt_id": None, "data": data,
                    "error": "response has no prompt_id", "evidence": evidence}
        return {"ok": True, "prompt_id": str(prompt_id), "data": data, "error": "", "evidence": evidence}

    def wait_result(self, prompt_id, timeout=180.0, poll_interval=1.0):
        """轮询 GET /history/<prompt_id> 直到该 prompt 出现非空 outputs。

        超时返回 ok=False；ComfyUI 报告 status_str=error 时立即失败。
        """
        prompt_id = str(prompt_id or "")
        if isinstance(timeout, bool) or isinstance(poll_interval, bool):
            return {"ok": False, "data": {"status": "UNKNOWN"},
                    "error": "timeout and poll_interval must be finite numbers",
                    "evidence": {"prompt_id": prompt_id, "at_start": _now_iso()}}
        try:
            timeout = float(timeout)
            poll_interval = float(poll_interval)
        except (TypeError, ValueError, OverflowError):
            return {"ok": False, "data": {"status": "UNKNOWN"},
                    "error": "timeout and poll_interval must be finite non-negative numbers",
                    "evidence": {"prompt_id": prompt_id, "at_start": _now_iso()}}
        if not math.isfinite(timeout) or not math.isfinite(poll_interval):
            return {"ok": False, "data": {"status": "UNKNOWN"},
                    "error": "timeout and poll_interval must be finite numbers",
                    "evidence": {"prompt_id": prompt_id, "timeout": str(timeout),
                                 "poll_interval": str(poll_interval), "at_start": _now_iso()}}
        # Preserve the historical contract: negative finite values mean "no wait".
        timeout = max(0.0, timeout)
        poll_interval = max(0.0, poll_interval)
        evidence = {"prompt_id": prompt_id, "timeout": timeout,
                    "poll_interval": poll_interval, "polls": 0, "at_start": _now_iso()}
        if not prompt_id:
            return {"ok": False, "data": {"status": "UNKNOWN"}, "error": "prompt_id is empty",
                    "evidence": evidence}
        start = self._clock()
        deadline = start + timeout
        last_error = ""
        last_status = None
        path = "/history/" + urllib.parse.quote(prompt_id, safe="")
        while True:
            evidence["polls"] += 1
            ok, data, err, ev = self._get_json(path)
            last_status = ev.get("status")
            if ok:
                entry = data.get(prompt_id) if isinstance(data, dict) else None
                if entry is None and isinstance(data, dict) and "outputs" in data:
                    entry = data
                if isinstance(entry, dict):
                    state = entry.get("status")
                    if isinstance(state, dict) and state.get("status_str") == "error":
                        evidence["history_status"] = state
                        evidence["elapsed"] = round(self._clock() - start, 3)
                        evidence["at_end"] = _now_iso()
                        return {"ok": False, "data": entry,
                                "error": "ComfyUI execution error for %s" % prompt_id, "evidence": evidence}
                    outputs = entry.get("outputs")
                    if isinstance(outputs, dict) and outputs:
                        evidence["elapsed"] = round(self._clock() - start, 3)
                        evidence["at_end"] = _now_iso()
                        evidence["output_nodes"] = sorted(outputs.keys())
                        return {"ok": True, "data": entry, "error": "", "evidence": evidence}
                    last_error = "history has no outputs yet"
                else:
                    last_error = "prompt_id not in history yet"
            else:
                last_error = err
                evidence["last_error"] = err
            now = self._clock()
            if now >= deadline:
                evidence["elapsed"] = round(now - start, 3)
                evidence["last_status"] = last_status
                evidence["at_end"] = _now_iso()
                return {"ok": False, "data": {"status": "UNKNOWN"},
                        "error": "timeout after %.1fs waiting for %s: %s" % (timeout, prompt_id, last_error),
                        "evidence": evidence}
            remaining = deadline - now
            self._sleep(min(poll_interval, max(0.0, remaining)))
            if self._clock() >= deadline:
                evidence["elapsed"] = round(self._clock() - start, 3)
                evidence["last_status"] = last_status
                evidence["at_end"] = _now_iso()
                return {"ok": False, "data": {"status": "UNKNOWN"},
                        "error": "timeout after %.1fs waiting for %s: %s" % (timeout, prompt_id, last_error),
                        "evidence": evidence}

    def download_view(self, filename, subfolder="", type_="output"):
        """GET /view?filename=...&subfolder=...&type=... 返回真实文件字节；失败抛 ComfyError。"""
        query = urllib.parse.urlencode({
            "filename": str(filename),
            "subfolder": str(subfolder or ""),
            "type": str(type_ or "output"),
        })
        path = "/view?" + query
        status, payload, headers, url = self._request("GET", path, None, {"Accept": "*/*"})
        evidence = {"url": url, "status": status, "at": _now_iso(), "bytes": len(payload or b"")}
        if status == 0:
            err = headers.get("_error") or "http status 0 (unreachable)"
            raise ComfyError(err, status=0, evidence=evidence)
        if not (200 <= status < 300):
            text = (payload or b"")[:300].decode("utf-8", errors="replace")
            evidence["body_head"] = text
            raise ComfyError("HTTP %d from %s: %s" % (status, url, text), status=status, evidence=evidence)
        if not payload:
            raise ComfyError("empty body from %s" % url, status=status, evidence=evidence)
        return bytes(payload)

    # ------------------------------------------------------------------ templates
    def _load_template(self, name, workflow_path=None):
        if workflow_path:
            path = Path(workflow_path)
        else:
            # Resolve once per task. The immutable version directory pins this run even
            # if the active data pointer changes while ComfyUI is processing it.
            from core import data_updates
            path = Path(data_updates.resolve_data_file(
                "workflows/" + name, _WORKFLOWS_DIR / name
            ))
        with open(path, "r", encoding="utf-8") as fh:
            obj = json.load(fh)
        if not isinstance(obj, dict):
            raise ComfyError("workflow template %s is not a JSON object" % path)
        graph = {}
        meta = {}
        for key, value in obj.items():
            if str(key).startswith("_"):
                meta[str(key)] = value
                continue
            graph[str(key)] = value
        if not graph:
            raise ComfyError("workflow template %s has no nodes" % path)
        return graph, meta, str(path)

    @staticmethod
    def _fill_placeholders(value, mapping):
        if isinstance(value, dict):
            return {k: ComfyClient._fill_placeholders(v, mapping) for k, v in value.items()}
        if isinstance(value, list):
            return [ComfyClient._fill_placeholders(v, mapping) for v in value]
        if isinstance(value, str) and value in mapping:
            return mapping[value]
        return value

    @staticmethod
    def _require_node(graph, node_id, expected_class, label, template_path):
        node = graph.get(node_id)
        if not isinstance(node, dict):
            raise ComfyError("template %s missing node %s (%s)" % (template_path, node_id, label))
        cls = node.get("class_type")
        if expected_class and cls != expected_class:
            raise ComfyError(
                "template %s node %s class_type=%r, expected %r (%s)"
                % (template_path, node_id, cls, expected_class, label)
            )
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            raise ComfyError("template %s node %s inputs missing" % (template_path, node_id))
        return node

    def build_t2i_graph(self, prompt, model="qwen_image_2.1_bf16", width=1024, height=1024,
                        steps=4, cfg=1.0, seed=0, prefix="img", negative="",
                        workflow_path=None, lora="", sampler_name="euler",
                        scheduler="simple", lora_strength=1.0):
        """按 NODE_IDS 替换 t2i 模板字段，返回 (graph, template_path)。确定性，不改模板文件。"""
        template, _meta, tpath = self._load_template("t2i.json", workflow_path)
        mapping = {
            "__PROMPT__": str(prompt),
            "__NEGATIVE__": str(negative),
            "__MODEL__": str(model),
            "__WIDTH__": int(width),
            "__HEIGHT__": int(height),
            "__STEPS__": int(steps),
            "__CFG__": float(cfg),
            "__SEED__": int(seed),
            "__PREFIX__": str(prefix),
        }
        graph = self._fill_placeholders(template, mapping)
        ids = NODE_IDS
        ckpt = self._require_node(graph, ids["ckpt"], "CheckpointLoaderSimple", "ckpt", tpath)
        ckpt["inputs"]["ckpt_name"] = str(model)
        pos = self._require_node(graph, ids["positive"], "CLIPTextEncode", "positive", tpath)
        pos["inputs"]["text"] = str(prompt)
        neg = self._require_node(graph, ids["negative"], "CLIPTextEncode", "negative", tpath)
        neg["inputs"]["text"] = str(negative)
        sampler = self._require_node(graph, ids["sampler"], "KSampler", "sampler", tpath)
        sampler["inputs"]["steps"] = int(steps)
        sampler["inputs"]["cfg"] = float(cfg)
        sampler["inputs"]["seed"] = int(seed)
        sampler["inputs"]["sampler_name"] = str(sampler_name or "euler")
        sampler["inputs"]["scheduler"] = str(scheduler or "simple")
        lora_name = str(lora or "").strip()
        if lora_name and lora_name.upper() not in ("NONE", "OFF", "DISABLED"):
            # 插入标准 ComfyUI LoraLoader，并把 model/clip 两路接入现有采样器与文本编码器。
            used = [int(k) for k in graph if str(k).isdigit()]
            lora_id = str(max(used or [0]) + 1)
            graph[lora_id] = {
                "class_type": "LoraLoader",
                "inputs": {"lora_name": lora_name, "strength_model": float(lora_strength),
                           "strength_clip": float(lora_strength),
                           "model": ["1", 0], "clip": ["1", 1]},
            }
            sampler["inputs"]["model"] = [lora_id, 0]
            pos["inputs"]["clip"] = [lora_id, 1]
            neg["inputs"]["clip"] = [lora_id, 1]
        latent = self._require_node(graph, ids["latent"], "EmptyLatentImage", "latent", tpath)
        latent["inputs"]["width"] = int(width)
        latent["inputs"]["height"] = int(height)
        self._require_node(graph, ids["decode"], "VAEDecode", "decode", tpath)
        save = self._require_node(graph, ids["save"], "SaveImage", "save", tpath)
        if isinstance(save["inputs"].get("filename_prefix"), str):
            save["inputs"]["filename_prefix"] = str(prefix)
        return graph, tpath

    def build_video_graph(self, prompt, image_name, model=DEFAULT_VIDEO_MODEL, width=832,
                          height=480, length=33, fps=16, steps=4, cfg=1.0, seed=0,
                          prefix="vid", negative="", workflow_path=None):
        """按 VIDEO_NODE_IDS 替换 i2v 模板字段，返回 (graph, template_path)。"""
        template, _meta, tpath = self._load_template("i2v.json", workflow_path)
        mapping = {
            "__PROMPT__": str(prompt),
            "__NEGATIVE__": str(negative),
            "__MODEL__": str(model),
            "__WIDTH__": int(width),
            "__HEIGHT__": int(height),
            "__LENGTH__": int(length),
            "__FPS__": int(fps),
            "__STEPS__": int(steps),
            "__CFG__": float(cfg),
            "__SEED__": int(seed),
            "__PREFIX__": str(prefix),
            "__IMAGE__": str(image_name),
        }
        graph = self._fill_placeholders(template, mapping)
        ids = VIDEO_NODE_IDS
        load = self._require_node(graph, ids["image"], "LoadImage", "image", tpath)
        load["inputs"]["image"] = str(image_name)
        ckpt = self._require_node(graph, ids["ckpt"], "CheckpointLoaderSimple", "ckpt", tpath)
        ckpt["inputs"]["ckpt_name"] = str(model)
        pos = self._require_node(graph, ids["positive"], "CLIPTextEncode", "positive", tpath)
        pos["inputs"]["text"] = str(prompt)
        neg = self._require_node(graph, ids["negative"], "CLIPTextEncode", "negative", tpath)
        neg["inputs"]["text"] = str(negative)
        # i2v 节点类名按模板 _meta.note 允许实例自行调整（如 Wan 其它版本节点）
        self._require_node(graph, ids["i2v"], None, "i2v", tpath)
        sampler = self._require_node(graph, ids["sampler"], "KSampler", "sampler", tpath)
        sampler["inputs"]["steps"] = int(steps)
        sampler["inputs"]["cfg"] = float(cfg)
        sampler["inputs"]["seed"] = int(seed)
        self._require_node(graph, ids["decode"], "VAEDecode", "decode", tpath)
        save = self._require_node(graph, ids["save"], "SaveWEBM", "save", tpath)
        if isinstance(save["inputs"].get("filename_prefix"), str):
            save["inputs"]["filename_prefix"] = str(prefix)
        return graph, tpath

    # ------------------------------------------------------------------ image
    def generate_image(self, prompt, output_dir, model="qwen_image_2.1_bf16", width=1024,
                       height=1024, steps=4, cfg=1.0, seed=0, prefix="img",
                       negative="", timeout=180.0, poll_interval=1.0, workflow_path=None,
                       lora="", sampler_name="euler", scheduler="simple", lora_strength=1.0,
                       image_path=None, denoise=0.65):
        """文生图：套 t2i 模板 → submit → wait_result → 下载输出 → 原子写 PNG → 解析 PNG 头。

        返回 {"ok": True, "data": {"path","width","height","format","prompt_id",...},
              "error": "", "evidence": {...}}；
        失败返回 {"ok": False, "data": {"status": "UNKNOWN"}, "error": "...", "evidence": {...}}。
        """
        evidence = {"base_url": self.base_url, "at": _now_iso(), "workflow": "t2i.json"}
        prompt_id = None
        try:
            graph, tpath = self.build_t2i_graph(
                prompt, model=model, width=width, height=height, steps=steps,
                cfg=cfg, seed=seed, prefix=prefix, negative=negative,
                workflow_path=workflow_path, lora=lora, sampler_name=sampler_name,
                scheduler=scheduler, lora_strength=lora_strength,
            )
            evidence["template"] = tpath
            evidence["node_ids"] = dict(NODE_IDS)
            if image_path:
                if isinstance(denoise, bool):
                    raise ValueError("denoise must be a finite number in [0, 1]")
                denoise_value = float(denoise)
                if not math.isfinite(denoise_value) or not 0.0 <= denoise_value <= 1.0:
                    raise ValueError("denoise must be a finite number in [0, 1]")
                uploaded = self.upload_image(image_path)
                evidence["image_upload"] = uploaded.get("evidence", {})
                if not uploaded.get("ok"):
                    return {"ok": False, "data": {"status": "UNKNOWN"},
                            "error": "reference image upload failed: %s" % uploaded.get("error", ""),
                            "evidence": evidence}
                used = [int(key) for key in graph if str(key).isdigit()]
                load_id = str(max(used or [0]) + 1)
                encode_id = str(int(load_id) + 1)
                graph[load_id] = {
                    "class_type": "LoadImage",
                    "inputs": {"image": uploaded["name"]},
                }
                graph[encode_id] = {
                    "class_type": "VAEEncode",
                    "inputs": {"pixels": [load_id, 0], "vae": [NODE_IDS["ckpt"], 2]},
                }
                sampler = self._require_node(graph, NODE_IDS["sampler"], "KSampler", "sampler", tpath)
                sampler["inputs"]["latent_image"] = [encode_id, 0]
                sampler["inputs"]["denoise"] = denoise_value
                evidence["image_to_image"] = {
                    "uploaded_name": uploaded["name"], "load_image_node": load_id,
                    "vae_encode_node": encode_id, "denoise": denoise_value,
                }
            sub = self.submit_graph(graph)
            evidence["submit"] = {"ok": sub["ok"], "status": sub["evidence"].get("status"),
                                  "prompt_id": sub.get("prompt_id"), "url": sub["evidence"].get("url")}
            if not sub["ok"]:
                evidence["submit_error"] = sub["error"]
                return {"ok": False, "data": {"status": "UNKNOWN"},
                        "error": "submit failed: %s" % sub["error"], "evidence": evidence}
            prompt_id = sub["prompt_id"]
            evidence["prompt_id"] = prompt_id
            waited = self.wait_result(prompt_id, timeout=timeout, poll_interval=poll_interval)
            evidence["wait"] = {"ok": waited["ok"], "polls": waited["evidence"].get("polls"),
                                "elapsed": waited["evidence"].get("elapsed"),
                                "error": waited.get("error", "")}
            if not waited["ok"]:
                return {"ok": False, "data": {"status": "UNKNOWN", "prompt_id": prompt_id},
                        "error": "wait failed: %s" % waited["error"], "evidence": evidence}
            outputs = waited["data"].get("outputs") or {}
            files = _collect_output_files(outputs)
            evidence["output_files"] = [
                {"filename": f.get("filename"), "subfolder": f.get("subfolder"),
                 "type": f.get("type"), "node_id": f.get("_node_id")} for f in files
            ]
            if not files:
                return {"ok": False, "data": {"status": "UNKNOWN", "prompt_id": prompt_id},
                        "error": "history outputs contain no downloadable files", "evidence": evidence}
            png_files = [f for f in files if str(f.get("filename", "")).lower().endswith(".png")]
            chosen = png_files[0] if png_files else files[0]
            evidence["chosen_output"] = {"filename": chosen.get("filename"),
                                         "subfolder": chosen.get("subfolder"),
                                         "type": chosen.get("type"), "node_id": chosen.get("_node_id")}
            data_bytes = self.download_view(
                chosen["filename"], subfolder=chosen.get("subfolder", ""),
                type_=chosen.get("type", "output"),
            )
            evidence["download_bytes"] = len(data_bytes)
            dims = parse_png_header(data_bytes)
            if dims is None:
                sniff = "unknown"
                if len(data_bytes) >= 12 and data_bytes[4:8] == b"ftyp":
                    sniff = "mp4"
                elif len(data_bytes) >= 12 and data_bytes[:4] == b"RIFF":
                    sniff = "webp"
                evidence["sniffed_format"] = sniff
                evidence["head_hex"] = data_bytes[:16].hex()
                return {"ok": False, "data": {"status": "UNKNOWN", "prompt_id": prompt_id},
                        "error": "downloaded output is not a PNG (sniffed=%s, bytes=%d)"
                                 % (sniff, len(data_bytes)),
                        "evidence": evidence}
            png_w, png_h = int(dims[0]), int(dims[1])
            stamp = time.strftime("%Y%m%d_%H%M%S")
            fname = "%s_%s_%s.png" % (_safe_stem(prefix, "img"), stamp, _safe_stem(prompt_id[:8], "noid"))
            final_path = _atomic_write_bytes(Path(output_dir) / fname, data_bytes)
            written = os.path.getsize(final_path)
            evidence["write"] = {"path": final_path, "bytes": written, "atomic": True,
                                 "png_signature": True, "ihdr": [png_w, png_h]}
            return {
                "ok": True,
                "data": {
                    "path": final_path,
                    "width": png_w,
                    "height": png_h,
                    "format": "png",
                    "prompt_id": prompt_id,
                    "filename": fname,
                    "bytes": written,
                    "output_dir": str(output_dir),
                },
                "error": "",
                "evidence": evidence,
            }
        except ComfyError as exc:
            evidence["exception"] = {"type": "ComfyError", "status": exc.status, "message": exc.message}
            if exc.evidence:
                evidence["exception"]["evidence"] = exc.evidence
            return {"ok": False, "data": {"status": "UNKNOWN", "prompt_id": prompt_id},
                    "error": exc.message, "evidence": evidence}
        except Exception as exc:
            evidence["exception"] = {"type": type(exc).__name__, "message": str(exc)}
            return {"ok": False, "data": {"status": "UNKNOWN", "prompt_id": prompt_id},
                    "error": "%s: %s" % (type(exc).__name__, exc), "evidence": evidence}

    # ------------------------------------------------------------------ video
    def upload_image(self, image_path):
        """POST /upload/image（multipart/form-data 手工拼装），返回 {"ok","name","data","error","evidence"}。"""
        evidence = {"base_url": self.base_url, "at": _now_iso()}
        path = Path(image_path)
        try:
            if not path.is_file():
                return {"ok": False, "name": None, "data": {"status": "UNKNOWN"},
                        "error": "image file not found: %s" % path, "evidence": evidence}
            raw = path.read_bytes()
        except OSError as exc:
            return {"ok": False, "name": None, "data": {"status": "UNKNOWN"},
                    "error": "read image failed: %s: %s" % (type(exc).__name__, exc), "evidence": evidence}
        if not raw:
            return {"ok": False, "name": None, "data": {"status": "UNKNOWN"},
                    "error": "image file is empty: %s" % path, "evidence": evidence}
        ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        # 头里的文件名必须是 ASCII 安全串
        ascii_name = "".join(ch if (ch.isascii() and (ch.isalnum() or ch in "._-")) else "_"
                             for ch in path.name) or "image.png"
        boundary = "----ComfyClientBoundary" + uuid.uuid4().hex
        parts = []
        parts.append(("--%s\r\n" % boundary).encode("ascii"))
        parts.append((
            'Content-Disposition: form-data; name="image"; filename="%s"\r\n' % ascii_name
        ).encode("ascii"))
        parts.append(("Content-Type: %s\r\n\r\n" % ctype).encode("ascii"))
        parts.append(raw)
        parts.append(("\r\n--%s\r\n" % boundary).encode("ascii"))
        parts.append(b'Content-Disposition: form-data; name="overwrite"\r\n\r\ntrue')
        parts.append(("\r\n--%s\r\n" % boundary).encode("ascii"))
        parts.append(b'Content-Disposition: form-data; name="type"\r\n\r\ninput')
        parts.append(("\r\n--%s--\r\n" % boundary).encode("ascii"))
        body = b"".join(parts)
        headers = {
            "Content-Type": "multipart/form-data; boundary=%s" % boundary,
            "Accept": "application/json",
        }
        ok, data, err, ev = self._post_bytes("/upload/image", body, headers)
        evidence.update(ev)
        evidence["source_path"] = str(path)
        evidence["upload_filename"] = ascii_name
        evidence["content_type"] = ctype
        evidence["image_bytes"] = len(raw)
        evidence["boundary"] = boundary
        if not ok:
            return {"ok": False, "name": None, "data": {"status": "UNKNOWN"}, "error": err, "evidence": evidence}
        name = data.get("name") if isinstance(data, dict) else None
        subfolder = data.get("subfolder", "") if isinstance(data, dict) else ""
        if not name:
            return {"ok": False, "name": None, "data": data if isinstance(data, dict) else {"status": "UNKNOWN"},
                    "error": "upload response has no name", "evidence": evidence}
        full_name = "%s/%s" % (subfolder, name) if subfolder else str(name)
        evidence["uploaded_name"] = full_name
        return {"ok": True, "name": full_name, "data": data if isinstance(data, dict) else {"name": name},
                "error": "", "evidence": evidence}

    def generate_video(self, image_path, output_dir, workflow="i2v", prompt="", negative="",
                       model=DEFAULT_VIDEO_MODEL, width=832, height=480, length=33, fps=16,
                       steps=4, cfg=1.0, seed=0, prefix="vid", timeout=600.0, poll_interval=1.0,
                       workflow_path=None, **params):
        """图生视频：校验图片 → multipart 上传 → 套 i2v 模板 → submit → wait → 下载 → ffprobe/字节头。

        ``workflow`` 可给 "i2v"（读 assets/workflows/i2v.json）或直接给 .json 路径；
        ``params`` 里可覆盖 prompt/negative/model/width/height/length/fps/steps/cfg/seed/prefix。
        ok 只取决于上传+提交+等待+下载+落盘是否真实成功；ffprobe 缺失不导致失败但标
        evidence["ffprobe_available"]=False、data["duration"]="UNKNOWN"。
        """
        evidence = {"base_url": self.base_url, "at": _now_iso(), "workflow": str(workflow)}
        prompt_id = None
        try:
            overrides = {
                "prompt": prompt, "negative": negative, "model": model, "width": width,
                "height": height, "length": length, "fps": fps, "steps": steps, "cfg": cfg,
                "seed": seed, "prefix": prefix, "timeout": timeout, "poll_interval": poll_interval,
            }
            for key in list(overrides.keys()):
                if key in params and params[key] is not None:
                    overrides[key] = params[key]
            img = Path(image_path)
            evidence["image_path"] = str(img)
            if not img.is_file():
                return {"ok": False, "data": {"status": "UNKNOWN"},
                        "error": "image_path does not exist or is not a file: %s" % img,
                        "evidence": evidence}
            up = self.upload_image(img)
            evidence["upload"] = {"ok": up["ok"], "status": up["evidence"].get("status"),
                                  "uploaded_name": up.get("name"), "error": up.get("error", ""),
                                  "image_bytes": up["evidence"].get("image_bytes")}
            if not up["ok"]:
                return {"ok": False, "data": {"status": "UNKNOWN"},
                        "error": "upload failed: %s" % up["error"], "evidence": evidence}
            uploaded_name = up["name"]

            wf = str(workflow or "i2v")
            if workflow_path is None and (wf.endswith(".json") or os.sep in wf):
                workflow_path = wf
            graph, tpath = self.build_video_graph(
                prompt=overrides["prompt"], image_name=uploaded_name,
                model=overrides["model"], width=overrides["width"], height=overrides["height"],
                length=overrides["length"], fps=overrides["fps"], steps=overrides["steps"],
                cfg=overrides["cfg"], seed=overrides["seed"], prefix=overrides["prefix"],
                negative=overrides["negative"], workflow_path=workflow_path,
            )
            evidence["template"] = tpath
            evidence["node_ids"] = dict(VIDEO_NODE_IDS)
            sub = self.submit_graph(graph)
            evidence["submit"] = {"ok": sub["ok"], "status": sub["evidence"].get("status"),
                                  "prompt_id": sub.get("prompt_id"), "url": sub["evidence"].get("url")}
            if not sub["ok"]:
                evidence["submit_error"] = sub["error"]
                return {"ok": False, "data": {"status": "UNKNOWN"},
                        "error": "submit failed: %s" % sub["error"], "evidence": evidence}
            prompt_id = sub["prompt_id"]
            evidence["prompt_id"] = prompt_id
            waited = self.wait_result(prompt_id, timeout=overrides["timeout"],
                                      poll_interval=overrides["poll_interval"])
            evidence["wait"] = {"ok": waited["ok"], "polls": waited["evidence"].get("polls"),
                                "elapsed": waited["evidence"].get("elapsed"),
                                "error": waited.get("error", "")}
            if not waited["ok"]:
                return {"ok": False, "data": {"status": "UNKNOWN", "prompt_id": prompt_id},
                        "error": "wait failed: %s" % waited["error"], "evidence": evidence}
            outputs = waited["data"].get("outputs") or {}
            files = _collect_output_files(outputs)
            evidence["output_files"] = [
                {"filename": f.get("filename"), "subfolder": f.get("subfolder"),
                 "type": f.get("type"), "node_id": f.get("_node_id")} for f in files
            ]
            if not files:
                return {"ok": False, "data": {"status": "UNKNOWN", "prompt_id": prompt_id},
                        "error": "history outputs contain no downloadable files", "evidence": evidence}
            video_like = [f for f in files
                          if os.path.splitext(str(f.get("filename", "")))[1].lower() in _VIDEO_EXTS]
            chosen = video_like[0] if video_like else files[0]
            evidence["chosen_output"] = {"filename": chosen.get("filename"),
                                         "subfolder": chosen.get("subfolder"),
                                         "type": chosen.get("type"), "node_id": chosen.get("_node_id")}
            data_bytes = self.download_view(
                chosen["filename"], subfolder=chosen.get("subfolder", ""),
                type_=chosen.get("type", "output"),
            )
            evidence["download_bytes"] = len(data_bytes)
            ext = os.path.splitext(str(chosen.get("filename", "")))[1].lower()
            if ext not in _VIDEO_EXTS:
                sniffed = sniff_video_format(data_bytes, chosen.get("filename", ""))
                ext = "." + sniffed if sniffed != "unknown" else ".bin"
            stamp = time.strftime("%Y%m%d_%H%M%S")
            fname = "%s_%s_%s%s" % (_safe_stem(overrides["prefix"], "vid"), stamp,
                                    _safe_stem(prompt_id[:8], "noid"), ext)
            final_path = _atomic_write_bytes(Path(output_dir) / fname, data_bytes)
            written = os.path.getsize(final_path)
            probe = probe_video(final_path, fname)
            evidence["ffprobe_available"] = bool(probe.get("ffprobe_available"))
            evidence["probe"] = probe
            evidence["write"] = {"path": final_path, "bytes": written, "atomic": True}
            return {
                "ok": True,
                "data": {
                    "path": final_path,
                    "format": probe.get("format", "unknown"),
                    "width": probe.get("width", "UNKNOWN"),
                    "height": probe.get("height", "UNKNOWN"),
                    "duration": probe.get("duration", "UNKNOWN"),
                    "ffprobe_available": bool(probe.get("ffprobe_available")),
                    "prompt_id": prompt_id,
                    "uploaded_name": uploaded_name,
                    "filename": fname,
                    "bytes": written,
                    "output_dir": str(output_dir),
                },
                "error": "",
                "evidence": evidence,
            }
        except ComfyError as exc:
            evidence["exception"] = {"type": "ComfyError", "status": exc.status, "message": exc.message}
            if exc.evidence:
                evidence["exception"]["evidence"] = exc.evidence
            return {"ok": False, "data": {"status": "UNKNOWN", "prompt_id": prompt_id},
                    "error": exc.message, "evidence": evidence}
        except Exception as exc:
            evidence["exception"] = {"type": type(exc).__name__, "message": str(exc)}
            return {"ok": False, "data": {"status": "UNKNOWN", "prompt_id": prompt_id},
                    "error": "%s: %s" % (type(exc).__name__, exc), "evidence": evidence}

