# -*- coding: utf-8 -*-
"""统一原子写（线程与进程并发安全，零第三方依赖）。

读-改-写事务同时使用进程内 RLock 与跨进程锁文件，避免多个工作台进程
同时修改同一份 JSON 时互相覆盖。锁文件保留在目标文件旁，不随事务删除，
避免删除/重建锁文件造成两个进程锁住不同 inode。
"""
import json
import os
import tempfile
import threading
import time

_LOCK = threading.RLock()
_PROCESS_LOCK_TIMEOUT = 30.0


def _process_lock(path):
    """跨平台独占锁；Windows 使用 msvcrt，POSIX 使用 flock。"""
    import contextlib

    @contextlib.contextmanager
    def acquire():
        lock_path = os.path.abspath(path) + ".lock"
        directory = os.path.dirname(lock_path) or "."
        os.makedirs(directory, exist_ok=True)
        with open(lock_path, "a+b") as handle:
            if os.name == "nt":
                import msvcrt
                handle.seek(0, os.SEEK_END)
                if handle.tell() == 0:
                    handle.write(b"\0")
                    handle.flush()
                deadline = time.monotonic() + _PROCESS_LOCK_TIMEOUT
                while True:
                    handle.seek(0)
                    try:
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise TimeoutError("timed out acquiring state file lock")
                        time.sleep(0.05)
                try:
                    yield
                finally:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                deadline = time.monotonic() + _PROCESS_LOCK_TIMEOUT
                while True:
                    try:
                        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            raise TimeoutError("timed out acquiring state file lock")
                        time.sleep(0.05)
                try:
                    yield
                finally:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    return acquire()


def atomic_write_text(path, text, encoding="utf-8"):
    """把文本原子写到 path：唯一临时名 + fsync + os.replace。返回 path。"""
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp_atomic_", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding=encoding) as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path



def append_text_locked(path, text, encoding="utf-8"):
    """跨线程/进程串行追加文本，适用于不可覆盖的 JSONL 审计账本。"""
    payload = text.encode(encoding)
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    with _LOCK:
        with _process_lock(path):
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                offset = 0
                while offset < len(payload):
                    offset += os.write(fd, payload[offset:])
                os.fsync(fd)
            finally:
                os.close(fd)
    return path


def atomic_write_json(path, value, indent=2):
    """把 JSON 值原子写到 path；不提供跨进程读-改-写语义。"""
    with _LOCK:
        text = json.dumps(value, ensure_ascii=False, indent=indent) + "\n"
        return atomic_write_text(path, text)


def atomic_write_json_locked(path, loader, mutator, default=None, indent=2):
    """跨线程/进程整体原子的「读-改-写」事务。"""
    with _LOCK:
        with _process_lock(path):
            value = loader()
            mutator(value)
            atomic_write_text(
                path, json.dumps(value, ensure_ascii=False, indent=indent) + "\n"
            )
            return value
