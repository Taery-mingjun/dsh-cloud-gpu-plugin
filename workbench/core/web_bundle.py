# -*- coding: utf-8 -*-
"""前端资源封包（二进制发行态专用，单一实现）。

用途：避免 web/ 下的前端源码明文随安装包分发。
性质：zip + 0x5A XOR 轻量混淆，仅防随手解压，不是加密；WebView 运行时
必须拿到明文才能执行，因此不构成对抗逆向的安全边界。
"""
import io
import os
import zipfile

XOR_MASK = 0x5A
FIXED_TIME = (2026, 12, 25, 0, 0, 0)


def encode(web_dir):
    """把 web_dir 下所有文件封成单一 bytes，返回 (raw, names)。"""
    buf = io.BytesIO()
    names = []
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for dirpath, _, filenames in os.walk(web_dir):
            for fn in sorted(filenames):
                full = os.path.join(dirpath, fn)
                rel = os.path.relpath(full, web_dir).replace("\\", "/")
                info = zipfile.ZipInfo(rel, date_time=FIXED_TIME)
                info.compress_type = zipfile.ZIP_DEFLATED
                with open(full, "rb") as fh:
                    zf.writestr(info, fh.read())
                names.append(rel)
    return bytes(b ^ XOR_MASK for b in buf.getvalue()), sorted(names)


def decode(raw):
    """解包 bytes -> {rel: payload}；损坏时抛异常（fail closed）。"""
    plain = bytes(b ^ XOR_MASK for b in raw)
    with zipfile.ZipFile(io.BytesIO(plain)) as zf:
        return {name: zf.read(name) for name in zf.namelist()}


def is_source_leak(rel):
    """判断发行目录中的相对路径是否属于本产品源码泄漏。

    允许 pywebview 第三方运行时自带的 webview/js/* 资源；禁止本产品前端
    明文 web/ 目录与任何 .py/.js/.css/.html/.md/.b64 源码文件。
    """
    p = rel.replace("\\", "/")
    if p.startswith("web/") or "/web/" in p:
        return True
    if p.endswith((".py", ".b64", ".md", ".css", ".html")):
        return True
    if p.endswith(".js") and "/_internal/webview/" not in p and not p.startswith("_internal/webview/"):
        return True
    return False
