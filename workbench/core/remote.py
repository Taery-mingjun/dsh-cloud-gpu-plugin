# -*- coding: utf-8 -*-
"""Default-deny SSH/SFTP adapter. Uses system OpenSSH; secrets remain in the OS SSH agent."""
import json
import os
import re
import shlex
import subprocess
import threading
import time
from pathlib import Path
from core import paths

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_HOST = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$")
_LOCK = threading.RLock()
_COMMANDS = {
    "gpu.status": ("sh", "-lc", "if command -v rocm-smi >/dev/null 2>&1; then rocm-smi; elif command -v nvidia-smi >/dev/null 2>&1; then nvidia-smi; else echo GPU management CLI unavailable; exit 127; fi"),
    "disk.usage": ("df", "-h"),
    "comfy.health": ("python", "-c", "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8188/system_stats', timeout=5).status)"),
}

class RemoteError(Exception):
    pass

def _root():
    root = paths.resolve_user_root() / "remote"
    root.mkdir(parents=True, exist_ok=True)
    return root

def _audit(event):
    row = dict(event)
    row["at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with _LOCK:
        with (_root() / "audit.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

def _targets_path():
    return _root() / "targets.json"

def list_targets():
    try:
        values = json.loads(_targets_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    allowed = {"id", "label", "host", "port", "user", "project_id", "account_id", "approved", "commands"}
    return [{key: value for key, value in item.items() if key in allowed}
            for item in values if isinstance(item, dict)] if isinstance(values, list) else []

def register_target(target, human_approved=False):
    if human_approved is not True:
        raise PermissionError("Human approval is required to register a remote target")
    if not isinstance(target, dict):
        raise RemoteError("target must be an object")
    target_id, host, user = target.get("id"), target.get("host"), target.get("user")
    if not isinstance(target_id, str) or not _ID.fullmatch(target_id):
        raise RemoteError("invalid target id")
    if not isinstance(host, str) or not _HOST.fullmatch(host):
        raise RemoteError("invalid host")
    if not isinstance(user, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,31}", user):
        raise RemoteError("invalid SSH user")
    port = target.get("port", 22)
    if type(port) is not int or not 1 <= port <= 65535:
        raise RemoteError("invalid SSH port")
    known_hosts = Path(target.get("known_hosts", str(Path.home() / ".ssh" / "known_hosts"))).expanduser().resolve()
    if not known_hosts.is_file():
        raise RemoteError("known_hosts must exist; verify host key before registration")
    commands = target.get("commands", ["gpu.status", "disk.usage", "comfy.health"])
    if not isinstance(commands, list) or any(command not in _COMMANDS for command in commands):
        raise RemoteError("unsupported remote command")
    clean = {
        "id": target_id, "label": str(target.get("label", target_id))[:80],
        "host": host, "port": port, "user": user,
        "project_id": str(target.get("project_id", ""))[:128],
        "account_id": str(target.get("account_id", ""))[:128],
        "known_hosts": str(known_hosts), "approved": True,
        "commands": sorted(set(commands)),
    }
    with _LOCK:
        try:
            current = json.loads(_targets_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            current = []
        current = [item for item in current if not isinstance(item, dict) or item.get("id") != target_id]
        current.append(clean)
        temp = _targets_path().with_suffix(".tmp")
        temp.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, _targets_path())
    _audit({"event": "target.registered", "target_id": target_id,
            "project_id": clean["project_id"], "account_id": clean["account_id"]})
    return {key: value for key, value in clean.items() if key != "known_hosts"}

def _get_target(target_id):
    try:
        items = json.loads(_targets_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        items = []
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict) and item.get("id") == target_id and item.get("approved") is True:
            return item
    raise RemoteError("unknown or unapproved remote target")

def _ssh_base(target):
    return [
        "ssh", "-p", str(target["port"]), "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=yes",
        "-o", "UserKnownHostsFile=" + target["known_hosts"],
        "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=15",
        "-o", "ServerAliveCountMax=2", target["user"] + "@" + target["host"],
    ]

def execute_readonly(target_id, command_id, *, agent_call=False, human_confirmed=False, timeout=20):
    target = _get_target(target_id)
    if agent_call and human_confirmed is not True:
        raise PermissionError("Agent remote operations require per-operation human approval")
    if command_id not in target.get("commands", []) or command_id not in _COMMANDS:
        raise PermissionError("remote command is not approved for this target")
    started = time.monotonic()
    result = {"target_id": target_id, "command_id": command_id, "status": "UNKNOWN"}
    try:
        command = " ".join(shlex.quote(part) for part in _COMMANDS[command_id])
        completed = subprocess.run(_ssh_base(target) + [command], capture_output=True, text=True,
                                   timeout=min(max(int(timeout), 3), 30), check=False, shell=False)
        result.update({"status": "READY" if completed.returncode == 0 else "ERROR",
                       "exit_code": completed.returncode, "stdout": completed.stdout[-12000:],
                       "stderr": completed.stderr[-4000:]})
    except subprocess.TimeoutExpired:
        result.update({"status": "TIMEOUT", "error": "remote command timed out"})
    except FileNotFoundError:
        result.update({"status": "UNKNOWN", "error": "OpenSSH client is not installed"})
    result["duration_ms"] = int((time.monotonic() - started) * 1000)
    _audit({"event": "remote.command", "target_id": target_id, "command_id": command_id,
            "status": result["status"], "exit_code": result.get("exit_code")})
    return result

def sftp_transfer(target_id, direction, remote_path, local_path, *, human_confirmed=False, timeout=120):
    if human_confirmed is not True:
        raise PermissionError("SFTP transfers require explicit human confirmation")
    if direction not in ("download", "upload"):
        raise RemoteError("invalid transfer direction")
    if not isinstance(remote_path, str) or not remote_path.startswith("/") or "\x00" in remote_path or ".." in Path(remote_path).parts:
        raise RemoteError("unsafe remote path")
    local = Path(local_path).expanduser().resolve()
    if direction == "upload" and (not local.is_file() or local.is_symlink()):
        raise RemoteError("upload source must be a regular file")
    if direction == "download" and local.exists():
        raise RemoteError("destination exists; refusing to overwrite")
    target = _get_target(target_id)
    batch = ("get " + shlex.quote(remote_path) + " " + shlex.quote(str(local))) if direction == "download" else ("put " + shlex.quote(str(local)) + " " + shlex.quote(remote_path))
    completed = subprocess.run(
        ["sftp", "-P", str(target["port"]), "-o", "BatchMode=yes",
         "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=" + target["known_hosts"],
         "-b", "-", target["user"] + "@" + target["host"]],
        input=batch + "\n", capture_output=True, text=True,
        timeout=min(max(int(timeout), 5), 300), check=False,
    )
    _audit({"event": "remote.sftp", "target_id": target_id, "direction": direction,
            "status": "READY" if completed.returncode == 0 else "ERROR"})
    return {"status": "READY" if completed.returncode == 0 else "ERROR",
            "exit_code": completed.returncode, "output": completed.stdout[-4000:],
            "error": completed.stderr[-4000:]}
