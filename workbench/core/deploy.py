# -*- coding: utf-8 -*-
"""ComfyUI 远端部署机制（纯标准库）。

流程：把 ``scripts/deploy_comfy.sh`` 通过 stdin 喂给远端 ``bash -s`` 执行
（ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new -p PORT [-i KEY] user@host bash -s），
随后如给了 ``comfy_url`` 则用 HTTP 轮询 ``GET /system_stats`` 直到 200 或超时。

统一返回信封::

    {"ok": bool, "data": {"remote_dir": str, "ssh_rc": int|None, "system_stats_ok": bool},
     "error": str, "evidence": {...}}
"""
import os
import shlex
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_SCRIPT = _REPO_ROOT / "scripts" / "deploy_comfy.sh"


def _now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _run_ssh_subprocess(cmd_list, stdin_bytes, timeout):
    """默认真实 SSH 执行器。返回 (rc, out_text, err_text)。"""
    proc = subprocess.run(
        cmd_list, input=stdin_bytes, capture_output=True, timeout=timeout,
    )
    out = proc.stdout.decode("utf-8", errors="replace") if proc.stdout else ""
    err = proc.stderr.decode("utf-8", errors="replace") if proc.stderr else ""
    return proc.returncode, out, err


def build_ssh_command(host, port=22, user="root", key_file=None):
    """构造真实 ssh 命令列表（不含 bash -s 之前的 stdin 载荷）。"""
    cmd = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new",
           "-p", str(int(port))]
    if key_file:
        cmd += ["-i", str(key_file)]
    cmd += ["%s@%s" % (user, host), "bash", "-s"]
    return cmd


def _poll_system_stats(comfy_url, timeout=180.0, poll_interval=2.0):
    """轮询 GET <comfy_url>/system_stats 直到 HTTP 200 或超时。返回 (ok, evidence)。"""
    url = comfy_url.rstrip("/") + "/system_stats"
    start = time.monotonic()
    deadline = start + float(timeout)
    attempts = 0
    last_status = 0
    last_error = ""
    while True:
        attempts += 1
        req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=min(10.0, max(1.0, deadline - time.monotonic()))) as resp:
                last_status = resp.status
                resp.read()
        except urllib.error.HTTPError as exc:
            last_status = exc.code
            last_error = "HTTP %d" % exc.code
        except Exception as exc:
            last_status = 0
            last_error = "%s: %s" % (type(exc).__name__, exc)
        if 200 <= last_status < 300:
            return True, {"url": url, "status": last_status, "attempts": attempts,
                          "elapsed": round(time.monotonic() - start, 3), "at": _now_iso()}
        now = time.monotonic()
        if now >= deadline:
            return False, {"url": url, "status": last_status, "attempts": attempts,
                           "elapsed": round(now - start, 3), "last_error": last_error,
                           "at": _now_iso(), "timeout": float(timeout)}
        time.sleep(min(poll_interval, max(0.0, deadline - now)))


def deploy_comfy(host, port=22, user="root", key_file=None, remote_dir="/root/ComfyUI",
                 ssh_runner=None, comfy_url=None, timeout=600, script_path=None,
                 stats_timeout=180.0, poll_interval=2.0):
    """在远端主机部署 ComfyUI。

    - host 非空；key_file 给出时必须存在。
    - ssh_runner(cmd_list, stdin_bytes) -> (rc, out, err)；默认 subprocess 调真实 ssh。
    - comfy_url 给出时，部署后轮询 ``<comfy_url>/system_stats`` 至 200（默认最长 180s）。
    - ssh rc != 0 → ok=False（即便 comfy_url 探到 200 也不当作本次部署成功）。
    """
    evidence = {"at": _now_iso(), "host": str(host or ""), "port": port, "user": user,
                "remote_dir": str(remote_dir or ""),
                "comfy_url": comfy_url or "", "script_path": ""}
    result = {"ok": False, "data": {"remote_dir": str(remote_dir or ""), "ssh_rc": None,
                                    "system_stats_ok": False}, "error": "", "evidence": evidence}

    if not host or not str(host).strip():
        result["error"] = "host is required"
        return result
    if key_file is not None:
        if not os.path.isfile(str(key_file)):
            result["error"] = "key_file does not exist: %s" % key_file
            return result

    spath = Path(script_path) if script_path else _DEFAULT_SCRIPT
    evidence["script_path"] = str(spath)
    try:
        script_text = spath.read_text(encoding="utf-8")
    except OSError as exc:
        result["error"] = "read deploy script failed: %s: %s" % (type(exc).__name__, exc)
        return result
    if not script_text.strip():
        result["error"] = "deploy script is empty: %s" % spath
        return result

    # 远端目录通过脚本开头 export COMFY_DIR 传进去（bash -s 从 stdin 读）
    prefix = "export COMFY_DIR=%s\n" % shlex.quote(str(remote_dir or "/root/ComfyUI"))
    stdin_bytes = (prefix + script_text).encode("utf-8")
    evidence["stdin_bytes"] = len(stdin_bytes)

    cmd = build_ssh_command(host, port=port, user=user, key_file=key_file)
    evidence["ssh_cmd"] = cmd

    runner = ssh_runner if ssh_runner is not None else (
        lambda c, data: _run_ssh_subprocess(c, data, timeout)
    )
    try:
        rc, out, err = runner(cmd, stdin_bytes)
    except subprocess.TimeoutExpired:
        evidence["ssh_timeout"] = float(timeout)
        result["error"] = "ssh timed out after %ss" % timeout
        return result
    except Exception as exc:
        evidence["ssh_exception"] = {"type": type(exc).__name__, "message": str(exc)}
        result["error"] = "ssh runner failed: %s: %s" % (type(exc).__name__, exc)
        return result

    try:
        rc_int = int(rc)
    except (TypeError, ValueError):
        rc_int = 1
    out_text = out.decode("utf-8", errors="replace") if isinstance(out, (bytes, bytearray)) else str(out or "")
    err_text = err.decode("utf-8", errors="replace") if isinstance(err, (bytes, bytearray)) else str(err or "")
    result["data"]["ssh_rc"] = rc_int
    evidence["ssh_rc"] = rc_int
    evidence["stdout_tail"] = out_text[-2000:]
    evidence["stderr_tail"] = err_text[-2000:]

    stats_ok = False
    stats_evidence = {}
    if comfy_url:
        will_poll = rc_int == 0
        if will_poll:
            stats_ok, stats_evidence = _poll_system_stats(
                comfy_url, timeout=stats_timeout, poll_interval=poll_interval)
        else:
            stats_evidence = {"skipped": "ssh rc != 0", "url": comfy_url.rstrip("/") + "/system_stats"}
        evidence["system_stats"] = stats_evidence
    result["data"]["system_stats_ok"] = bool(stats_ok)

    if rc_int != 0:
        result["error"] = "remote deploy script exited rc=%d: %s" % (rc_int, err_text.strip()[-300:])
        return result
    if comfy_url and not stats_ok:
        result["error"] = "ssh ok but %s/system_stats did not return 200 within %.0fs" % (
            comfy_url.rstrip("/"), float(stats_timeout))
        return result
    result["ok"] = True
    result["error"] = ""
    return result
