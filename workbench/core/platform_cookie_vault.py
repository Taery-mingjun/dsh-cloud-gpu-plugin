# -*- coding: utf-8 -*-
"""Device-local encrypted platform-cookie vault.

The vault accepts only a trusted cloud-account principal supplied by the
account-authentication layer. It never accepts an owner ID from request data.
On Windows the AES key is protected by user-scoped DPAPI; unsupported platforms
fail closed unless a test/integration protector is explicitly injected.
"""
import json
import os
import re
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path


class PlatformCookieVaultError(RuntimeError):
    pass


class DPAPIProtector:
    """Windows CurrentUser DPAPI wrapper. The protected key is not portable."""

    def __init__(self):
        if os.name != "nt":
            raise PlatformCookieVaultError("Windows DPAPI is unavailable on this platform")

    def protect(self, data):
        import ctypes
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD),
                        ("pbData", ctypes.POINTER(ctypes.c_byte))]

        crypt = ctypes.windll.crypt32
        kernel = ctypes.windll.kernel32
        source_buf = ctypes.create_string_buffer(data)
        source = DATA_BLOB(len(data), ctypes.cast(source_buf, ctypes.POINTER(ctypes.c_byte)))
        output = DATA_BLOB()
        if not crypt.CryptProtectData(ctypes.byref(source), "CloudGPUWorkbench platform cookie key",
                                      None, None, None, 0, ctypes.byref(output)):
            raise PlatformCookieVaultError("DPAPI key protection failed")
        try:
            return ctypes.string_at(output.pbData, output.cbData)
        finally:
            kernel.LocalFree(output.pbData)

    def unprotect(self, data):
        import ctypes
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD),
                        ("pbData", ctypes.POINTER(ctypes.c_byte))]

        crypt = ctypes.windll.crypt32
        kernel = ctypes.windll.kernel32
        source_buf = ctypes.create_string_buffer(data)
        source = DATA_BLOB(len(data), ctypes.cast(source_buf, ctypes.POINTER(ctypes.c_byte)))
        output = DATA_BLOB()
        if not crypt.CryptUnprotectData(ctypes.byref(source), None, None, None, None, 0,
                                        ctypes.byref(output)):
            raise PlatformCookieVaultError("DPAPI key unprotection failed")
        try:
            return ctypes.string_at(output.pbData, output.cbData)
        finally:
            kernel.LocalFree(output.pbData)


def _principal_id(principal):
    if not isinstance(principal, dict) or principal.get("authenticated") is not True:
        raise PermissionError("verified cloud account required")
    value = principal.get("user_id")
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", value):
        raise PermissionError("trusted cloud account identity missing")
    return value


def _validate_cookies(cookies):
    if not isinstance(cookies, list) or not 1 <= len(cookies) <= 300:
        raise ValueError("cookies must be a non-empty list with at most 300 entries")
    allowed = {"name", "value", "domain", "path", "expires", "secure", "httpOnly", "sameSite"}
    required = {"name", "value", "domain"}
    normalized = []
    for item in cookies:
        if not isinstance(item, dict) or not required.issubset(item) or not set(item).issubset(allowed):
            raise ValueError("cookie contains missing or non-allowlisted fields")
        for key in ("name", "value", "domain"):
            if not isinstance(item[key], str) or not item[key] or len(item[key]) > 8192:
                raise ValueError("cookie text field invalid")
        row = dict(item)
        if "path" in row and not isinstance(row["path"], str):
            raise ValueError("cookie path invalid")
        if "expires" in row and (not isinstance(row["expires"], (int, float))
                                  or isinstance(row["expires"], bool)):
            raise ValueError("cookie expiry invalid")
        for key in ("secure", "httpOnly"):
            if key in row and type(row[key]) is not bool:
                raise ValueError("cookie flag invalid")
        if "sameSite" in row and row["sameSite"] not in ("Strict", "Lax", "None", "no_restriction", "unspecified"):
            raise ValueError("cookie SameSite invalid")
        normalized.append(row)
    return normalized


def _atomic_private_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    fd, temporary = tempfile.mkstemp(prefix=".platform-cookie-", dir=str(path.parent))
    try:
        try:
            os.chmod(temporary, 0o600)
        except OSError:
            pass
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, str(path))
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


class PlatformCookieVault:
    """Encrypted, per-cloud-user / platform / platform-account cookie storage."""

    MAGIC = b"WBPCOOKIE1"

    def __init__(self, data_dir=None, protector=None):
        if data_dir is None:
            from core import store
            data_dir = store.DATA_DIR
        self.data_dir = Path(data_dir)
        self.protector = protector if protector is not None else DPAPIProtector()
        self._key_lock = threading.RLock()

    def _key_path(self):
        return self.data_dir / "sessions" / "platform-cookies" / "device-key.dpapi"

    def _master_key(self):
        path = self._key_path()
        with self._key_lock:
            try:
                protected = path.read_bytes()
            except FileNotFoundError:
                key = os.urandom(32)
                protected_candidate = self.protector.protect(key)
                path.parent.mkdir(parents=True, exist_ok=True)
                try:
                    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                except FileExistsError:
                    protected = path.read_bytes()
                else:
                    try:
                        with os.fdopen(fd, "wb") as handle:
                            handle.write(protected_candidate)
                            handle.flush()
                            os.fsync(handle.fileno())
                        protected = protected_candidate
                    except Exception:
                        try:
                            path.unlink()
                        except OSError:
                            pass
                        raise
            try:
                key = self.protector.unprotect(protected)
            except Exception as exc:
                raise PlatformCookieVaultError("device key cannot be opened") from exc
            if not isinstance(key, bytes) or len(key) != 32:
                raise PlatformCookieVaultError("device key has invalid length")
            return key

    def _platform(self, platform):
        from core import platform_sessions
        if platform_sessions.get_platform(platform) is None:
            raise ValueError("platform is not registered")
        if not isinstance(platform, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{1,31}", platform):
            raise ValueError("platform id invalid")
        return platform

    def _path(self, owner, platform, account_id):
        return (self.data_dir / "sessions" / "platform-cookies" / owner /
                platform / (account_id + ".enc"))

    @staticmethod
    def _aad(owner, platform, account_id):
        return ("cloud-gpu-workbench:platform-cookie:v1:%s:%s:%s" %
                (owner, platform, account_id)).encode("utf-8")

    def save(self, principal, platform, account_id, cookies):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        owner = _principal_id(principal)
        platform = self._platform(platform)
        if not isinstance(account_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", account_id):
            raise ValueError("platform account key invalid")
        rows = _validate_cookies(cookies)
        payload = json.dumps(rows, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8")
        nonce = os.urandom(12)
        encrypted = AESGCM(self._master_key()).encrypt(
            nonce, payload, self._aad(owner, platform, account_id))
        _atomic_private_write(self._path(owner, platform, account_id),
                              self.MAGIC + nonce + encrypted)
        return {"platform": platform, "account_id": account_id,
                "cookie_count": len(rows), "saved": True,
                "updated_at": datetime.now(timezone.utc).isoformat()}

    def load(self, principal, platform, account_id):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        owner = _principal_id(principal)
        platform = self._platform(platform)
        if not isinstance(account_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", account_id):
            raise ValueError("platform account key invalid")
        path = self._path(owner, platform, account_id)
        try:
            blob = path.read_bytes()
        except FileNotFoundError as exc:
            raise PlatformCookieVaultError("platform login is not saved on this device") from exc
        if not blob.startswith(self.MAGIC) or len(blob) < len(self.MAGIC) + 12 + 16:
            raise PlatformCookieVaultError("encrypted cookie file is invalid")
        start = len(self.MAGIC)
        try:
            raw = AESGCM(self._master_key()).decrypt(
                blob[start:start + 12], blob[start + 12:],
                self._aad(owner, platform, account_id))
            rows = _validate_cookies(json.loads(raw.decode("utf-8")))
        except Exception as exc:
            raise PlatformCookieVaultError("cookie decryption or integrity check failed") from exc
        return rows

    def status(self, principal, platform, account_id):
        owner = _principal_id(principal)
        platform = self._platform(platform)
        if not isinstance(account_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", account_id):
            raise ValueError("platform account key invalid")
        path = self._path(owner, platform, account_id)
        try:
            blob = path.read_bytes()
        except FileNotFoundError:
            return {"platform": platform, "account_id": account_id,
                    "saved": False, "status": "UNKNOWN", "cookie_count": 0}
        if not blob.startswith(self.MAGIC) or len(blob) < len(self.MAGIC) + 28:
            return {"platform": platform, "account_id": account_id,
                    "saved": False, "status": "UNKNOWN", "cookie_count": 0}
        return {"platform": platform, "account_id": account_id,
                "saved": True, "status": "UNVERIFIED", "encrypted": True}

    def delete(self, principal, platform, account_id):
        owner = _principal_id(principal)
        platform = self._platform(platform)
        if not isinstance(account_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", account_id):
            raise ValueError("platform account key invalid")
        try:
            self._path(owner, platform, account_id).unlink()
            return True
        except FileNotFoundError:
            return False
