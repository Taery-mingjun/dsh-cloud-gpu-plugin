# -*- coding: utf-8 -*-
"""云GPU开发工作台 · HTTP 服务入口（worker A）。

Python 3.14 标准库：ThreadingHTTPServer + BaseHTTPRequestHandler + json + threading。
职责：绑定 config 的 port / wb_bind，路由分发到 core/api.py 的 ROUTES，
静态文件服务 web/index.html|app.js|style.css（GET / 与 /static/*），仅 API 对明确来源开放 CORS，打印访问地址。
零外部依赖。
"""
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
import re
import stat

from core import api, protocol, store

PRODUCT_ROOT = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(PRODUCT_ROOT, "web")
WEB_BUNDLE = os.path.join(PRODUCT_ROOT, "web_assets.bin")
_WEB_BUNDLE_CACHE = None


def _read_web_asset(filename):
    """二进制发行态从封包资源读取；源码直跑态回退 web/ 目录。

    封包为 zip + 0x5A XOR 轻量混淆，仅用于避免前端源码明文随发行包分发，
    不构成加密保护（WebView 运行时必须拿到明文执行）。
    """
    global _WEB_BUNDLE_CACHE
    if _WEB_BUNDLE_CACHE is None:
        _WEB_BUNDLE_CACHE = False
        if os.path.isfile(WEB_BUNDLE):
            from core import web_bundle
            with open(WEB_BUNDLE, "rb") as fh:
                _WEB_BUNDLE_CACHE = web_bundle.decode(fh.read())
    if isinstance(_WEB_BUNDLE_CACHE, dict) and filename in _WEB_BUNDLE_CACHE:
        return _WEB_BUNDLE_CACHE[filename]
    with open(os.path.join(WEB_DIR, filename), "rb") as fh:
        return fh.read()

# Reject oversized request bodies before reading them into memory.
MAX_REQUEST_BODY_BYTES = 1024 * 1024

# DSH Web defaults to loopback port 3080; retain 3081 for existing configured deployments.
# Keep the allowlist exact: do not permit arbitrary localhost ports or non-loopback origins.
CORS_ORIGINS = (
    "http://127.0.0.1:3080", "http://localhost:3080",
    "http://127.0.0.1:3081", "http://localhost:3081",
)

# 静态文件白名单与 MIME
# 根目录入口（/ 与 /wizard.html）用相对路径引用 style.css/app.js/wizard.js，
# 故须登记根路径资源映射；/static/* 是同一批文件的另一 URL 入口（不造平行文件）。
STATIC_MAP = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/start.html": ("start.html", "text/html; charset=utf-8"),
    "/onboarding.html": ("onboarding.html", "text/html; charset=utf-8"),
    "/onboarding.css": ("onboarding.css", "text/css; charset=utf-8"),
    "/start.js": ("start.js", "application/javascript; charset=utf-8"),
    "/start.css": ("start.css", "text/css; charset=utf-8"),
    "/wizard.html": ("wizard.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/brand.css": ("brand.css", "text/css; charset=utf-8"),
    "/icons.js": ("icons.js", "application/javascript; charset=utf-8"),
    "/cgw-about.js": ("cgw-about.js", "application/javascript; charset=utf-8"),
    "/function-keys.js": ("function-keys.js", "application/javascript; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/capability-packages.js": ("capability-packages.js", "application/javascript; charset=utf-8"),
    "/director-canvas.js": ("director-canvas.js", "application/javascript; charset=utf-8"),
    "/portfolio-tree.js": ("portfolio-tree.js", "application/javascript; charset=utf-8"),
    "/workspace-layouts.js": ("workspace-layouts.js", "application/javascript; charset=utf-8"),
    "/plugin-views.js": ("plugin-views.js", "application/javascript; charset=utf-8"),
    "/examples/capability-package-starter.json": ("examples/capability-package-starter.json", "application/json; charset=utf-8"),
    "/wizard.js": ("wizard.js", "application/javascript; charset=utf-8"),
    "/static/index.html": ("index.html", "text/html; charset=utf-8"),
    "/static/wizard.html": ("wizard.html", "text/html; charset=utf-8"),
    "/static/function-keys.js": ("function-keys.js", "application/javascript; charset=utf-8"),
    "/static/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/static/capability-packages.js": ("capability-packages.js", "application/javascript; charset=utf-8"),
    "/static/director-canvas.js": ("director-canvas.js", "application/javascript; charset=utf-8"),
    "/static/portfolio-tree.js": ("portfolio-tree.js", "application/javascript; charset=utf-8"),
    "/static/workspace-layouts.js": ("workspace-layouts.js", "application/javascript; charset=utf-8"),
    "/static/plugin-views.js": ("plugin-views.js", "application/javascript; charset=utf-8"),
    "/static/examples/capability-package-starter.json": ("examples/capability-package-starter.json", "application/json; charset=utf-8"),
    "/static/style.css": ("style.css", "text/css; charset=utf-8"),
    "/static/brand.css": ("brand.css", "text/css; charset=utf-8"),
    "/static/icons.js": ("icons.js", "application/javascript; charset=utf-8"),
    "/static/cgw-about.js": ("cgw-about.js", "application/javascript; charset=utf-8"),
    "/static/wizard.js": ("wizard.js", "application/javascript; charset=utf-8"),
    "/static/start.html": ("start.html", "text/html; charset=utf-8"),
    "/static/start.js": ("start.js", "application/javascript; charset=utf-8"),
    "/static/start.css": ("start.css", "text/css; charset=utf-8"),
    # 图标（assets/forge.ico|png 复制到 web/ 后对外提供）
    "/assets/background.webp": ("assets/background.webp.b64", "image/webp"),
    "/brand/cloud-gpu-workbench-logo.png": ("../assets/cloud-gpu-workbench-logo.png", "image/png"),
    "/assets/logo-dark.webp": ("assets/logo-dark.webp.b64", "image/webp"),
    "/favicon.ico": ("../assets/forge.ico", "image/x-icon"),
    "/favicon.png": ("../assets/forge.png", "image/png"),
    "/static/favicon.ico": ("../assets/forge.ico", "image/x-icon"),
    "/static/favicon.png": ("../assets/forge.png", "image/png"),
}

LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1", "")


def _host_is_loopback(host_header):
    """Host 头是否回环名（防 DNS rebinding 借浏览器读本地页面注入的口令）。

    只在服务绑定回环时强制（见 handler._host_allowed）；显式公网绑定
    （allow_public_bind）时 Host 是部署域名，不在此拦截；代理/TLS/认证由部署层另行验收。
    """
    host = (host_header or "").strip().lower()
    if host.startswith("["):
        host = host[1:].split("]", 1)[0]
    else:
        host = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    return host in LOOPBACK_HOSTS


class ForgeHTTPRequestHandler(BaseHTTPRequestHandler):
    """把请求转成 api.dispatch 的调用；静态文件直读 web/。"""

    server_version = "cloud-gpu-workbench/0.0.1"

    def log_message(self, fmt, *args):
        # 保留访问日志，但走 stderr（不污染 stdout 的访问地址提示）
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _send(self, status, payload, content_type="application/json; charset=utf-8", include_cors=True, extra_headers=None):
        if content_type.lower().startswith("application/json") and status != 204:
            request_id = protocol.request_id_from_headers(self.headers)
            payload = protocol.normalize_response(status, payload, request_id)
        if isinstance(payload, (dict, list)):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        elif isinstance(payload, bytes):
            body = payload
        else:
            body = str(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if isinstance(payload, dict) and payload.get("request_id"):
            self.send_header("X-Request-ID", payload["request_id"])
        for header_name, header_value in (extra_headers or {}).items():
            self.send_header(str(header_name), str(header_value))
        if include_cors:
            self._send_cors()
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_cors(self):
        origin = self.headers.get("Origin", "")
        if origin in CORS_ORIGINS:
            # 只为明确允许的跨源 API 请求添加 CORS；无 Origin 的同源请求不需要 CORS。 
            allow = origin
            self.send_header("Access-Control-Allow-Origin", allow)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "X-Forge-Token, Content-Type")
            self.send_header("Vary", "Origin")

    def _host_allowed(self):
        bound = ""
        try:
            bound = str(self.server.server_address[0])
        except Exception:
            bound = ""
        if not is_loopback(bound):
            return True
        return _host_is_loopback(self.headers.get("Host", ""))

    def _reject_bad_host(self):
        self._send(403, {"error": "host not allowed"})
        return True

    def do_OPTIONS(self):
        if not self._host_allowed():
            self._reject_bad_host()
            return
        """预检：直接返回 204 + CORS 头。"""
        self.send_response(204)
        self._send_cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        if not self._host_allowed():
            self._reject_bad_host()
            return
        parts = urlsplit(self.path)
        path = parts.path
        media_match = re.fullmatch(r"/api/gallery/media/(lib-[0-9a-f]{24})", path)
        if media_match:
            self._serve_gallery_media(media_match.group(1))
            return
        if path in STATIC_MAP:
            self._serve_static(path)
            return
        query = parse_qs(parts.query, keep_blank_values=True)
        status, payload = api.dispatch("GET", path, query, dict(self.headers), b"")
        self._send(status, payload)

    def do_HEAD(self):
        if not self._host_allowed():
            self._reject_bad_host()
            return
        """L4 修复：HEAD 走与 GET 相同的路由，_send 已按 self.command 跳过 body。"""
        parts = urlsplit(self.path)
        path = parts.path
        media_match = re.fullmatch(r"/api/gallery/media/(lib-[0-9a-f]{24})", path)
        if media_match:
            self._serve_gallery_media(media_match.group(1), head_only=True)
            return
        query = parse_qs(parts.query, keep_blank_values=True)
        status, payload = api.dispatch("GET", path, query, dict(self.headers), b"")
        self._send(status, payload)

    def do_POST(self):
        if not self._host_allowed():
            self._reject_bad_host()
            return
        parts = urlsplit(self.path)
        path = parts.path
        # 平台可见浏览器登录只能由运行工作台的本机桌面触发，禁止远程用户
        # 在共享服务器上打开/接管服务器浏览器或写入全局平台会话。
        if path.startswith("/api/platform-sessions/"):
            bound_host = str(self.server.server_address[0])
            client_host = str(self.client_address[0])
            if not is_loopback(bound_host) or not is_loopback(client_host):
                self._send(403, {"error": "platform browser login is local-desktop only"})
                return
        query = parse_qs(parts.query, keep_blank_values=True)
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            self._send(411, {"error": "content-length required"})
            return
        try:
            length = int(raw_length)
        except (TypeError, ValueError):
            self._send(400, {"error": "invalid content-length"})
            return
        if length < 0:
            self._send(400, {"error": "invalid content-length"})
            return
        if length > MAX_REQUEST_BODY_BYTES:
            self._send(413, {"error": "request body too large",
                             "max_bytes": MAX_REQUEST_BODY_BYTES})
            return
        raw = self.rfile.read(length) if length else b""
        if len(raw) != length:
            self._send(400, {"error": "incomplete request body"})
            return
        status, payload = api.dispatch("POST", path, query, dict(self.headers), raw)
        self._send(status, payload)


    def _serve_gallery_media(self, asset_id, head_only=False):
        """Authenticated, allow-listed local media delivery with one byte-range support."""
        from core import gallery, review_auth
        if not review_auth.is_ui_session(self.headers):
            self._send(401, {"error": "UI session required"}, include_cors=False)
            return
        try:
            descriptor = gallery.media_file(asset_id)
            flags = os.O_RDONLY
            if hasattr(os, "O_BINARY"):
                flags |= os.O_BINARY
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            fd = os.open(descriptor["path"], flags)
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_size != descriptor["size"] or info.st_nlink < 1:
                    raise gallery.GalleryError("media changed while opening")
                size = info.st_size
                start, end = 0, max(0, size - 1)
                status = 200
                range_header = self.headers.get("Range", "")
                if range_header:
                    match = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header.strip())
                    if not match or (not match.group(1) and not match.group(2)):
                        self._send(416, {"error": "invalid byte range"}, include_cors=False,
                                   extra_headers={"Content-Range": "bytes */%d" % size})
                        return
                    if match.group(1):
                        start = int(match.group(1))
                        end = int(match.group(2)) if match.group(2) else end
                    else:
                        suffix = int(match.group(2))
                        if suffix <= 0:
                            self._send(416, {"error": "invalid byte range"}, include_cors=False,
                                       extra_headers={"Content-Range": "bytes */%d" % size})
                            return
                        start = max(0, size - suffix)
                    if start >= size or end < start:
                        self._send(416, {"error": "range not satisfiable"}, include_cors=False,
                                   extra_headers={"Content-Range": "bytes */%d" % size})
                        return
                    end = min(end, size - 1)
                    status = 206
                length = max(0, end - start + 1) if size else 0
                self.send_response(status)
                self.send_header("Content-Type", descriptor["content_type"])
                self.send_header("Content-Length", str(length))
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Cache-Control", "private, no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
                if status == 206:
                    self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
                self.end_headers()
                if not head_only and length:
                    os.lseek(fd, start, os.SEEK_SET)
                    remaining = length
                    while remaining:
                        chunk = os.read(fd, min(64 * 1024, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
            finally:
                os.close(fd)
        except gallery.GalleryError:
            self._send(404, {"error": "media not found"}, include_cors=False)
        except OSError:
            self._send(404, {"error": "media unavailable"}, include_cors=False)

    def _serve_static(self, path):
        filename, ctype = STATIC_MAP[path]
        try:
            body = _read_web_asset(filename)
            if filename.endswith(".b64"):
                import base64 as _b64
                body = _b64.b64decode(body)
        except OSError:
            self._send(404, {"error": "static file missing", "file": filename})
            return
        # HTML 页面依赖服务端运行时注入的真实 token 才能执行写操作。
        # 注入失败时必须 fail closed，不能把带开发 fallback 的页面伪装成可用页面。
        extra_headers = {}
        if "text/html" in ctype and filename != "onboarding.html":
            try:
                from core import review_auth, secrets as forge_secrets
                token = forge_secrets.get_token(store.load_config())
                if not isinstance(token, str) or not token.strip():
                    raise RuntimeError("runtime token unavailable")
                if b"</head>" not in body:
                    self._send(500, {"error": "page initialization failed"}, include_cors=False)
                    return
                inject = ("<script>window.FORGE_TOKEN="
                          + json.dumps(token) + ";</script>").encode("utf-8")
                body = body.replace(b"</head>", inject + b"</head>", 1)
                ui_session = review_auth.issue_ui_session()
                extra_headers["Set-Cookie"] = review_auth.set_cookie_header(
                    ui_session, secure=self.headers.get("X-Forwarded-Proto", "").lower() == "https"
                )
            except Exception:
                self._send(503, {"error": "local authentication initialization unavailable"},
                           include_cors=False)
                return
        # 静态 HTML 会注入运行时 token，绝不能通过 CORS 暴露给 3081 等跨源页面。
        # 开发前端应使用同源代理或显式安全的 token handoff。
        self._send(200, body, content_type=ctype, include_cors=False, extra_headers=extra_headers)


def parse_bind(bind):
    """解析 wb_bind 'host:port' → (host:str, port:int)。"""
    if not isinstance(bind, str) or ":" not in bind:
        return "127.0.0.1", 8199
    host, _, port_s = bind.rpartition(":")
    try:
        port = int(port_s)
    except ValueError:
        port = 8199
    return (host or "127.0.0.1"), port


def is_loopback(host):
    """监听地址是否回环（默认不暴露的安全边界）。"""
    return (host or "").strip().lower() in LOOPBACK_HOSTS


def public_bind_allowed(cfg):
    """公网监听需要配置开关与独立环境确认双重闸门。"""
    return (
        bool((cfg or {}).get("allow_public_bind") is True)
        and os.environ.get("FORGE_CONFIRM_PUBLIC_BIND") == "I_UNDERSTAND_PUBLIC_EXPOSURE"
    )


def main():
    """启动服务；端口占用给出明确报错与退出码。"""
    cfg = store.load_config()
    host, port = parse_bind(cfg.get("wb_bind", "127.0.0.1:8199"))
    # config.port 优先（契约 §2：PORT 默认 8199，config 可改）
    if "port" in cfg:
        try:
            port = int(cfg["port"])
        except (ValueError, TypeError):
            pass
    if not is_loopback(host) and not public_bind_allowed(cfg):
        print("[forge] 已阻止非回环监听：需要 allow_public_bind=true 且显式设置 FORGE_CONFIRM_PUBLIC_BIND。", file=sys.stderr)
        print("[forge] 确需对外时，先配置反向代理、HTTPS 与强认证，再设置环境变量 FORGE_CONFIRM_PUBLIC_BIND=I_UNDERSTAND_PUBLIC_EXPOSURE。", file=sys.stderr)
        return 3
    if not is_loopback(host):
        print("[forge][SECURITY WARNING] 公网监听已显式确认；请确认反向代理、HTTPS、强认证和防火墙均已配置。", file=sys.stderr)
    api.START_TIME = time.time()
    try:
        httpd = ThreadingHTTPServer((host, port), ForgeHTTPRequestHandler)
    except OSError as exc:
        print("[forge] 启动失败：%s:%s 绑定失败：%s" % (host, port, exc), file=sys.stderr)
        return 2
    # Signed data-only updates run in the background; no creator-facing settings UI.
    try:
        from core import data_updates
        data_updates.start_background_checker()
    except Exception as exc:
        print("[forge] 后台数据更新未启动：%s" % type(exc).__name__, file=sys.stderr)
    # Local asset snapshots run independently; remote GPU hosts are reported as not configured
    # until a platform transfer adapter has been implemented and verified.
    try:
        from core import backup
        backup.start_background()
    except Exception as exc:
        print("[forge] 本地资产备份未启动：%s" % type(exc).__name__, file=sys.stderr)
    print("[forge] 云GPU开发工作台 已启动：http://%s:%d/" % (host, port))
    print("[forge] 静态资源：/static/index.html | /static/app.js | /static/style.css")
    print("[forge] 写操作需 header X-Forge-Token（凭据优先从环境变量或 data/.env 读取）")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[forge] 收到中断，正在退出……")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
