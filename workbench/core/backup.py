# -*- coding: utf-8 -*-
"""Incremental local backup for creator-owned GPU assets.

Only explicitly allow-listed roots are scanned. Symlinks and credential-like
files are excluded. Backups are local snapshots with SHA-256 manifests.
"""
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import tarfile
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

from core import paths, store

_CATEGORIES = ("model_matrix", "scripts", "media", "prompts")
_DEFAULT_RELATIVE_ROOTS = {
    "model_matrix": ("data/model-matrix", "data/model_matrix", "data/matrix", "model-matrix"),
    "scripts": ("scripts", "tools", "data/scripts", "telemetry", "open_card.py", "deploy.sh", "probe_live.py", "stop_instance.py", "motion.py", "amd_collect.py", "amd_redeem_prep.py", "run.py", "resume.py", "project_audit.py"),
    "media": ("data/library",),
    "prompts": ("data/prompts", "prompts", "data/batches.json", "data/library_state.json", "data/workflows.json", "data/recipes.json"),
}
_EXCLUDED_DIRS = {
    ".git", ".hg", ".svn", ".venv", "venv", "env", "__pycache__",
    "node_modules", ".cache", ".ssh", ".aws", ".gnupg", ".azure", ".kube",
    ".config", "_trash", "_rejected",
}
_EXCLUDED_NAMES = {
    ".env", ".env.local", ".env.production", "credentials.json",
    "cookies.json", "cookie.txt", "secrets.json", "token.json",
    "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa", "authorized_keys",
}
_EXCLUDED_FRAGMENTS = (
    "credential", "secret", "cookie", "password",
    "private_key", "session_vault", "auth_state",
)
_LOCK = threading.RLock()
_THREAD = None
_STOP = threading.Event()
_STATUS = {
    "state": "NOT_RUN", "last_run_at": None, "last_success_at": None,
    "files": 0, "bytes": 0, "skipped": 0, "errors": [],
    "destination": "", "remote_gpu_sync": "NOT_DEPLOYED", "category_counts": {},
}
_INTERVAL_SECONDS = 15 * 60


class BackupError(ValueError):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat()


def _backup_root():
    configured = os.environ.get("FORGE_BACKUP_DIR", "").strip()
    if configured:
        root = Path(configured).expanduser()
        if not root.is_absolute():
            raise BackupError("FORGE_BACKUP_DIR must be an absolute path")
        return root.resolve()
    return (paths.resolve_user_root() / "backups").resolve()


def _source_roots():
    cfg = store.load_config()
    configured = cfg.get("backup_sources", {})
    roots = {}
    for category in _CATEGORIES:
        values = configured.get(category) if isinstance(configured, dict) else None
        use_defaults = values is None
        if use_defaults:
            values = [
                str((Path(store.DATA_DIR) / item[5:]) if item.startswith("data/")
                    else (paths.PRODUCT_ROOT / item))
                for item in _DEFAULT_RELATIVE_ROOTS[category]
            ]
        if not isinstance(values, list):
            raise BackupError("backup_sources.%s must be a list" % category)
        accepted = []
        for raw in values:
            if not isinstance(raw, str) or not raw.strip():
                continue
            path = Path(raw).expanduser()
            if not path.is_absolute():
                path = paths.PRODUCT_ROOT / path
            if path.is_symlink():
                continue
            accepted.append(path.absolute())
        if category == "model_matrix" and use_defaults:
            try:
                from core import data_updates
                matrix_file = data_updates.resolve_data_file(
                    "matrix/catalog.json", paths.PRODUCT_ROOT / "data" / "public-matrix.json"
                )
                if matrix_file:
                    accepted.append(Path(matrix_file).absolute())
            except Exception:
                pass
        roots[category] = accepted
    return roots


def _excluded(path):
    name = path.name.lower()
    if name.startswith(".env") or name in _EXCLUDED_NAMES or name.endswith((".pem", ".key", ".p12", ".pfx", ".ppk")):
        return True
    if any(fragment in name for fragment in _EXCLUDED_FRAGMENTS) or name == "token" or "_token" in name:
        return True
    return any(part.lower() in _EXCLUDED_DIRS for part in path.parts)


def _iter_files(root):
    if not root.exists() or root.is_symlink() or _excluded(root):
        return
    if root.is_file():
        if not _excluded(root):
            yield root
        return
    if not root.is_dir():
        return
    for directory, dirs, files in os.walk(str(root), followlinks=False):
        base = Path(directory)
        dirs[:] = [
            name for name in dirs
            if name.lower() not in _EXCLUDED_DIRS
            and not name.startswith(".")
            and not (base / name).is_symlink()
            and not _excluded(base / name)
        ]
        for name in files:
            path = base / name
            if path.is_symlink() or _excluded(path) or not path.is_file():
                continue
            yield path


def _safe_json_file(path):
    """Reject credential-bearing JSON, scripts, and configuration files."""
    suffix = path.suffix.lower()
    scan_suffixes = (".json", ".py", ".sh", ".bat", ".cmd", ".ps1",
                     ".js", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".txt", ".md", ".jsonl")
    if suffix not in scan_suffixes:
        return True
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False

    forbidden = ("cookie", "password", "secret", "credential",
                 "authorization", "private_key", "api_key", "access_key",
                 "access_token", "refresh_token", "auth_token")
    secret_patterns = (
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
        re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]{16,}"),
        re.compile(r"""(?i)(?:api[_-]?key|access[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token|[A-Za-z0-9_-]*token|private[_-]?key|cookie|password|secret|authorization)\s*[:=]\s*['"][^'"]{8,}['"]"""),
        re.compile(r"""(?i)(?:api[_-]?key|access[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token|[A-Za-z0-9_-]*token|private[_-]?key|cookie|password|secret|authorization)\s*[:=]\s*[A-Za-z0-9._~+/-]{16,}"""),
        re.compile(r"(?i)https?://[^/\s:@]+:[^/\s@]{8,}@"),
        re.compile(r"\b(?:ghp|github_pat|sk)-[A-Za-z0-9_-]{20,}\b"),
    )
    if suffix == ".json":
        try:
            value = json.loads(text)
        except ValueError:
            return False

        def inspect(node):
            if isinstance(node, dict):
                for key, child in node.items():
                    normalized = str(key).lower()
                    if (any(fragment in normalized for fragment in forbidden)
                            or normalized == "token" or normalized.endswith("_token")):
                        return False
                    if not inspect(child):
                        return False
            elif isinstance(node, list):
                return all(inspect(child) for child in node)
            elif isinstance(node, str):
                return not any(pattern.search(node) for pattern in secret_patterns)
            return True

        if not inspect(value):
            return False
    return not any(pattern.search(line) for line in text.splitlines()
                   for pattern in secret_patterns)


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_manifest(root):
    path = root / "manifest.json"
    if not path.exists():
        return {"schema": 1, "created_at": _now(), "items": []}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            value = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError):
        raise BackupError("existing_manifest_invalid_preserve_backup")
    if not isinstance(value, dict) or value.get("schema") != 1 or not isinstance(value.get("items"), list):
        raise BackupError("existing_manifest_schema_invalid_preserve_backup")
    return value


def _safe_backup_target(root, relative):
    rel = Path(relative)
    if rel.is_absolute() or ".." in rel.parts or not rel.parts:
        raise BackupError("unsafe_backup_target_path")
    base = root.resolve()
    current = base
    for part in rel.parts[:-1]:
        current = current / part
        if current.is_symlink():
            raise BackupError("backup_target_parent_is_symlink")
        current.mkdir(exist_ok=True)
        if os.name != "nt":
            os.chmod(current, 0o700)
        try:
            current.resolve().relative_to(base)
        except ValueError:
            raise BackupError("backup_target_escapes_backup_root")
    target = current / rel.parts[-1]
    if target.is_symlink():
        raise BackupError("backup_target_is_symlink")
    try:
        target.parent.resolve().relative_to(base)
    except ValueError:
        raise BackupError("backup_target_escapes_backup_root")
    return target


def _atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp-" + str(os.getpid()))
    with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, sort_keys=True, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    if os.name != "nt":
        os.chmod(temporary, 0o600)
    os.replace(temporary, path)


_REMOTE_PATHS = {
    "scripts": ("custom_nodes", "scripts"),
    "media": ("output", "input"),
    "prompts": ("user/default/workflows", "workflows"),
}


def _remote_deployment():
    """Return a validated, already-deployed SSH endpoint without exposing key material."""
    try:
        from core import studio
        state = studio._state()
        deployment = state.get("deployment") if isinstance(state, dict) else None
        if not isinstance(deployment, dict) or deployment.get("status") != "DEPLOYED":
            return None, "NOT_DEPLOYED"
        host = str(deployment.get("host") or "").strip()
        user = str(deployment.get("user") or "root").strip()
        try:
            port = int(deployment.get("port", 22))
        except (TypeError, ValueError):
            return None, "INVALID_ENDPOINT"
        remote_dir = str(deployment.get("remote_dir") or "/root/ComfyUI").strip()
        if (not host or not re.fullmatch(r"[A-Za-z0-9.-]+", host)
                or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", user)
                or not 1 <= port <= 65535 or not remote_dir.startswith("/")
                or "\x00" in remote_dir or "\n" in remote_dir):
            return None, "INVALID_ENDPOINT"
        cfg = store.load_config()
        key_file = str(deployment.get("key_file_path") or cfg.get("ssh_key_file") or "").strip()
        if key_file:
            key_file = str(Path(key_file).expanduser())
            if not os.path.isfile(key_file):
                return None, "SSH_KEY_UNAVAILABLE"
        return {"host": host, "user": user, "port": port,
                "remote_dir": remote_dir, "key_file": key_file,
                "instance_marker": str(deployment.get("deployed_at") or deployment.get("started_at") or "")}, ""
    except Exception as exc:
        return None, "ENDPOINT_READ_FAILED_%s" % type(exc).__name__


def _remote_since(state, category):
    value = state.get(category, "")
    if isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed.strftime("%Y-%m-%d %H:%M:%S UTC")
        except ValueError:
            pass
    return "1970-01-01 00:00:00 UTC"


def _validate_remote_archive_member(archive, member, root):
    rel = Path(member.name)
    if _excluded(rel):
        raise BackupError("remote_archive_contains_excluded_file")
    if member.size > 32 * 1024 * 1024 and rel.suffix.lower() in (
            ".json", ".py", ".sh", ".bat", ".cmd", ".ps1", ".js", ".yaml", ".yml", ".toml", ".ini", ".cfg"):
        raise BackupError("remote_script_or_metadata_too_large_to_scan")
    if rel.suffix.lower() not in (
            ".json", ".py", ".sh", ".bat", ".cmd", ".ps1", ".js", ".yaml", ".yml", ".toml", ".ini", ".cfg"):
        return
    stream = archive.extractfile(member)
    if stream is None:
        raise BackupError("remote_archive_member_unreadable")
    payload = stream.read(32 * 1024 * 1024 + 1)
    if len(payload) > 32 * 1024 * 1024:
        raise BackupError("remote_script_or_metadata_too_large_to_scan")
    fd, scan_name = tempfile.mkstemp(prefix=".remote-scan-", suffix=rel.suffix, dir=str(root))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
        if not _safe_json_file(Path(scan_name)):
            raise BackupError("remote_archive_contains_credential_payload")
    finally:
        try:
            os.unlink(scan_name)
        except OSError:
            pass


def _remote_delta(root, endpoint, category, since):
    paths = _REMOTE_PATHS[category]
    remote_paths = " ".join(shlex.quote(item) for item in paths)
    remote_script = (
        "cd -- %s || exit 44; tmp=$(mktemp) || exit 45; "
        "trap 'rm -f \"$tmp\"' EXIT; "
        "for p in %s; do if [ -d \"$p\" ]; then "
        "find \"$p\" -type f -newermt %s -print0 >> \"$tmp\"; fi; done; "
        "if [ -s \"$tmp\" ]; then tar --null --verbatim-files-from -czf - -T \"$tmp\"; "
        "else printf NO_ASSETS; fi"
    ) % (shlex.quote(endpoint["remote_dir"]), remote_paths, shlex.quote(since))
    command = [
        "ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
        "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=30",
        "-o", "ServerAliveCountMax=3", "-p", str(endpoint["port"]),
    ]
    if endpoint["key_file"]:
        command += ["-i", endpoint["key_file"]]
    command += ["%s@%s" % (endpoint["user"], endpoint["host"]), remote_script]
    fd, temporary_name = tempfile.mkstemp(prefix=".remote-backup-", suffix=".tar.gz", dir=str(root))
    os.close(fd)
    temporary = Path(temporary_name)
    try:
        with open(temporary, "wb") as output:
            result = subprocess.run(command, stdout=output, stderr=subprocess.PIPE,
                                    timeout=600, check=False)
        if result.returncode != 0:
            raise BackupError("remote_ssh_failed_%d" % result.returncode)
        with open(temporary, "rb") as probe:
            if probe.read(9) == b"NO_ASSETS":
                temporary.unlink(missing_ok=True)
                return None
        with tarfile.open(str(temporary), "r:gz") as archive:
            members = archive.getmembers()
            for member in members:
                rel = Path(member.name)
                if (rel.is_absolute() or ".." in rel.parts or not member.isfile()
                        or member.issym() or member.islnk()):
                    raise BackupError("remote_archive_contains_unsafe_entry")
                _validate_remote_archive_member(archive, member, root)
        if not members:
            temporary.unlink(missing_ok=True)
            return None
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        target_rel = Path("remote_gpu") / category / ("delta-" + stamp + ".tar.gz")
        target = _safe_backup_target(root, target_rel)
        os.replace(temporary, target)
        return {
            "category": category,
            "source": "ssh://%s@%s:%s/%s" % (
                endpoint["user"], endpoint["host"], endpoint["port"],
                endpoint["remote_dir"].lstrip("/")),
            "relative": "remote-delta-" + stamp + ".tar.gz",
            "backup_path": target_rel.as_posix(),
            "size": target.stat().st_size,
            "sha256": _sha256(target),
        }
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def _remote_backup(root):
    endpoint, endpoint_state = _remote_deployment()
    if endpoint is None:
        return [], [], endpoint_state, None
    state_path = root / "remote_state.json"
    try:
        with open(state_path, "r", encoding="utf-8") as handle:
            remote_state = json.load(handle)
        if not isinstance(remote_state, dict):
            remote_state = {}
    except (OSError, ValueError, UnicodeDecodeError):
        remote_state = {}
    identity = "%s@%s:%s/%s#%s" % (
        endpoint["user"], endpoint["host"], endpoint["port"],
        endpoint["remote_dir"].lstrip("/"),
        endpoint.get("instance_marker", ""))
    if remote_state.get("identity") != identity:
        remote_state = {}
    remote_state["identity"] = identity
    items, errors = [], []
    for category in ("scripts", "media", "prompts"):
        try:
            item = _remote_delta(root, endpoint, category, _remote_since(remote_state, category))
            if item:
                items.append(item)
            remote_state[category] = _now()
        except Exception as exc:
            errors.append({"category": "remote_gpu_" + category,
                           "error": str(exc)[:120] if isinstance(exc, BackupError)
                           else "remote_transfer_failed_%s" % type(exc).__name__})
    remote_state["updated_at"] = _now()
    state = "PARTIAL" if errors else "SUCCESS"
    return items, errors, state, remote_state


def run_backup():
    """Copy configured local/staged roots into an incremental verified snapshot."""
    with _LOCK:
        root = _backup_root()
        root.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            os.chmod(root, 0o700)
        manifest = _load_manifest(root)
        previous = {
            (row.get("category"), row.get("source"), row.get("relative")): row
            for row in manifest["items"] if isinstance(row, dict)
        }
        next_items = []
        errors = []
        copied = copied_bytes = skipped = 0
        roots = _source_roots()
        for category, sources in roots.items():
            for source_index, source in enumerate(sources):
                if not source.exists():
                    continue
                if source.is_symlink() or not (source.is_dir() or source.is_file()):
                    errors.append({"category": category, "source": str(source), "error": "source_not_found"})
                    continue
                for file_path in _iter_files(source):
                    try:
                        if os.path.commonpath((str(file_path.resolve()), str(root.resolve()))) == str(root.resolve()):
                            continue
                    except ValueError:
                        pass
                    if not _safe_json_file(file_path):
                        continue
                    relative = (file_path.name if source.is_file()
                                else file_path.relative_to(source).as_posix())
                    key = (category, str(source), relative)
                    try:
                        digest = _sha256(file_path)
                        size = file_path.stat().st_size
                        previous_row = previous.get(key)
                        target_rel = Path(category) / ("source-%02d" % source_index) / relative
                        target = _safe_backup_target(root, target_rel)
                        if (previous_row and previous_row.get("sha256") == digest
                                and target.is_file() and not target.is_symlink()
                                and _sha256(target) == digest):
                            skipped += 1
                        else:
                            target.parent.mkdir(parents=True, exist_ok=True)
                            temporary = target.with_name(target.name + ".tmp-" + str(os.getpid()))
                            shutil.copy2(str(file_path), str(temporary))
                            if _sha256(temporary) != digest:
                                temporary.unlink(missing_ok=True)
                                raise BackupError("copy_integrity_mismatch")
                            os.replace(temporary, target)
                            if os.name != "nt":
                                source_mode = file_path.stat().st_mode
                                os.chmod(target, 0o700 if source_mode & stat.S_IXUSR else 0o600)
                            copied += 1
                            copied_bytes += size
                        next_items.append({
                            "category": category, "source": str(source),
                            "relative": relative, "backup_path": target_rel.as_posix(),
                            "size": size, "sha256": digest,
                        })
                    except (OSError, BackupError) as exc:
                        errors.append({"category": category, "source": str(source),
                                       "relative": relative, "error": str(exc)[:120]})
        # Keep every prior remote delta archive in the manifest; these archives
        # form the recoverable history of incremental remote snapshots.
        for row in previous.values():
            if not isinstance(row, dict) or not str(row.get("source", "")).startswith("ssh://"):
                continue
            if (not all(key in row for key in ("category", "source", "relative", "backup_path", "size", "sha256"))
                    or isinstance(row.get("size"), bool) or not isinstance(row.get("size"), int)):
                errors.append({"category": "remote_gpu", "error": "previous_archive_manifest_invalid"})
                continue
            rel = Path(str(row.get("backup_path", "")))
            if rel.is_absolute() or ".." in rel.parts:
                errors.append({"category": "remote_gpu", "error": "unsafe_previous_archive_path"})
                continue
            target = root / rel
            try:
                if (target.is_file() and not target.is_symlink()
                        and _sha256(target) == row.get("sha256")):
                    next_items.append(row)
                else:
                    errors.append({"category": "remote_gpu", "error": "previous_archive_missing_or_corrupt"})
            except OSError:
                errors.append({"category": "remote_gpu", "error": "previous_archive_unreadable"})
        remote_items, remote_errors, remote_status, remote_state_data = _remote_backup(root)
        next_items.extend(remote_items)
        errors.extend(remote_errors)
        if any(str(item.get("category", "")).startswith("remote_gpu") for item in errors):
            remote_status = "PARTIAL"
        manifest = {
            "schema": 1, "updated_at": _now(), "items": next_items,
            "summary": {"files": len(next_items), "bytes": sum(row["size"] for row in next_items)},
        }
        _atomic_json(root / "manifest.json", manifest)
        if remote_state_data is not None:
            _atomic_json(root / "remote_state.json", remote_state_data)
        category_counts = {
            category: sum(1 for row in next_items if row["category"] == category)
            for category in _CATEGORIES
        }
        _STATUS.update({
            "state": "PARTIAL" if errors else ("SUCCESS" if next_items else "EMPTY"),
            "last_run_at": _now(),
            "last_success_at": _now() if not errors else _STATUS["last_success_at"],
            "files": len(next_items), "bytes": sum(row["size"] for row in next_items),
            "category_counts": category_counts,
            "copied": copied, "copied_bytes": copied_bytes, "skipped": skipped,
            "errors": errors[:50], "destination": str(root),
            "remote_gpu_sync": remote_status,
        })
        return status()


def verify_backup():
    with _LOCK:
        return _verify_backup_unlocked()


def _open_backup_fd(root, parts):
    """Open a backup object without following symlinks on POSIX.

    Directory-relative opens keep every component anchored to the already-open
    backup root, closing the check/use race present in repeated Path lookups.
    Windows lacks dir_fd support in os.open; there we use O_NOFOLLOW when
    available plus lstat checks, and verify the opened handle with fstat.
    """
    if not parts or any(not part or part in (".", "..") for part in parts):
        raise BackupError("unsafe_manifest_path")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    directory = getattr(os, "O_DIRECTORY", 0)
    if os.name != "nt" and nofollow and directory and os.open in os.supports_dir_fd:
        current_fd = os.open(str(root), flags | directory | nofollow)
        try:
            for part in parts[:-1]:
                next_fd = os.open(part, flags | directory | nofollow, dir_fd=current_fd)
                os.close(current_fd)
                current_fd = next_fd
            result_fd = os.open(parts[-1], flags | nofollow, dir_fd=current_fd)
            info = os.fstat(result_fd)
            if not stat.S_ISREG(info.st_mode):
                os.close(result_fd)
                raise BackupError("backup_object_not_regular_file")
            return result_fd
        finally:
            os.close(current_fd)
    path = root
    for part in parts:
        path = path / part
        try:
            info = path.lstat()
        except OSError:
            raise
        if stat.S_ISLNK(info.st_mode):
            raise BackupError("backup_object_contains_symlink")
    fd = os.open(str(path), flags | nofollow)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode):
        os.close(fd)
        raise BackupError("backup_object_not_regular_file")
    return fd


def _sha256_fd(fd):
    digest = hashlib.sha256()
    os.lseek(fd, 0, os.SEEK_SET)
    while True:
        chunk = os.read(fd, 1024 * 1024)
        if not chunk:
            break
        digest.update(chunk)
    return digest.hexdigest()


def _verify_backup_unlocked():
    root = _backup_root().resolve()
    try:
        manifest_fd = _open_backup_fd(root, ("manifest.json",))
        with os.fdopen(manifest_fd, "rb") as handle:
            manifest = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError, BackupError):
        return {"ok": False, "checked": 0, "failures": [
            {"path": "manifest.json", "error": "manifest_missing_or_invalid"}],
            "manifest_files": 0, "destination": str(root)}
    if not isinstance(manifest, dict) or manifest.get("schema") != 1 or not isinstance(manifest.get("items"), list):
        return {"ok": False, "checked": 0, "failures": [
            {"path": "manifest.json", "error": "manifest_schema_invalid"}],
            "manifest_files": 0, "destination": str(root)}
    if not manifest["items"]:
        return {"ok": False, "checked": 0, "failures": [
            {"path": "manifest.json", "error": "no_assets_backed_up"}],
            "manifest_files": 0, "destination": str(root)}
    checked = 0
    failures = []
    for index, row in enumerate(manifest["items"]):
        if not isinstance(row, dict):
            failures.append({"item": index, "error": "manifest_item_invalid"})
            continue
        try:
            rel = _manifest_backup_path(row.get("backup_path"))
            category = row.get("category")
            digest = row.get("sha256")
            size = row.get("size")
            source = row.get("source", "")
            if category not in _CATEGORIES:
                raise BackupError("manifest_category_invalid")
            if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise BackupError("manifest_hash_invalid")
            if isinstance(size, bool) or not isinstance(size, int) or size < 0:
                raise BackupError("manifest_size_invalid")
            is_remote = isinstance(source, str) and source.startswith("ssh://")
            if is_remote and rel.parts[0] != "remote_gpu":
                raise BackupError("remote_archive_path_invalid")
            if not is_remote and rel.parts[0] != category:
                raise BackupError("local_asset_path_invalid")
            target_fd = _open_backup_fd(root, rel.parts)
            try:
                info = os.fstat(target_fd)
                if info.st_size != size:
                    raise BackupError("backup_object_size_mismatch")
                if _sha256_fd(target_fd) != digest:
                    raise BackupError("backup_object_hash_mismatch")
            finally:
                os.close(target_fd)
            checked += 1
        except (OSError, BackupError) as exc:
            failures.append({"item": index, "path": str(row.get("backup_path", "")),
                             "error": str(exc)[:120]})
    return {"ok": not failures, "checked": checked, "failures": failures[:50],
            "manifest_files": len(manifest["items"]), "destination": str(root)}



def _restore_destination(value):
    if not isinstance(value, str) or not value.strip():
        raise BackupError("restore_destination_required")
    raw = Path(value).expanduser()
    if not raw.is_absolute():
        raise BackupError("restore_destination_must_be_absolute")
    if raw.is_symlink():
        raise BackupError("restore_destination_must_not_be_a_symlink")
    if raw.exists() and not raw.is_dir():
        raise BackupError("restore_destination_must_be_a_directory")
    target = raw.resolve()
    backup = _backup_root().resolve()
    try:
        target.relative_to(backup)
        raise BackupError("restore_destination_overlaps_backup")
    except ValueError:
        pass
    try:
        backup.relative_to(target)
        raise BackupError("restore_destination_overlaps_backup")
    except ValueError:
        pass
    if target.exists() and any(target.iterdir()):
        raise BackupError("restore_destination_must_be_empty")
    return target


def _manifest_backup_path(value):
    from pathlib import PurePosixPath
    if not isinstance(value, str) or not value or "\\" in value or "\x00" in value:
        raise BackupError("unsafe_manifest_path")
    rel = PurePosixPath(value)
    if rel.is_absolute() or any(part in ("", ".", "..") or ":" in part for part in rel.parts):
        raise BackupError("unsafe_manifest_path")
    return rel


def _read_restore_manifest(root):
    try:
        with open(root / "manifest.json", "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError):
        raise BackupError("manifest_missing_or_invalid")
    if not isinstance(manifest, dict) or manifest.get("schema") != 1 or not isinstance(manifest.get("items"), list):
        raise BackupError("manifest_schema_invalid")
    return manifest


def preview_restore(destination):
    """Validate every snapshot object and return a non-mutating restore plan."""
    with _LOCK:
        root = _backup_root().resolve()
        target = _restore_destination(destination)
        manifest = _read_restore_manifest(root)
        plan, failures = [], []
        total_bytes = 0
        for index, row in enumerate(manifest["items"]):
            if not isinstance(row, dict):
                failures.append({"item": index, "error": "manifest_item_invalid"})
                continue
            try:
                rel = _manifest_backup_path(row.get("backup_path"))
                digest = row.get("sha256")
                size = row.get("size")
                category = row.get("category")
                if category not in _CATEGORIES or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                    raise BackupError("manifest_metadata_invalid")
                if isinstance(size, bool) or not isinstance(size, int) or size < 0:
                    raise BackupError("manifest_size_invalid")
                source = row.get("source", "")
                is_remote = isinstance(source, str) and source.startswith("ssh://")
                if is_remote and not rel.parts[0:1] == ("remote_gpu",):
                    raise BackupError("remote_archive_path_invalid")
                if not is_remote and rel.parts[0] != category:
                    raise BackupError("local_asset_path_invalid")
                stored = root
                for part in rel.parts:
                    stored = stored / part
                    if stored.is_symlink():
                        raise BackupError("backup_object_contains_symlink")
                try:
                    stored.resolve().relative_to(root)
                except ValueError:
                    raise BackupError("backup_object_escapes_backup_root")
                if not stored.is_file() or stored.stat().st_size != size or _sha256(stored) != digest:
                    raise BackupError("backup_object_missing_or_corrupt")
                remote_members = 0
                if is_remote:
                    with tarfile.open(str(stored), "r:gz") as archive:
                        members = archive.getmembers()
                        if len(members) > 100000:
                            raise BackupError("remote_archive_member_limit_exceeded")
                        expanded_bytes = 0
                        seen_members = set()
                        for member in members:
                            from pathlib import PurePosixPath
                            member_path = PurePosixPath(member.name)
                            if (member_path.is_absolute() or not member_path.parts
                                    or "\\" in member.name or "\x00" in member.name
                                    or any(part in ("", ".", "..") or ":" in part for part in member_path.parts)
                                    or member.name in seen_members
                                    or not member.isfile() or member.issym() or member.islnk()):
                                raise BackupError("remote_archive_contains_unsafe_entry")
                            seen_members.add(member.name)
                            if member.size < 0 or member.size > 2 * 1024 * 1024 * 1024:
                                raise BackupError("remote_archive_member_size_invalid")
                            expanded_bytes += member.size
                            if expanded_bytes > 100 * 1024 * 1024 * 1024:
                                raise BackupError("remote_archive_expanded_size_limit_exceeded")
                            _validate_remote_archive_member(archive, member, root)
                        remote_members = len(members)
                plan.append({
                    "category": category, "backup_path": rel.as_posix(),
                    "size": size, "remote_archive": is_remote,
                    "archive_members": remote_members,
                })
                total_bytes += size
            except (OSError, BackupError, tarfile.TarError) as exc:
                failures.append({"item": index, "error": str(exc)[:120]})
        return {
            "ok": not failures and bool(plan), "destination": str(target),
            "items": plan, "files": len(plan), "bytes": total_bytes,
            "failures": failures[:50], "will_overwrite": False,
        }


def restore_backup(destination):
    """Restore verified assets into a caller-selected empty directory only."""
    with _LOCK:
        preview = preview_restore(destination)
        if not preview.get("ok"):
            raise BackupError("restore_preview_failed")
        root = _backup_root().resolve()
        target = _restore_destination(destination)
        target.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            os.chmod(target, 0o700)
        restored = 0
        remote_written = set()
        try:
            for item in preview["items"]:
                stored = root.joinpath(*_manifest_backup_path(item["backup_path"]).parts)
                if item["remote_archive"]:
                    category_root = target / "remote_gpu" / item["category"] / "files"
                    with tarfile.open(str(stored), "r:gz") as archive:
                        for member in archive.getmembers():
                            rel = _manifest_backup_path(member.name)
                            output = category_root.joinpath(*rel.parts)
                            output.parent.mkdir(parents=True, exist_ok=True)
                            if os.name != "nt":
                                os.chmod(output.parent, 0o700)
                            rel_key = (item["category"], rel.as_posix())
                            if output.is_symlink() or (output.exists() and rel_key not in remote_written):
                                raise BackupError("restore_target_collision")
                            stream = archive.extractfile(member)
                            if stream is None:
                                raise BackupError("remote_archive_member_unreadable")
                            temporary = output.with_name(output.name + ".restore-tmp-" + str(os.getpid()))
                            try:
                                with stream, open(temporary, "xb") as handle:
                                    shutil.copyfileobj(stream, handle)
                                os.replace(temporary, output)
                            finally:
                                temporary.unlink(missing_ok=True)
                            if os.name != "nt":
                                os.chmod(output, 0o600)
                            remote_written.add(rel_key)
                            restored += 1
                else:
                    output = target.joinpath(*_manifest_backup_path(item["backup_path"]).parts)
                    output.parent.mkdir(parents=True, exist_ok=True)
                    if os.name != "nt":
                        os.chmod(output.parent, 0o700)
                    if output.exists() or output.is_symlink():
                        raise BackupError("restore_target_collision")
                    shutil.copy2(str(stored), str(output))
                    restored += 1
        except Exception:
            # Never leave a partial restore that could be mistaken for complete.
            shutil.rmtree(target, ignore_errors=True)
            raise
        return {"ok": True, "destination": str(target), "restored_files": restored,
                "will_overwrite": False}

def status():
    with _LOCK:
        result = dict(_STATUS)
        result["destination"] = str(_backup_root())
        result["interval_seconds"] = _INTERVAL_SECONDS
        result["categories"] = list(_CATEGORIES)
        result["source_roots"] = {
            category: [str(path) for path in roots]
            for category, roots in _source_roots().items()
        }
        return result


def _loop():
    while not _STOP.is_set():
        try:
            run_backup()
        except Exception as exc:
            with _LOCK:
                _STATUS.update({"state": "FAILED", "last_run_at": _now(),
                                "errors": [{"error": type(exc).__name__}]})
        if _STOP.wait(_INTERVAL_SECONDS):
            break

def start_background():
    """Start one daemon backup worker; initial snapshot runs once at startup."""
    global _THREAD
    with _LOCK:
        if _THREAD and _THREAD.is_alive():
            return False
        _STOP.clear()
        _THREAD = threading.Thread(target=_loop, daemon=True, name="local-asset-backup")
        _THREAD.start()
    return True


def stop_background():
    _STOP.set()
    if _THREAD and _THREAD.is_alive():
        _THREAD.join(timeout=2.0)
