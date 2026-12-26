# -*- coding: utf-8 -*-
"""Trusted import and local registry for public creative capability packages.

Public creative packages are signed, not device-encrypted. GPU measurement
packages keep using core.capability_packages and its device-bound encryption.
"""
import base64
import hashlib
import json
import os
import re
import tempfile

_PACKAGE_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{2,127}$")
_VERSION = re.compile(r"^[0-9]+[.][0-9]+[.][0-9]+(?:[-+][0-9A-Za-z.-]+)?$")
_ALLOWED_TYPES = {"creative_workflow"}
_REQUIRED_PRIVACY = {
    "contains_private_prompts": False,
    "contains_user_workflow_bodies": False,
    "contains_credentials": False,
    "contains_gpu_measurements": False,
    "external_platform_operations": False,
}


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def content_digest(payload):
    return hashlib.sha256(canonical_json(payload)).hexdigest()


def validate_payload(payload):
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise ValueError("unsupported capability schema")
    if not isinstance(payload.get("workflow"), list) or not payload["workflow"]:
        raise ValueError("workflow must be a non-empty list")
    ids = set()
    for stage in payload["workflow"]:
        if not isinstance(stage, dict):
            raise ValueError("workflow stage must be an object")
        stage_id = stage.get("id")
        if not isinstance(stage_id, str) or not stage_id or stage_id in ids:
            raise ValueError("workflow stage id missing or duplicated")
        ids.add(stage_id)
        for key in ("name", "purpose", "inputs", "outputs", "gate"):
            if key not in stage:
                raise ValueError("workflow stage missing " + key)
        if not isinstance(stage["inputs"], list) or not isinstance(stage["outputs"], list) or not isinstance(stage["gate"], list):
            raise ValueError("workflow stage inputs/outputs/gate must be arrays")
    params = payload.get("parameter_template")
    if not isinstance(params, dict) or not params:
        raise ValueError("parameter_template must be an object")
    for group, fields in params.items():
        if not isinstance(group, str) or not isinstance(fields, dict):
            raise ValueError("parameter groups must be objects")
        for name, spec in fields.items():
            if not isinstance(spec, dict) or "type" not in spec or "required" not in spec or "default" not in spec:
                raise ValueError("invalid parameter definition: " + str(name))
    checks = payload.get("quality_acceptance")
    if not isinstance(checks, list) or not checks:
        raise ValueError("quality_acceptance must be a non-empty list")
    check_ids = set()
    for check in checks:
        if not isinstance(check, dict) or not isinstance(check.get("id"), str):
            raise ValueError("invalid quality check")
        if check["id"] in check_ids:
            raise ValueError("duplicate quality check id")
        check_ids.add(check["id"])
        if not isinstance(check.get("required"), bool) or not isinstance(check.get("check"), str):
            raise ValueError("quality check missing required fields")
    privacy = payload.get("privacy")
    if not isinstance(privacy, dict):
        raise ValueError("privacy declaration required")
    for key, expected in _REQUIRED_PRIVACY.items():
        if privacy.get(key) is not expected:
            raise ValueError("privacy declaration must explicitly set " + key + "=false")
    return True


def _unsigned_manifest(manifest):
    return {key: value for key, value in manifest.items() if key != "signature"}


def verify_package(package, trusted_public_keys, allow_unsigned=False):
    if not isinstance(package, dict):
        raise ValueError("package must be an object")
    manifest = package.get("manifest")
    payload = package.get("capability")
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be an object")
    if not isinstance(payload, dict):
        raise ValueError("capability must be an object")
    package_id = manifest.get("package_id")
    version = manifest.get("package_version")
    if not isinstance(package_id, str) or not _PACKAGE_ID.fullmatch(package_id):
        raise ValueError("invalid package_id")
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        raise ValueError("invalid package_version")
    if manifest.get("package_type") not in _ALLOWED_TYPES:
        raise ValueError("unsupported package_type")
    if manifest.get("visibility") != "public":
        raise ValueError("only public creative packages are accepted by this importer")
    if manifest.get("license") in (None, "", "UNLICENSED_PENDING_OWNER_DECISION"):
        raise ValueError("package license must be confirmed before import")
    if manifest.get("content_sha256") != content_digest(payload):
        raise ValueError("capability content digest mismatch")
    validate_payload(payload)
    signature = manifest.get("signature")
    if signature is None:
        if not allow_unsigned:
            raise ValueError("publisher signature required")
    else:
        if not isinstance(signature, dict) or signature.get("algorithm") != "Ed25519":
            raise ValueError("unsupported publisher signature")
        key_id = signature.get("key_id")
        encoded_key = trusted_public_keys.get(key_id) if isinstance(trusted_public_keys, dict) else None
        if not isinstance(encoded_key, str) or not encoded_key:
            raise ValueError("publisher key is not trusted")
        try:
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
            public_key = serialization.load_pem_public_key(encoded_key.encode("utf-8"))
            if not isinstance(public_key, Ed25519PublicKey):
                raise ValueError("trusted publisher key must be Ed25519")
            public_key.verify(base64.b64decode(signature.get("value", ""), validate=True),
                              canonical_json(_unsigned_manifest(manifest)))
        except ImportError as exc:
            raise RuntimeError("install cloud-gpu-workbench[security] to verify signed packages") from exc
        except Exception as exc:
            raise ValueError("publisher signature verification failed") from exc
    return {"package_id": package_id, "package_version": version,
            "title": manifest.get("title", package_id),
            "publisher": manifest.get("publisher", ""),
            "license": manifest["license"], "content_sha256": manifest["content_sha256"],
            "signature_verified": signature is not None, "capability": payload}


def _registry_root(root=None):
    if root is not None:
        return os.path.abspath(root)
    from core import store
    return os.path.join(store.DATA_DIR, "capability_packages")


def import_package(package, trusted_public_keys, root=None):
    verified = verify_package(package, trusted_public_keys, allow_unsigned=False)
    package_id = verified["package_id"]
    version = verified["package_version"]
    target_root = _registry_root(root)
    target = os.path.join(target_root, package_id, version)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    if os.path.exists(target):
        raise FileExistsError("package version already imported")
    os.makedirs(target, exist_ok=False)
    try:
        for name, value in (("manifest.json", package["manifest"]),
                            ("capability.json", package["capability"])):
            fd, temp_path = tempfile.mkstemp(prefix=".import-", dir=target)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(value, handle, ensure_ascii=False, sort_keys=True, indent=2)
                    handle.write("\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temp_path, os.path.join(target, name))
            finally:
                if os.path.exists(temp_path):
                    os.unlink(temp_path)
    except Exception:
        import shutil
        shutil.rmtree(target, ignore_errors=True)
        raise
    return {key: value for key, value in verified.items() if key != "capability"}


def list_packages(root=None, trusted_public_keys=None):
    target_root = _registry_root(root)
    results = []
    rejected = []
    if not os.path.isdir(target_root):
        return {"ok": True, "status": "EMPTY", "count": 0, "items": [], "rejected": []}
    trusted = trusted_public_keys if trusted_public_keys is not None else _load_trusted_publishers()
    for package_id in sorted(os.listdir(target_root)):
        if not _PACKAGE_ID.fullmatch(package_id):
            continue
        package_dir = os.path.join(target_root, package_id)
        if not os.path.isdir(package_dir):
            continue
        for version in sorted(os.listdir(package_dir)):
            if not _VERSION.fullmatch(version):
                continue
            version_dir = os.path.join(package_dir, version)
            try:
                with open(os.path.join(version_dir, "manifest.json"), "r", encoding="utf-8") as handle:
                    manifest = json.load(handle)
                with open(os.path.join(version_dir, "capability.json"), "r", encoding="utf-8") as handle:
                    payload = json.load(handle)
                verified = verify_package({"manifest": manifest, "capability": payload}, trusted)
                results.append({key: value for key, value in verified.items() if key != "capability"})
            except (OSError, ValueError, UnicodeDecodeError, RuntimeError) as exc:
                rejected.append({"package_id": package_id, "package_version": version,
                                 "reason": str(exc)})
                continue
    return {"ok": True, "status": "READY" if results else ("REJECTED" if rejected else "EMPTY"),
            "count": len(results), "items": results, "rejected": rejected}


def get_package(package_id, version, root=None, trusted_public_keys=None):
    if not isinstance(package_id, str) or not _PACKAGE_ID.fullmatch(package_id):
        raise ValueError("invalid package_id")
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        raise ValueError("invalid package_version")
    package_dir = os.path.join(_registry_root(root), package_id, version)
    with open(os.path.join(package_dir, "manifest.json"), "r", encoding="utf-8") as handle:
        manifest = json.load(handle)
    with open(os.path.join(package_dir, "capability.json"), "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    trusted = trusted_public_keys if trusted_public_keys is not None else _load_trusted_publishers()
    verified = verify_package({"manifest": manifest, "capability": payload}, trusted)
    return {"ok": True, "status": "READY", "package_id": package_id,
            "package_version": version, "signature_verified": verified["signature_verified"],
            "capability": payload}


def _load_trusted_publishers():
    from core import paths, store
    trusted = {}
    builtin_path = os.path.join(paths.PRODUCT_ROOT, "data", "trusted_capability_publishers.json")
    user_path = os.path.join(store.DATA_DIR, "trusted_capability_publishers.json")
    for path, may_override in ((builtin_path, False), (user_path, True)):
        try:
            with open(path, "r", encoding="utf-8") as handle:
                trust_data = json.load(handle)
        except FileNotFoundError:
            continue
        if not isinstance(trust_data, list):
            raise ValueError("trusted publisher store must be a list")
        for entry in trust_data:
            if not isinstance(entry, dict):
                continue
            key_id, public_key = entry.get("key_id"), entry.get("public_key_pem")
            if not isinstance(key_id, str) or not key_id or not isinstance(public_key, str) or not public_key:
                continue
            if may_override:
                trusted.setdefault(key_id, public_key)
            else:
                trusted[key_id] = public_key
    return trusted


def import_trusted_package(package, root=None):
    """Import only against publisher keys provisioned by the application trust store."""
    trusted = _load_trusted_publishers()
    if not trusted:
        raise ValueError("no trusted creative capability publishers are configured")
    return import_package(package, trusted, root=root)
