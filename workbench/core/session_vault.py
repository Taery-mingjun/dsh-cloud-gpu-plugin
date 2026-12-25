# -*- coding: utf-8 -*-
"""加密保存 ModelScope OpenAPI Token；不处理浏览器 Cookie 或登录会话。"""
import base64
import os
import tempfile
from pathlib import Path


class SessionVaultError(RuntimeError):
    pass


def _crypto():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        return AESGCM
    except ImportError as exc:
        raise SessionVaultError("缺少可选依赖 cryptography") from exc


def _key():
    raw = os.environ.get("WORKBENCH_SESSION_KEY", "")
    if not raw:
        raise SessionVaultError("未配置 WORKBENCH_SESSION_KEY")
    try:
        key = base64.urlsafe_b64decode(raw.encode("ascii"))
    except Exception as exc:
        raise SessionVaultError("WORKBENCH_SESSION_KEY 格式错误") from exc
    if len(key) != 32:
        raise SessionVaultError("WORKBENCH_SESSION_KEY 必须解码为 32 字节")
    return key


def _atomic_private_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    fd, tmp = tempfile.mkstemp(prefix=".credential-", dir=str(path.parent))
    try:
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, str(path))
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class EncryptedSessionVault:
    """兼容旧类名；当前只管理 ModelScope OpenAPI Token，不管理网页会话。"""

    MAGIC = b"WBSESSION1"

    def __init__(self, data_dir=None):
        self.data_dir = Path(data_dir) if data_dir else Path(__file__).resolve().parent.parent / "data"

    def validate_configuration(self):
        _crypto()
        _key()
        return True

    def _api_token_path(self):
        return str(self.data_dir / "sessions" / "modelscope.api-token")

    def save_api_token(self, token):
        if not isinstance(token, str) or not token.strip() or len(token) > 8192:
            raise SessionVaultError("ModelScope API Token 为空或长度无效")
        AESGCM = _crypto()
        nonce = os.urandom(12)
        aad = b"cloud-gpu-workbench:modelscope-api-token"
        encrypted = AESGCM(_key()).encrypt(nonce, token.strip().encode("utf-8"), aad)
        _atomic_private_write(self._api_token_path(), self.MAGIC + nonce + encrypted)
        return {"platform": "modelscope", "saved": True}

    def load_api_token(self):
        AESGCM = _crypto()
        try:
            blob = Path(self._api_token_path()).read_bytes()
        except OSError as exc:
            raise SessionVaultError("ModelScope API Token 未配置") from exc
        if not blob.startswith(self.MAGIC) or len(blob) < len(self.MAGIC) + 12 + 16:
            raise SessionVaultError("ModelScope API Token 文件格式无效")
        start = len(self.MAGIC)
        nonce, ciphertext = blob[start:start + 12], blob[start + 12:]
        try:
            raw = AESGCM(_key()).decrypt(
                nonce, ciphertext, b"cloud-gpu-workbench:modelscope-api-token")
            token = raw.decode("utf-8")
        except Exception as exc:
            raise SessionVaultError("ModelScope API Token 解密或完整性校验失败") from exc
        if not token or len(token) > 8192:
            raise SessionVaultError("ModelScope API Token 内容无效")
        return token

    def delete_api_token(self):
        try:
            os.remove(self._api_token_path())
            return True
        except FileNotFoundError:
            return False
