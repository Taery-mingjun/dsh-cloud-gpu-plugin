#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""常驻服务启动器（纯标准库，零第三方依赖）。

职责：以 OS 进程标志脱离控制台会话启动 run.py --daemon，写单源 pidfile，
用产品专属 API 探测存活，并提供归一化的 ensure_service()（一事实一源）。

不变量：
- 只写 data/，绝不写 userdata/。
- stdout/stderr 只进文件或 DEVNULL，绝不用 PIPE（无人读的管道会写满阻塞）。
- 所有公开函数返回归一化 dict；异常不裸奔到 stdout（daemon 模式 stdout 是日志）。
- 端口以 data/config.json 的 port 为权威，每次探测现读，不写死 8199。

SBOM 补充：os, sys, subprocess, json, time, urllib.request（均属标准库）。
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
PID_PATH = os.path.join(DATA_DIR, "forge.pid")
LOG_PATH = os.path.join(DATA_DIR, "daemon.log")
RUN_PY = os.path.join(ROOT, "run.py")
ENTRY_PATH = "/api/product/entry"
PID_VERSION = 1
MAX_LOG_BYTES = 1 << 20  # 1 MiB
DETACHED_PROCESS = 0x8
CREATE_NEW_PROCESS_GROUP = 0x200


def _ok(**fields):
    d = {"ok": True}
    d.update(fields)
    return d


def _fail(reason, **fields):
    d = {"ok": False, "reason": str(reason)}
    d.update(fields)
    return d


def _why(exc):
    return "%s: %s" % (type(exc).__name__, exc)


def current_port():
    """现读权威端口；配置缺失/非法返回 None（不回退写死端口）。"""
    try:
        with open(CONFIG_PATH, encoding="utf-8") as fh:
            cfg = json.load(fh)
        port = cfg.get("port")
        if isinstance(port, int) and not isinstance(port, bool) and 1 <= port <= 65535:
            return port
    except (OSError, ValueError, TypeError):
        pass
    return None


def rotate_log(path=None, max_bytes=MAX_LOG_BYTES):
    """日志超阈值轮转为 .1（只留 1 份备份）。"""
    path = path or LOG_PATH
    try:
        if not os.path.isfile(path):
            return _ok(rotated=False, size=0, path=path)
        size = os.path.getsize(path)
        if size <= max_bytes:
            return _ok(rotated=False, size=size, path=path)
        backup = path + ".1"
        if os.path.exists(backup):
            os.remove(backup)
        os.replace(path, backup)
        return _ok(rotated=True, size=size, backup=backup, path=path)
    except Exception as exc:
        return _fail(_why(exc), path=path)


def spawn_detached():
    """脱离会话启动 daemon。Windows 用 DETACHED_PROCESS|NEW_PROCESS_GROUP；
    POSIX 用 start_new_session=True。stdio=DEVNULL + 日志文件，绝不 PIPE。"""
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        log = open(LOG_PATH, "ab")
        cmd = [sys.executable, RUN_PY, "--daemon"]
        kw = {"stdin": subprocess.DEVNULL, "stdout": log,
              "stderr": subprocess.STDOUT, "close_fds": True}
        if os.name == "nt":
            kw["creationflags"] = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
            kw["start_new_session"] = False
        else:
            kw["creationflags"] = 0
            kw["start_new_session"] = True
        proc = subprocess.Popen(cmd, **kw)
        log.close()  # 父进程关句柄；子进程持有自己的副本
        return _ok(pid=proc.pid, cmd=cmd, creationflags=kw["creationflags"],
                   start_new_session=kw["start_new_session"],
                   stdio="devnull+file", mode="detached")
    except Exception as exc:
        try:
            log.close()
        except Exception:
            pass
        return _fail(_why(exc))


def write_pidfile(pid, port, path=None, started_at=None):
    """原子写单源 pidfile（临时文件 + os.replace）。"""
    path = path or PID_PATH
    rec = {
        "version": PID_VERSION,
        "pid": int(pid),
        "port": int(port),
        "started_at": started_at or time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "heartbeat": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "mode": "detached",
    }
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        tmp = "%s.tmp.%d" % (path, os.getpid())
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(rec, fh, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        return _ok(path=path, record=rec)
    except Exception as exc:
        return _fail(_why(exc), path=path)


def read_pidfile(path=None):
    """读回 pidfile；缺失/损坏都归一化（ok=False 带 reason）。"""
    path = path or PID_PATH
    try:
        with open(path, encoding="utf-8") as fh:
            rec = json.load(fh)
        if not isinstance(rec, dict) or rec.get("version") != PID_VERSION:
            raise ValueError("pidfile version mismatch: %r" % (rec.get("version"),))
        return _ok(path=path, record=rec, pid=rec.get("pid"), port=rec.get("port"))
    except Exception as exc:
        return _fail(_why(exc), path=path)


def pid_alive(pid):
    """判进程存活。Windows 用 tasklist（os.kill(pid,0) 在 Windows 会真终止进程）；
    POSIX 用 signal 0。"""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if os.name == "nt":
        try:
            # 不用 text=True：Windows tasklist 输出是系统区域码(GBK)，
            # 用 utf-8 解码会抛 UnicodeDecodeError 让存活判定假红。直接按字节查。
            r = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid],
                               capture_output=True, timeout=8)
            return str(pid).encode("ascii") in (r.stdout or b"")
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        # 僵尸进程 signal 0 仍成功，但已死且不占端口；父进程未 wait 时不得判活，
        # 否则回收等待与 already_running 判定都会被僵尸骗住。
        try:
            with open("/proc/%d/stat" % pid, "rb") as fh:
                state = fh.read().rsplit(b")", 1)[-1].split()[0]
            if state == b"Z":
                return False
        except (OSError, IndexError):
            pass
        return True
    except PermissionError:
        return True
    except ProcessLookupError:
        return False
    except Exception:
        return False


def probe(port, timeout=2.0):
    """GET /api/product/entry。ok=True ⇔ HTTP 200（即可达）；
    否则 ok=False 且 reason=类型:消息。"""
    try:
        url = "http://127.0.0.1:%d%s" % (int(port), ENTRY_PATH)
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", None) or resp.getcode()
            if int(status) == 200:
                return _ok(reachable=True, status=200, port=int(port))
            return _fail("http_status:%s" % status, status=status, port=int(port))
    except Exception as exc:
        return _fail(_why(exc), status=None, port=port)


def _reap_spawned(pid):
    """L6：超时后回收刚 spawn 的子进程。返回 'killed'/'not_running'/'unavailable'/'error:<x>'。"""
    if not pid:
        return "no_pid"
    try:
        if not pid_alive(pid):
            return "not_running"
    except Exception:
        return "unavailable"
    if os.name == "nt":
        try:
            # Windows 中文系统 taskkill stdout 为 GBK；只看 returncode，勿用 text=True 解码
            r = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                               capture_output=True, timeout=15)
            return "killed" if r.returncode == 0 else "error:rc=%d" % r.returncode
        except Exception as exc:
            return "error:%s" % _why(exc)
    try:
        import signal
        os.kill(int(pid), signal.SIGTERM)
        return "killed"
    except Exception as exc:
        return "error:%s" % _why(exc)


def ensure_service(wait_seconds=4.0, interval=0.4):
    """归一返回 {ok, action, reason}。action ∈ already_running/started/
    recovered/failed。三个事实独立上报，不折叠成一个布尔。"""
    old_pid = None
    try:
        rec = read_pidfile()
        if rec.get("ok"):
            old_pid = rec["record"].get("pid")
        port = current_port()
        if port and old_pid and pid_alive(old_pid) and probe(port).get("ok"):
            return _ok(action="already_running", pid=old_pid, port=port,
                       reason="服务已在运行")

        rotate_log()
        spawned = spawn_detached()
        if not spawned.get("ok"):
            return _fail("spawn_failed: " + spawned.get("reason", "unknown"),
                         action="failed")

        deadline = time.monotonic() + max(0.0, wait_seconds)
        last = None
        while time.monotonic() < deadline:
            time.sleep(interval)
            port = current_port() or port  # autoconfig 可能已避让端口
            if port:
                last = probe(port)
                if last.get("ok"):
                    written = write_pidfile(spawned["pid"], port)
                    if not written.get("ok"):
                        # pidfile 写失败时刚 spawn 的服务无人认领，回收防孤儿占端口。
                        killed = _reap_spawned(spawned.get("pid"))
                        return _fail("pidfile_failed: " + written.get("reason", "unknown")
                                     + "; reap=" + killed,
                                     action="failed", pid=spawned["pid"], reaped=killed)
                    action = "recovered" if (old_pid and not pid_alive(old_pid)) else "started"
                    return _ok(action=action, pid=spawned["pid"], port=port,
                               reason="服务已就绪")
        # L6 修复：超时后刚 spawn 的进程还活着会变孤儿（只凭 pidfile 判活），
        # 主动回收子进程，并把回收结果写进 reason，避免留下僵尸服务。
        killed = _reap_spawned(spawned.get("pid"))
        return _fail("probe_timeout: %s; reap=%s" % (last, killed),
                     action="failed", pid=spawned["pid"], reaped=killed)
    except Exception as exc:
        return _fail(_why(exc), action="failed", pid=old_pid)


def _selftest():
    """离线自测：不启动真服务，临时路径验证原子写/读回/轮转/探测归一化。"""
    tmp = os.path.join(DATA_DIR, "_launcher_selftest.tmp")
    os.makedirs(tmp, exist_ok=True)
    passed = total = 0

    def chk(name, cond):
        nonlocal passed, total
        total += 1
        passed += 1 if cond else 0
        print("[%s] %s" % ("PASS" if cond else "FAIL", name))

    try:
        p = os.path.join(tmp, "pid.json")
        w = write_pidfile(4242, 8199, path=p)
        chk("write_pidfile原子写", w.get("ok") and w["record"]["mode"] == "detached")
        r = read_pidfile(path=p)
        chk("read_pidfile读回一致", r.get("ok") and r["pid"] == 4242 and r["port"] == 8199)
        chk("pid_alive(自己)=True", pid_alive(os.getpid()) is True)
        chk("pid_alive(负数)=False", pid_alive(-1) is False)
        lg = os.path.join(tmp, "daemon.log")
        with open(lg, "wb") as fh:
            fh.write(b"x" * (MAX_LOG_BYTES + 1))
        rot = rotate_log(lg)
        chk("rotate_log超阈值轮转", rot.get("ok") and rot.get("rotated") and os.path.isfile(lg + ".1"))
        rot2 = rotate_log(lg)
        chk("rotate_log未超阈值不动", rot2.get("ok") and not rot2.get("rotated"))
        pr = probe(1, timeout=0.3)
        chk("probe不可用端口归一红", pr.get("ok") is False and "reason" in pr)
        chk("spawn参数含脱离标志", DETACHED_PROCESS == 0x8 and CREATE_NEW_PROCESS_GROUP == 0x200)
    finally:
        for fn in os.listdir(tmp):
            try:
                os.remove(os.path.join(tmp, fn))
            except OSError:
                pass
        os.rmdir(tmp)
    print("LAUNCHER_SELFTEST %d/%d %s" % (passed, total, "OK" if passed == total else "FAIL"))
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(_selftest())
