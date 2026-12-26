# -*- coding: utf-8 -*-
"""Default-deny SSH/SFTP connector with audited, collision-safe file transfers."""
import hashlib
import json
import os
import re
import shlex
import subprocess
import threading
import time
import uuid
from pathlib import Path, PurePosixPath
from core import paths
from core import atomic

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
    atomic.append_text_locked(str(_root() / "audit.jsonl"),
                              json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

def _targets_path():
    return _root() / "targets.json"

def list_targets(include_connection_details=False):
    try:
        values = json.loads(_targets_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    allowed = ({"id", "label", "host", "port", "user", "project_id", "account_id", "approved", "commands"}
               if include_connection_details else {"id", "label", "approved", "commands"})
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
    if not isinstance(commands, list) or any(not isinstance(c, str) or c not in _COMMANDS for c in commands):
        raise RemoteError("unsupported remote command")
    clean = {"id": target_id, "label": str(target.get("label", target_id))[:80],
             "host": host, "port": port, "user": user,
             "project_id": str(target.get("project_id", ""))[:128],
             "account_id": str(target.get("account_id", ""))[:128],
             "known_hosts": str(known_hosts), "approved": True,
             "commands": sorted(set(commands))}
    def load():
        try:
            value = json.loads(_targets_path().read_text(encoding="utf-8"))
            return value if isinstance(value, list) else []
        except (OSError, ValueError):
            return []
    def mutate(current):
        current[:] = [item for item in current if not isinstance(item, dict) or item.get("id") != target_id]
        current.append(clean)
    atomic.atomic_write_json_locked(str(_targets_path()), load, mutate, default=[])
    _audit({"event": "target.registered", "target_id": target_id,
            "project_id": clean["project_id"], "account_id": clean["account_id"]})
    return {key: value for key, value in clean.items() if key != "known_hosts"}

def _get_target(target_id):
    if not isinstance(target_id, str) or not _ID.fullmatch(target_id):
        raise RemoteError("invalid target id")
    try:
        items = json.loads(_targets_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        items = []
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict) and item.get("id") == target_id and item.get("approved") is True:
            known_hosts = Path(item.get("known_hosts", "")).expanduser()
            if not known_hosts.is_file():
                raise RemoteError("known_hosts is missing; remote access blocked")
            return item
    raise RemoteError("unknown or unapproved remote target")

def _ssh_base(target):
    return ["ssh", "-p", str(target["port"]), "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=" + target["known_hosts"],
            "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=15",
            "-o", "ServerAliveCountMax=2", target["user"] + "@" + target["host"]]

def execute_readonly(target_id, command_id, *, agent_call=False, human_confirmed=False, timeout=20):
    target = _get_target(target_id)
    if human_confirmed is not True:
        raise PermissionError("Remote probes require an explicit per-operation approval")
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

def _safe_remote_path(value):
    if not isinstance(value, str) or not value.startswith("/") or len(value) > 2048:
        raise RemoteError("remote path must be an absolute POSIX path")
    if any(ch in value for ch in ("\x00", "\r", "\n", "\\", "*", "?", "[", "]")):
        raise RemoteError("remote path contains unsupported characters")
    parts = PurePosixPath(value).parts
    if any(part in (".", "..") for part in parts):
        raise RemoteError("remote path traversal rejected")
    return value

def _sftp(target, batch, timeout):
    return subprocess.run(
        ["sftp", "-P", str(target["port"]), "-o", "BatchMode=yes",
         "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=" + target["known_hosts"],
         "-o", "ConnectTimeout=10", "-b", "-", target["user"] + "@" + target["host"]],
        input=batch + "\n", capture_output=True, text=True,
        timeout=min(max(int(timeout), 5), 300), check=False)

def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

def sftp_transfer(target_id, direction, remote_path, local_path, *, human_confirmed=False, timeout=120):
    if human_confirmed is not True:
        raise PermissionError("SFTP transfers require explicit human confirmation")
    if direction not in ("download", "upload"):
        raise RemoteError("invalid transfer direction")
    remote_path = _safe_remote_path(remote_path)
    if not isinstance(local_path, str) or any(ord(ch) < 32 or ord(ch) == 127 for ch in local_path):
        raise RemoteError("local path contains unsupported control characters")
    raw_local = Path(local_path).expanduser()
    if raw_local.is_symlink():
        raise RemoteError("symbolic-link local paths are not allowed")
    local = raw_local.absolute()
    if not local.name or local.name in (".", ".."):
        raise RemoteError("invalid local file path")
    if direction == "upload":
        if not local.is_file():
            raise RemoteError("upload source must be a regular file")
        if local.stat().st_size > 10 * 1024 * 1024 * 1024:
            raise RemoteError("file exceeds 10 GiB transfer limit")
    else:
        if local.exists() or not local.parent.is_dir():
            raise RemoteError("download destination must be a new file in an existing directory")
    target = _get_target(target_id)
    transfer_id = uuid.uuid4().hex
    staging_remote = remote_path + ".cgw-part-" + transfer_id
    staging_local = local.with_name("." + local.name + ".cgw-part-" + transfer_id)
    started = time.monotonic()
    status, digest, size = "ERROR", "", 0
    try:
        if direction == "download":
            batch = "get " + shlex.quote(remote_path) + " " + shlex.quote(str(staging_local))
            completed = _sftp(target, batch, timeout)
            if completed.returncode != 0 or not staging_local.is_file():
                raise RemoteError((completed.stderr or completed.stdout or "SFTP download failed")[-1000:])
            size, digest = staging_local.stat().st_size, _sha256(staging_local)
            # Atomic no-overwrite publication on the local filesystem.
            try:
                os.link(staging_local, local)
            except FileExistsError:
                raise RemoteError("download destination appeared during transfer; refusing overwrite")
            staging_local.unlink()
        else:
            digest, size = _sha256(local), local.stat().st_size
            # Upload to a unique temporary name, then use SFTP rename. Standard
            # SFTP rename refuses an existing destination; no POSIX overwrite extension is requested.
            put = _sftp(target, "put " + shlex.quote(str(local)) + " " + shlex.quote(staging_remote), timeout)
            if put.returncode != 0:
                raise RemoteError((put.stderr or put.stdout or "SFTP upload failed")[-1000:])
            rename = _sftp(target, "rename " + shlex.quote(staging_remote) + " " + shlex.quote(remote_path), timeout)
            if rename.returncode != 0:
                _sftp(target, "rm " + shlex.quote(staging_remote), timeout)
                raise RemoteError((rename.stderr or rename.stdout or "remote rename failed; target not replaced")[-1000:])
        status = "READY"
        return {"status": status, "transfer_id": transfer_id, "direction": direction,
                "size_bytes": size, "sha256": digest, "duration_ms": int((time.monotonic()-started)*1000)}
    except subprocess.TimeoutExpired:
        status = "TIMEOUT"
        raise RemoteError("SFTP transfer timed out; any staging file is not published")
    finally:
        if staging_local.exists():
            try:
                staging_local.unlink()
            except OSError:
                pass
        _audit({"event": "remote.sftp", "transfer_id": transfer_id, "target_id": target_id,
                "direction": direction, "status": status, "size_bytes": size, "sha256": digest})
