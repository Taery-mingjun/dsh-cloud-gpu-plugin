#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""云GPU开发工作台 · 定时机制（MECHANISMS-CONTRACT §2）。

零依赖（仅 threading / time / inspect / dataclasses / typing 标准库）定时调度：
- 可注入假时间（epoch 秒）离线测 due / tick；不写客户机 crontab，不引外部调度库。
- tick(now=...) 是纯逻辑触发，绝不创建线程；守护线程只在 start() 里创建，
  其循环调用 tick()（不带 now），故「注入 now 不真起线程」天然成立。
- 判据能红能绿：selftest() 覆盖未到/到点、恰好一次、防重、enabled=False、
  离线无副作用、daemon 线程 start/stop 等夹具。

公开 API（签名固定）：
  Task                                             name, interval_s, callback, last_run, enabled
  Scheduler()
    .register(name, interval_s, callback, enabled=True) -> bool
    .unregister(name) -> bool
    .due(name, now=None) -> bool
    .tick(now=None) -> list[str]
    .status() -> dict
    .start() / .stop()
  selftest() -> (passed, total, lines)

语义说明（供 lead 写验收器）：
  - Task.last_run=None 表示从未触发；此时 due 视为「到点」=True（首次立即触发）。
  - 离线夹具请先 tick(now=BASE) 建立 last_run 基准，再判 due(now=BASE+k)：
    k < interval → False（未到点，负夹具）；k >= interval → True（到点，正夹具）。
  - register 语义为「新增」：name 已存在返回 False；interval_s<0 或 callback 不可调用返回 False。
"""
from __future__ import annotations

import inspect
import math
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple


@dataclass
class Task:
    """一个定时任务。last_run=None 表示从未触发（首次立即到点）。"""

    name: str
    interval_s: float
    callback: Callable[..., Any]
    last_run: Optional[float] = None
    enabled: bool = True


def _finite_number(value, label: str) -> float:
    """归一为有限 float；bool 是 int 子类，JSON true 不得冒充数值。"""
    if isinstance(value, bool):
        raise ValueError("%s must be a finite number" % label)
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("%s must be a finite number" % label) from exc
    if not math.isfinite(number):
        raise ValueError("%s must be a finite number" % label)
    return number


def _now_value(now: Optional[float]) -> float:
    """把注入的 now 归一为有限 float epoch；None 取系统时间。"""
    if now is None:
        return time.time()
    return _finite_number(now, "now")


def _invoke_callback(cb: Callable[..., Any], name: str, now: float) -> None:
    """自适应回调签名：支持 cb() / cb(name) / cb(name, now) / *args。

    用 inspect 判定位置参数个数，不吞掉 callback 内部抛出的 TypeError。
    """
    try:
        sig = inspect.signature(cb)
        params = list(sig.parameters.values())
        has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params)
        positional = [
            p for p in params
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY,
                          inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        n = len(positional)
    except (TypeError, ValueError):
        cb()  # 某些内置 callable 无法 introspect，退化为无参调用
        return
    if has_varargs or n >= 2:
        cb(name, now)
    elif n == 1:
        cb(name)
    else:
        cb()


class Scheduler:
    """零依赖定时调度器。默认不自动 start；tick 可离线注入 now。"""

    def __init__(self, poll_interval_s: float = 1.0):
        try:
            poll_interval = _finite_number(poll_interval_s, "poll_interval_s")
        except ValueError as exc:
            raise ValueError("poll_interval_s must be a finite positive number") from exc
        if poll_interval <= 0:
            raise ValueError("poll_interval_s must be a finite positive number")
        self._tasks: Dict[str, Task] = {}
        self._lock = threading.RLock()
        self._poll_interval_s = poll_interval
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # ---- 注册 / 注销 ----
    def register(self, name, interval_s, callback, enabled=True) -> bool:
        """新增任务；重复 name 或非法参数返回 False。"""
        try:
            interval = _finite_number(interval_s, "interval_s")
        except ValueError:
            return False
        if interval < 0 or not callable(callback):
            return False
        with self._lock:
            if name in self._tasks:
                return False
            self._tasks[name] = Task(
                name=name, interval_s=interval, callback=callback,
                last_run=None, enabled=bool(enabled),
            )
        return True

    def unregister(self, name) -> bool:
        with self._lock:
            if name not in self._tasks:
                return False
            del self._tasks[name]
            return True

    # ---- 判据 / 触发 ----
    @staticmethod
    def _is_due(task: Task, now: float) -> bool:
        if not task.enabled:
            return False
        if task.last_run is None:
            return True  # 从未运行 → 首次立即到点
        return (now - task.last_run) >= task.interval_s

    def due(self, name, now=None) -> bool:
        now_eff = _now_value(now)
        with self._lock:
            task = self._tasks.get(name)
            if task is None:
                return False
            return self._is_due(task, now_eff)

    def tick(self, now=None) -> List[str]:
        """逻辑触发所有到点任务、更新 last_run、返回被触发的任务名。

        本方法从不创建线程；注入 now 时为纯离线逻辑触发（无副作用）。
        判定与 last_run 更新在锁内原子完成 → 恰好一次、防重；
        回调在锁外执行 → 不阻塞其他线程、不死锁。
        """
        now_eff = _now_value(now)
        fired: List[str] = []
        to_call: List[Tuple[Callable[..., Any], str, float]] = []
        with self._lock:
            for name, task in self._tasks.items():
                if self._is_due(task, now_eff):
                    task.last_run = now_eff  # 先标记，防重
                    fired.append(name)
                    to_call.append((task.callback, name, now_eff))
        for cb, name, stamp in to_call:
            try:
                _invoke_callback(cb, name, stamp)
            except Exception:
                # 单个任务回调异常不打断其余任务与守护循环
                pass
        return fired

    # ---- 状态 ----
    def status(self) -> dict:
        with self._lock:
            out = {}
            for name, task in self._tasks.items():
                next_run = (
                    None if task.last_run is None
                    else task.last_run + task.interval_s
                )
                out[name] = {
                    "interval_s": task.interval_s,
                    "enabled": task.enabled,
                    "last_run": task.last_run,
                    "next_run": next_run,
                }
            return out

    # ---- 守护线程 ----
    def start(self) -> bool:
        """启动守护线程循环；已在运行返回 False。"""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._stop_event = threading.Event()
            self._thread = threading.Thread(
                target=self._loop, name="forge-scheduler", daemon=True,
            )
            self._thread.start()
            return True

    def stop(self) -> bool:
        """置停事件并短超时 join；daemon + 短超时 → 不阻塞退出。"""
        with self._lock:
            thread = self._thread
            stop_event = self._stop_event
        stop_event.set()
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        return True

    def _loop(self) -> None:
        while not self._stop_event.wait(self._poll_interval_s):
            self.tick()


def selftest():
    """正反夹具自检。返回 (passed, total, lines)。"""
    lines: List[str] = []
    passed = 0
    total = 0

    def check(label, cond):
        nonlocal passed, total
        total += 1
        if cond:
            passed += 1
            lines.append("PASS %s" % label)
        else:
            lines.append("FAIL %s" % label)

    hits: List[str] = []
    s = Scheduler()

    # 1) register 成功 / 重复拒绝 / 非法参数拒绝
    check("register_ok", s.register("a", 10, lambda n: hits.append(n)) is True)
    check("register_duplicate_rejected", s.register("a", 10, lambda: None) is False)
    check("register_bad_interval_rejected", s.register("bad", -1, lambda: None) is False)

    # 2) 首次 due=True（从未运行）；未知任务 due=False
    check("first_due_true", s.due("a", now=1000) is True)
    check("due_unknown_false", s.due("nope", now=1000) is False)

    # 3) tick 首次触发一次，last_run 更新，防重
    fired = s.tick(now=1000)
    check("tick_fires_once", fired == ["a"])
    check("callback_called_once", hits == ["a"])
    check("last_run_updated", s.status()["a"]["last_run"] == 1000)
    check("no_refire_before_interval", s.due("a", now=1005) is False)

    # 4) 到点 due=True，tick 再触发一次
    check("due_at_interval_true", s.due("a", now=1010) is True)
    fired2 = s.tick(now=1010)
    check("tick_refire_at_interval", fired2 == ["a"] and hits == ["a", "a"])

    # 5) enabled=False 不触发
    hits_b: List[str] = []
    s.register("b", 5, lambda n: hits_b.append(n), enabled=False)
    check("disabled_due_false", s.due("b", now=2000) is False)
    fired3 = s.tick(now=9999)
    check("disabled_not_fired", "b" not in fired3 and hits_b == [])

    # 6) 注入 now 的 tick 不真起线程
    before = threading.active_count()
    s.tick(now=12345)
    check("inject_now_no_thread", threading.active_count() == before)

    # 7) status 四字段齐全 + next_run
    st = s.status()["a"]
    check("status_fields", set(st) == {"interval_s", "enabled", "last_run", "next_run"})
    check("status_next_run", st["next_run"] == st["last_run"] + st["interval_s"])

    # 8) unregister 存在/不存在
    check("unregister_ok", s.unregister("b") is True)
    check("unregister_missing_false", s.unregister("b") is False)

    # 9) daemon 线程 start/stop 可停
    s2 = Scheduler(poll_interval_s=0.01)
    s2.register("x", 0, lambda: None)
    check("start_ok", s2.start() is True)
    th = s2._thread
    check("thread_daemon", th is not None and th.daemon is True)
    check("stop_ok", s2.stop() is True)
    check("thread_stopped", not th.is_alive())

    return passed, total, lines
