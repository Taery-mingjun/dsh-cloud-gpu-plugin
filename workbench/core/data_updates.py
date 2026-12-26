# -*- coding: utf-8 -*-
"""Signed, data-only hot updates. Program files and ComfyUI extensions are never touched."""
import base64
import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from core import paths
from core.version import get_version

FORMAT_VERSION = 1
CLIENT_VERSION = get_version()
CHECK_INTERVAL_SECONDS = 6 * 60 * 60
MAX_MANIFEST_BYTES = 1024 * 1024
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_FILES = 100
# Public GitHub data-only channels. Replace these constants only when the public
# dependency repository/branch contract changes; never point them at a private repo.
DEFAULT_UPDATE_SOURCES = [
    "https://raw.githubusercontent.com/Taery-mingjun/cloud-gpu-workbench-public/data-updates/stable/manifest.json",
    "https://raw.githubusercontent.com/Taery-mingjun/cloud-gpu-workbench-public/data-updates/backup/manifest.json",
]
# Manifest-declared files are flexible within these narrow, data-only namespaces.
MAX_WORKFLOW_FILES = 60
MAX_RECIPE_FILES = 30
MAX_LEADERBOARD_FILES = 8
ALLOWED_FIXED_FILES = {"matrix/catalog.json"}

_VERSION_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
_LOCK = threading.RLock()
_CHECKER_THREAD = None
_STOP = threading.Event()


class UpdateError(Exception):
    pass


def _root():
    root = Path(paths.resolve_data_updates_dir())
    root.mkdir(parents=True, exist_ok=True)
    (root / "versions").mkdir(parents=True, exist_ok=True)
    return root


def _atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (FileNotFoundError, OSError, ValueError, UnicodeDecodeError):
        return default


def _settings_path():
    return _root() / "settings.json"


def get_settings():
    data = _read_json(_settings_path(), {})
    if not isinstance(data, dict):
        data = {}
    sources = data.get("sources")
    if not isinstance(sources, list) or not sources:
        sources = DEFAULT_UPDATE_SOURCES
    clean = []
    for item in sources[:2]:
        if isinstance(item, str) and item.strip():
            clean.append(item.strip())
    return {
        "auto_update": data.get("auto_update", True) is not False,
        "sources": clean,
        "notice_dismissed": data.get("notice_dismissed") is True,
    }


def save_settings(auto_update=None, sources=None, notice_dismissed=None):
    current = get_settings()
    if auto_update is not None:
        if not isinstance(auto_update, bool):
            raise UpdateError("auto_update must be boolean")
        current["auto_update"] = auto_update
    if sources is not None:
        if not isinstance(sources, list) or len(sources) > 2:
            raise UpdateError("sources must contain at most two manifest URLs")
        clean = []
        for url in sources:
            if not isinstance(url, str) or not url.strip():
                continue
            url = url.strip()
            parsed_source = urlsplit(url)
            if (parsed_source.scheme.lower() != "https" or not parsed_source.hostname
                    or parsed_source.username or parsed_source.password):
                raise UpdateError("update sources must be HTTPS URLs without embedded credentials")
            clean.append(url)
        current["sources"] = clean
    if notice_dismissed is not None:
        current["notice_dismissed"] = bool(notice_dismissed)
    _atomic_json(_settings_path(), current)
    return current


def _semver(value):
    if not isinstance(value, str) or not _VERSION_RE.fullmatch(value):
        raise UpdateError("invalid semantic version")
    return tuple(int(part) for part in value.split("."))


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _trusted_keys():
    path = Path(paths.PRODUCT_ROOT) / "data" / "trusted_data_publishers.json"
    data = _read_json(path, [])
    if not isinstance(data, list):
        raise UpdateError("trusted publisher store has invalid format")
    result = {}
    for entry in data:
        if not isinstance(entry, dict):
            continue
        key_id = entry.get("key_id")
        public_key = entry.get("public_key_pem")
        if isinstance(key_id, str) and key_id and isinstance(public_key, str) and public_key:
            result[key_id] = public_key
    return result


def _verify_manifest(manifest, trusted_keys=None):
    if not isinstance(manifest, dict) or manifest.get("product") != "cloud-gpu-workbench-data":
        raise UpdateError("manifest product identity is invalid")
    required = ("version", "format_version", "min_client_version", "files",
                "package", "key_id", "signature")
    if any(key not in manifest for key in required):
        raise UpdateError("manifest is missing required fields")
    version = _semver(manifest["version"])
    _semver(manifest["min_client_version"])
    if type(manifest["format_version"]) is not int or manifest["format_version"] != FORMAT_VERSION:
        raise UpdateError("unsupported data format version")
    if _semver(CLIENT_VERSION) < _semver(manifest["min_client_version"]):
        raise UpdateError("client version is too old")
    files = manifest["files"]
    if not isinstance(files, dict) or not files or len(files) > MAX_FILES:
        raise UpdateError("manifest files must be a non-empty object")
    for name in files:
        _validate_package_path(name)
    if (sum(name.startswith("workflows/") for name in files) > MAX_WORKFLOW_FILES
            or sum(name.startswith("recipes/") for name in files) > MAX_RECIPE_FILES
            or sum(name.startswith("leaderboard/") for name in files) > MAX_LEADERBOARD_FILES):
        raise UpdateError("manifest exceeds a public data namespace file limit")
    for name, digest in files.items():
        _validate_package_path(name)
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise UpdateError("invalid SHA256 for %s" % name)
    package = manifest["package"]
    if not isinstance(package, dict):
        raise UpdateError("package descriptor must be an object")
    package_url = package.get("url")
    parsed_package_url = urlsplit(package_url) if isinstance(package_url, str) else None
    if (parsed_package_url is None or parsed_package_url.scheme.lower() != "https"
            or not parsed_package_url.hostname or parsed_package_url.username
            or parsed_package_url.password):
        raise UpdateError("package URL must be an HTTPS URL without embedded credentials")
    if not isinstance(package.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", package["sha256"]):
        raise UpdateError("invalid package SHA256")
    if type(package.get("size")) is not int or package["size"] < 1 or package["size"] > MAX_ARCHIVE_BYTES:
        raise UpdateError("invalid package size")
    key_id = manifest["key_id"]
    if not isinstance(key_id, str) or not key_id:
        raise UpdateError("invalid publisher key id")
    keys = _trusted_keys() if trusted_keys is None else trusted_keys
    public_pem = keys.get(key_id) if isinstance(keys, dict) else None
    if not public_pem:
        raise UpdateError("untrusted data publisher")
    signature = manifest["signature"]
    try:
        signature_bytes = base64.b64decode(signature, validate=True)
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        public_key = serialization.load_pem_public_key(public_pem.encode("utf-8"))
        if not isinstance(public_key, Ed25519PublicKey):
            raise UpdateError("trusted publisher key must be Ed25519")
        unsigned = dict(manifest)
        unsigned.pop("signature", None)
        public_key.verify(signature_bytes, _canonical(unsigned))
    except ImportError as exc:
        raise UpdateError("cryptography is not installed; data updates are disabled") from exc
    except Exception as exc:
        raise UpdateError("manifest signature verification failed") from exc
    return version


def _is_allowed_package_path(name):
    if not isinstance(name, str) or not name.endswith(".json"):
        return False
    if name in ALLOWED_FIXED_FILES:
        return True
    if name.count("/") != 1:
        return False
    parts = PurePosixPath(name).parts
    if len(parts) != 2 or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}\.json", parts[1]):
        return False
    if any(token in parts[1].lower() for token in (
            "private", "measurement", "benchmark", "raw-result", "internal", "secret")):
        return False
    return parts[0] in {"workflows", "recipes", "leaderboard"}


def _validate_package_path(name):
    if not isinstance(name, str) or "\\" in name:
        raise UpdateError("invalid package path")
    path = PurePosixPath(name)
    if path.is_absolute() or any(part in ("", ".", "..") for part in path.parts):
        raise UpdateError("unsafe package path")
    if not _is_allowed_package_path(name):
        raise UpdateError("package contains a disallowed data file: %s" % name)


def _reject_private_prompt_values(value):
    """Public defaults may expose variable slots, never authored private prompt text."""
    if isinstance(value, dict):
        for key, child in value.items():
            normalized = str(key).lower()
            if normalized in {"text", "prompt", "prompt_text", "negative_prompt", "positive_prompt"}:
                if isinstance(child, str) and child.strip():
                    token = child.strip()
                    if not (token.startswith("__") and token.endswith("__")):
                        raise UpdateError("public workflow or recipe contains authored prompt text")
            if any(part in normalized for part in ("cookie", "credential", "api_key", "secret", "private_data")):
                raise UpdateError("public workflow or recipe contains private material")
            _reject_private_prompt_values(child)
    elif isinstance(value, list):
        for child in value:
            _reject_private_prompt_values(child)

_PRIVATE_MATRIX_KEY_FRAGMENTS = (
    "benchmark", "measurement", "measured", "throughput", "latency",
    "cost", "price", "vram", "fps", "rank", "raw_result",
    "measured_at", "hot_s", "cold_s", "steady_s",
)


def _reject_private_matrix_fields(value):
    if isinstance(value, dict):
        for key, child in value.items():
            normalized = str(key).lower()
            if any(fragment in normalized for fragment in _PRIVATE_MATRIX_KEY_FRAGMENTS):
                raise UpdateError("public matrix contains a private measurement field")
            _reject_private_matrix_fields(child)
    elif isinstance(value, list):
        for child in value:
            _reject_private_matrix_fields(child)


def _validate_data_file(name, payload):
    try:
        value = json.loads(payload.decode("utf-8"))
    except Exception as exc:
        raise UpdateError("invalid JSON data file: %s" % name) from exc
    if name.startswith("workflows/"):
        _reject_private_prompt_values(value)
        if not isinstance(value, dict) or not value:
            raise UpdateError("workflow template must be a non-empty object")
        for node_id, node in value.items():
            if node_id == "_meta":
                continue
            if not isinstance(node, dict) or not isinstance(node.get("class_type"), str) or not isinstance(node.get("inputs"), dict):
                raise UpdateError("workflow node schema is invalid")
    elif name == "matrix/catalog.json":
        if not isinstance(value, dict) or value.get("schema_version") != "1.0" or not isinstance(value.get("entries"), list):
            raise UpdateError("matrix catalog schema is invalid")
        allowed_row = {"gpu_id", "precision_tier", "verified", "template_hash", "template",
                       "display_name", "quality_tier", "evidence_grade", "task_types"}
        allowed_template = {"verified", "model", "lora", "steps", "cfg", "sampler",
                            "scheduler", "size", "perf", "gpu_requirement", "chains",
                            "required_chains", "symlink_map", "overlay_rule", "runtime"}
        required_template = {"verified", "model", "lora", "steps", "cfg", "sampler",
                             "scheduler", "size", "perf", "gpu_requirement",
                             "chains", "required_chains", "symlink_map", "overlay_rule", "runtime"}
        for entry in value["entries"]:
            if (not isinstance(entry, dict) or entry.get("verified") is not True
                    or set(entry) - allowed_row):
                raise UpdateError("matrix entries must be verified and contain public fields only")
            if entry.get("evidence_grade", "PUBLIC_RECOMMENDATION") not in (
                    "PUBLIC_RECOMMENDATION", "PUBLIC_SPECIFICATION"):
                raise UpdateError("public matrix evidence grade is not publishable")
            template = entry.get("template")
            if (not isinstance(template, dict) or set(template) != required_template
                    or template.get("verified") is not True):
                raise UpdateError("matrix template has missing or non-public fields")
            _reject_private_matrix_fields(template)
            if (not isinstance(template.get("perf"), str)
                    or not isinstance(template.get("gpu_requirement"), str)
                    or not isinstance(template.get("chains"), dict)
                    or not isinstance(template.get("required_chains"), list)
                    or not isinstance(template.get("symlink_map"), dict)
                    or not isinstance(template.get("runtime"), dict)
                    or not isinstance(template.get("overlay_rule"), dict)):
                raise UpdateError("public matrix must not contain raw benchmark measurements")
            digest = hashlib.sha256(_canonical(template)).hexdigest()
            if entry.get("template_hash") != digest:
                raise UpdateError("matrix template hash mismatch")
            if not isinstance(entry.get("gpu_id"), str) or not isinstance(entry.get("precision_tier"), str):
                raise UpdateError("matrix entry key is invalid")
    elif name.startswith("recipes/"):
        if not isinstance(value, dict) or value.get("schema_version") != "1.0":
            raise UpdateError("public recipe schema version is invalid")
        _reject_private_prompt_values(value)
        recipes = value.get("recipes")
        if not isinstance(recipes, list) or not recipes:
            raise UpdateError("public recipe file must contain a non-empty recipes array")
        for recipe in recipes:
            if (not isinstance(recipe, dict) or not isinstance(recipe.get("id"), str)
                    or not isinstance(recipe.get("title"), str)
                    or not isinstance(recipe.get("workflow"), str)
                    or not recipe["workflow"].startswith("workflows/")):
                raise UpdateError("public recipe entry schema is invalid")
            _validate_package_path(recipe["workflow"])
            _reject_private_matrix_fields(recipe)
    elif name.startswith("leaderboard/"):
        if not isinstance(value, dict) or value.get("schema_version") != "1.0":
            raise UpdateError("public leaderboard schema version is invalid")
        entries = value.get("entries", [])
        if not isinstance(entries, list):
            raise UpdateError("public leaderboard entries must be an array")
        forbidden = ("raw_result", "measurement_trace", "benchmark_seconds", "latency_trace",
                     "internal_notes", "account_id", "email", "cookie", "token",
                     "private_prompt", "private_data", "measured_at")
        def inspect_public_entry(item):
            if isinstance(item, dict):
                for key, child in item.items():
                    normalized = str(key).lower()
                    if any(fragment in normalized for fragment in forbidden):
                        raise UpdateError("public leaderboard contains private or raw measurement data")
                    inspect_public_entry(child)
            elif isinstance(item, list):
                for child in item:
                    inspect_public_entry(child)
        inspect_public_entry(value)
    return value


def _download(url, destination, limit):
    parsed_url = urlsplit(url) if isinstance(url, str) else None
    if (parsed_url is None or parsed_url.scheme.lower() != "https"
            or not parsed_url.hostname or parsed_url.username or parsed_url.password):
        raise UpdateError("download URL must be HTTPS without embedded credentials")
    request = urllib.request.Request(url, headers={"User-Agent": "CloudGPUWorkbench-DataUpdater/1"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            final_url = response.geturl()
            final = urlsplit(final_url)
            if final.scheme.lower() != "https" or not final.hostname:
                raise UpdateError("download redirected away from HTTPS")
            length = response.headers.get("Content-Length")
            if length and int(length) > limit:
                raise UpdateError("download exceeds size limit")
            total = 0
            with open(destination, "wb") as handle:
                while True:
                    block = response.read(64 * 1024)
                    if not block:
                        break
                    total += len(block)
                    if total > limit:
                        raise UpdateError("download exceeds size limit")
                    handle.write(block)
                handle.flush()
                os.fsync(handle.fileno())
            if total == 0:
                raise UpdateError("empty download")
            return total
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise UpdateError("download failed (%s)" % type(exc).__name__) from exc


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def current_version():
    pointer = _read_json(_root() / "current.json", {})
    version = pointer.get("version") if isinstance(pointer, dict) else None
    return version if isinstance(version, str) and _VERSION_RE.fullmatch(version) else "builtin"


def _verify_installed_version(version):
    if not _VERSION_RE.fullmatch(str(version)) or not _crypto_available():
        return False
    version_dir = _root() / "versions" / version
    manifest_path = version_dir / "manifest.json"
    try:
        if version_dir.is_symlink() or manifest_path.is_symlink() or not manifest_path.is_file():
            return False
        with open(manifest_path, "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        _verify_manifest(manifest)
        if manifest.get("version") != version:
            return False
        base = version_dir.resolve()
        for name, digest in manifest["files"].items():
            candidate = version_dir / Path(*PurePosixPath(name).parts)
            if candidate.is_symlink() or not candidate.is_file():
                return False
            resolved = candidate.resolve()
            try:
                resolved.relative_to(base)
            except ValueError:
                return False
            if _sha256(resolved) != digest:
                return False
            _validate_data_file(name, resolved.read_bytes())
        return True
    except Exception:
        return False


def _active_dir():
    version = current_version()
    if version == "builtin":
        return None
    path = _root() / "versions" / version
    return path if path.is_dir() and _verify_installed_version(version) else None


def resolve_data_file(relative_path, bundled_path=None):
    """Resolve an immutable active-version file; the returned path pins this task to one version."""
    _validate_package_path(relative_path)
    active = _active_dir()
    if active is not None:
        candidate = active / Path(*PurePosixPath(relative_path).parts)
        if candidate.is_file():
            return str(candidate)
    if bundled_path is not None:
        return str(bundled_path)
    return None


def active_data_version():
    version = current_version()
    return version if version != "builtin" and _active_dir() is not None else "builtin"


def status():
    settings = get_settings()
    current = current_version()
    versions_dir = _root() / "versions"
    installed = sorted(
        [p.name for p in versions_dir.iterdir()
         if p.is_dir() and not p.is_symlink() and _VERSION_RE.fullmatch(p.name)
         and _verify_installed_version(p.name)],
        key=_semver,
    )
    return {
        "client_version": CLIENT_VERSION,
        "data_version": active_data_version(),
        "auto_update": settings["auto_update"],
        "sources_configured": len(settings["sources"]),
        "sources": list(settings["sources"]),
        "rollback_available": bool(current != "builtin"),
        "installed_versions": installed,
        "notice_required": not settings["notice_dismissed"],
        "cryptography_available": _crypto_available(),
    }


def _crypto_available():
    try:
        import cryptography  # noqa: F401
        return True
    except ImportError:
        return False


def check_for_updates():
    """Try primary then backup source. Any failed step leaves current pointer untouched."""
    settings = get_settings()
    if not _crypto_available():
        return {"ok": False, "status": "DISABLED", "error": "cryptography unavailable; using built-in data"}
    if not settings["sources"]:
        return {"ok": False, "status": "NOT_CONFIGURED", "error": "no update sources configured"}
    current = current_version()
    failures = []
    for source in settings["sources"]:
        with tempfile.TemporaryDirectory(prefix="cgw-update-") as tmp:
            manifest_path = os.path.join(tmp, "manifest.json")
            archive_path = os.path.join(tmp, "data.zip")
            try:
                _download(source, manifest_path, MAX_MANIFEST_BYTES)
                with open(manifest_path, "r", encoding="utf-8") as handle:
                    manifest = json.load(handle)
                version_tuple = _verify_manifest(manifest)
                if current != "builtin" and version_tuple < _semver(current):
                    raise UpdateError("remote data version downgrade rejected")
                hold = _read_json(_root() / "rollback-hold.json", {})
                held_version = hold.get("version") if isinstance(hold, dict) else None
                if held_version == manifest["version"]:
                    return {"ok": True, "status": "ROLLBACK_HOLD", "version": current}
                if current != "builtin" and version_tuple == _semver(current):
                    return {"ok": True, "status": "UP_TO_DATE", "version": current}
                package = manifest["package"]
                actual_size = _download(package["url"], archive_path, MAX_ARCHIVE_BYTES)
                if actual_size != package["size"] or _sha256(archive_path) != package["sha256"]:
                    raise UpdateError("package size or SHA256 mismatch")
                _install_archive(manifest, archive_path)
                return {"ok": True, "status": "UPDATED", "version": manifest["version"]}
            except Exception as exc:
                failures.append("%s: %s" % (source, str(exc)))
    return {"ok": False, "status": "FAILED", "error": " | ".join(failures) or "update failed"}


def _install_archive(manifest, archive_path):
    version = manifest["version"]
    root = _root()
    versions_dir = root / "versions"
    final_dir = versions_dir / version
    with _LOCK:
        if final_dir.exists():
            # Never overwrite an immutable, verified version directory.
            if not _verify_installed_version(version):
                raise UpdateError("installed version directory is present but no longer verifies")
            for name, digest in manifest["files"].items():
                candidate = final_dir / Path(*PurePosixPath(name).parts)
                if not candidate.is_file() or _sha256(candidate) != digest:
                    raise UpdateError("installed version directory conflicts with signed manifest")
        else:
            staging = Path(tempfile.mkdtemp(prefix=".staging-", dir=str(versions_dir)))
            try:
                seen = set()
                total_uncompressed = 0
                with zipfile.ZipFile(archive_path, "r") as archive:
                    infos = archive.infolist()
                    if len(infos) != len(manifest["files"]) or len(infos) > MAX_FILES:
                        raise UpdateError("archive file count does not match manifest")
                    for info in infos:
                        name = info.filename
                        _validate_package_path(name)
                        mode = (info.external_attr >> 16) & 0o170000
                        total_uncompressed += info.file_size
                        if (name in seen or info.is_dir() or mode == 0o120000
                                or info.file_size > MAX_FILE_BYTES or total_uncompressed > MAX_ARCHIVE_BYTES):
                            raise UpdateError("duplicate, directory, symlink or oversized archive entry")
                        seen.add(name)
                        payload = archive.read(info)
                        if hashlib.sha256(payload).hexdigest() != manifest["files"].get(name):
                            raise UpdateError("file SHA256 mismatch: %s" % name)
                        _validate_data_file(name, payload)
                        target = staging / Path(*PurePosixPath(name).parts)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with open(target, "wb") as handle:
                            handle.write(payload)
                    if seen != set(manifest["files"]):
                        raise UpdateError("archive contents do not match manifest")
                _atomic_json(staging / "manifest.json", manifest)
                os.replace(str(staging), str(final_dir))
            except BaseException:
                shutil.rmtree(staging, ignore_errors=True)
                raise
        # Recheck under the install lock: two concurrent sources/checks must not
        # allow a slower, older package to replace a newer active version.
        old = current_version()
        if old != "builtin" and _semver(version) < _semver(old):
            raise UpdateError("data version changed during download; downgrade rejected")
        hold = _read_json(root / "rollback-hold.json", {})
        held_version = hold.get("version") if isinstance(hold, dict) else None
        if held_version == version:
            raise UpdateError("manual rollback hold prevents reactivating this version")
        if old != "builtin" and old != version:
            _atomic_json(root / "previous.json", {"version": old})
        if held_version and _semver(version) > _semver(held_version):
            try:
                (root / "rollback-hold.json").unlink()
            except FileNotFoundError:
                pass
        _atomic_json(root / "current.json", {"version": version, "format_version": FORMAT_VERSION})


def rollback():
    """Manual-only rollback to the last installed previous version; no remote downgrade."""
    root = _root()
    with _LOCK:
        current = current_version()
        versions = [p.name for p in (root / "versions").iterdir()
                    if p.is_dir() and not p.is_symlink() and _VERSION_RE.fullmatch(p.name)
                    and p.name != current and _verify_installed_version(p.name)]
        older = [version for version in versions
                 if current != "builtin" and _semver(version) < _semver(current)]
        older.sort(key=_semver)
        # The first installed update can always be rolled back to the bundled baseline.
        target = older[-1] if older else "builtin"
        if current == "builtin":
            return {"ok": False, "status": "NO_ROLLBACK", "error": "already using built-in data"}
        _atomic_json(root / "previous.json", {"version": current})
        _atomic_json(root / "rollback-hold.json", {"version": current, "target": target})
        _atomic_json(root / "current.json", {"version": target, "format_version": FORMAT_VERSION})
        return {"ok": True, "status": "ROLLED_BACK", "version": target}


def start_background_checker(interval_seconds=CHECK_INTERVAL_SECONDS):
    """Start one daemon checker. The initial fetch and all periodic fetches run off-thread."""
    global _CHECKER_THREAD
    with _LOCK:
        if _CHECKER_THREAD and _CHECKER_THREAD.is_alive():
            return False
        _STOP.clear()

        def run():
            while not _STOP.is_set():
                try:
                    if get_settings()["auto_update"]:
                        check_for_updates()
                except Exception:
                    pass
                _STOP.wait(max(60, int(interval_seconds)))

        _CHECKER_THREAD = threading.Thread(target=run, name="data-update-checker", daemon=True)
        _CHECKER_THREAD.start()
        return True


def stop_background_checker():
    _STOP.set()
