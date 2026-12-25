# -*- coding: utf-8 -*-
"""OS-native credential storage. No plaintext fallback and no secret read API."""
import re

_SERVICE = "CloudGPUWorkbench"
_PART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_ALLOWED_BACKENDS = (
    "keyring.backends.Windows",
    "keyring.backends.macOS",
    "keyring.backends.SecretService",
)

class VaultUnavailable(RuntimeError):
    pass

def _keyring():
    try:
        import keyring
        backend = keyring.get_keyring()
    except Exception as exc:
        raise VaultUnavailable("OS credential vault is unavailable") from exc
    module = type(backend).__module__
    if not any(module.startswith(prefix) for prefix in _ALLOWED_BACKENDS):
        raise VaultUnavailable("No supported OS-native secure credential backend is active")
    return keyring, module

def _account(account_id, project_id, target_id):
    parts = (account_id, project_id, target_id)
    if any(not isinstance(part, str) or not _PART.fullmatch(part) for part in parts):
        raise ValueError("account_id, project_id and target_id must be valid non-empty identifiers")
    return "/".join(parts)

def status():
    try:
        _keyring_obj, module = _keyring()
        return {"available": True, "backend": module.rsplit(".", 1)[-1],
                "plaintext_fallback": False}
    except VaultUnavailable:
        return {"available": False, "backend": None, "plaintext_fallback": False}

def store(account_id, project_id, target_id, secret, *, human_confirmed=False):
    if human_confirmed is not True:
        raise PermissionError("Credential storage requires explicit human confirmation")
    if not isinstance(secret, str) or not secret or len(secret) > 16384 or "\x00" in secret:
        raise ValueError("secret must be a non-empty string up to 16 KiB")
    keyring, _module = _keyring()
    username = _account(account_id, project_id, target_id)
    try:
        keyring.set_password(_SERVICE, username, secret)
    except Exception as exc:
        raise VaultUnavailable("OS credential vault rejected the credential") from exc
    return {"stored": True, "account_id": account_id, "project_id": project_id,
            "target_id": target_id, "secret_returned": False}

def delete(account_id, project_id, target_id, *, human_confirmed=False):
    if human_confirmed is not True:
        raise PermissionError("Credential deletion requires explicit human confirmation")
    keyring, _module = _keyring()
    username = _account(account_id, project_id, target_id)
    try:
        keyring.delete_password(_SERVICE, username)
    except Exception as exc:
        # Missing credentials are reported without exposing backend internals.
        if type(exc).__name__ not in ("PasswordDeleteError", "PasswordNotFoundException"):
            raise VaultUnavailable("OS credential vault could not delete the credential") from exc
        return {"deleted": False, "account_id": account_id,
                "project_id": project_id, "target_id": target_id}
    return {"deleted": True, "account_id": account_id,
            "project_id": project_id, "target_id": target_id}
