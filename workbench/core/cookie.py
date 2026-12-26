# -*- coding: utf-8 -*-
"""云GPU开发工作台 · cookie 保活对接模块（worker forge-cookie，零外部依赖）。

CCG 五要素:
  C 条件 = PC 侧 accounts_state.json 可读（经 config.pc_root 参数化）；本地读不到=UNKNOWN
  C 目标 = 把 MECHANISMS-CONTRACT §0/§1 的 cookie 机制落成只读、可测、无副作用的纯逻辑
  G 动作 = status / freshness / refresh_command / status_command / probe / selftest
  G 判据 = 三账号齐 · freshness 三态能红能绿 · probe 正反夹具双向 · 不执行 login/refresh/daemon
  B 边界 = 只写本模块与 tests/test_cookie.py；不存 cookie 值、不执行副作用、不碰契约/KB/台账

凭据硬常量（§0.4）：本模块只读 PC 侧状态、返回触发命令字符串，绝不读/存 cookie 值，
绝不执行 login/refresh/daemon。命令需在 PC 侧 cookie_keepalive 目录手工执行。
异源恒 UNKNOWN（§0.14）：本地读不到 PC 真实状态一律 UNKNOWN，不假报 FRESH。
"""
import json
import os
import time as _time
from datetime import datetime, timedelta, timezone

# L2：无时区时间戳按工作台本地时区解释（PC 侧为 +08:00）。
# 用本机真实 UTC 偏移，不用硬编码固定 +8，兼容非中国时区部署。
_GMTOFF = getattr(_time.localtime(), "tm_gmtoff", None)
_LOCAL_TZ = timezone(timedelta(seconds=_GMTOFF)) if _GMTOFF is not None else timezone.utc

# 契约 §1 固定签名常量
ACCOUNTS = ("A", "B", "C")
VALID_FRESHNESS = ("FRESH", "STALE", "UNKNOWN")

# 路径参数化：默认值兜底（与 data/config.json 的 pc_root 默认值一致），实际优先从 store 读
DEFAULT_PC_ROOT = "."
_STATE_RELPATH = os.path.join("cookie_keepalive", "state", "accounts_state.json")

# probe 要求的字段类型（JSON 解码后为原生基础类型；type() is 严格区分 bool/int）
_REQUIRED_FIELDS = (
    ("logged_in", bool),
    ("last_refresh", str),
    ("jar_cookies", int),
    ("last_error", str),
)


# ---------------------------------------------------------------------------
# 内部：store 适配 / 状态读取 / 时间解析
# ---------------------------------------------------------------------------

def _pc_root(store):
    """从 store 取 pc_root：优先模块式 load_config()，其次 dict，再次 .get()。"""
    cfg = None
    if store is not None and hasattr(store, "load_config") and callable(store.load_config):
        try:
            cfg = store.load_config()
        except Exception:
            cfg = None
    if cfg is None and isinstance(store, dict):
        cfg = store
    if cfg is None and store is not None and hasattr(store, "get"):
        try:
            cfg = {"pc_root": store.get("pc_root")}
        except Exception:
            cfg = None
    if not isinstance(cfg, dict):
        cfg = {}
    return cfg.get("pc_root") or DEFAULT_PC_ROOT


def _state_path(store):
    """PC 侧 accounts_state.json 路径（pc_root 参数化，不硬编盘符）。"""
    return os.path.join(str(_pc_root(store)), _STATE_RELPATH)


def _load_state(store):
    """只读状态文件；不存在/坏 JSON/非 dict/编码错 → None（异源恒 UNKNOWN）。"""
    path = _state_path(store)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _parse_ts(raw):
    """把 last_refresh 解析为带时区的 datetime；失败返回 None。支持三种格式。"""
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=timezone.utc)
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        try:
            return datetime.fromtimestamp(raw, tz=timezone.utc)
        except (OSError, ValueError, OverflowError):
            return None
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    # 1) PC 侧 now() 原生格式：%Y-%m-%dT%H:%M:%S%z  （如 2026-12-21T10:00:00+0800）
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            pass
    # 2) ISO8601（+08:00 / Z 等）
    # L2 修复：无时区串旧版按 UTC 解释，PC 侧本地时间（+08:00）会被算成 8 小时前，
    # freshness 误判 STALE。改为按工作台本地时区解释（中国标准时间 +08:00）。
    try:
        iso = text[:-1] + "+00:00" if text.endswith("Z") else text
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is not None:
            return dt
        return dt.replace(tzinfo=_LOCAL_TZ)
    except ValueError:
        pass
    # 3) epoch 秒（数字字符串）
    try:
        return datetime.fromtimestamp(float(text), tz=timezone.utc)
    except (ValueError, OSError, OverflowError):
        return None


def _as_now(now):
    """把注入的 now 归一为带时区 datetime；失败返回 None。"""
    if now is None:
        return datetime.now(timezone.utc)
    return _parse_ts(now)


# ---------------------------------------------------------------------------
# 公开 API（契约 §1 固定签名）
# ---------------------------------------------------------------------------

def freshness(acct_state, now=None, max_age_s=3600):
    """按 last_refresh 距 now 的秒数判 FRESH/STALE/UNKNOWN。

    判定式（§1）：FRESH ⇔ 有 state ∧ 时间可解析 ∧ 0≤年龄≤阈值。
    显式登出（logged_in is False）→ UNKNOWN（不假报 FRESH）。
    jar_cookies 存在性由 status 层处理，本函数只判时间新鲜度。
    now 可注入 datetime / epoch 秒 / 时间字符串，离线可测。
    """
    if not isinstance(acct_state, dict):
        return "UNKNOWN"
    if acct_state.get("logged_in") is False:
        return "UNKNOWN"
    raw = acct_state.get("last_refresh")
    dt = _parse_ts(raw)
    if dt is None:
        return "UNKNOWN"
    now_dt = _as_now(now)
    if now_dt is None:
        return "UNKNOWN"
    try:
        age = (now_dt - dt).total_seconds()
    except (TypeError, ValueError):
        return "UNKNOWN"
    if age < 0:  # 未来时间（时钟不同步）不可信，不假报 FRESH
        return "UNKNOWN"
    if age > max_age_s:
        return "STALE"
    return "FRESH"


def _unknown_entry():
    """state 缺失/账号无效时的统一占位（不假报）。"""
    return {
        "logged_in": False,
        "last_refresh": "",
        "jar_cookies": 0,
        "jar_exists": False,
        "last_error": "",
        "freshness": "UNKNOWN",
    }


def status(store):
    """三账号只读状态汇总。

    返回 {acct: {logged_in, last_refresh, jar_cookies, jar_exists, last_error, freshness}}。
    读不到 state / 账号条目非法 → 该账号全 UNKNOWN（§1 判据）。
    jar 存在性由 state 证据推断：logged_in=True 且 jar_cookies>0 → jar_exists=True；
    若 state 显式给出 jar_cookies≤0 或 logged_in=False → 覆盖 freshness=UNKNOWN。
    jar_cookies 字段缺失时不判 jar 不存在（兼容只给时间的裸夹具），freshness 照常按时间算。
    """
    state = _load_state(store)
    out = {}
    for acct in ACCOUNTS:
        if state is None:
            out[acct] = _unknown_entry()
            continue
        a = state.get(acct)
        if not isinstance(a, dict):
            out[acct] = _unknown_entry()
            continue

        # 字段类型守门（与 probe 一致；§0.5 异源恒 UNKNOWN，不可信源不假报）：
        # logged_in 必须是 bool、last_refresh 必须是 str、jar_cookies 必须是 int、
        # last_error 必须是 str。任一类型错则该账号判 UNKNOWN。
        if (type(a.get("logged_in")) is not bool
                or type(a.get("last_refresh")) is not str
                or type(a.get("jar_cookies")) is not int
                or type(a.get("last_error")) is not str):
            entry = _unknown_entry()
            entry["last_refresh"] = a.get("last_refresh") if type(a.get("last_refresh")) is str else ""
            entry["last_error"] = a.get("last_error") if type(a.get("last_error")) is str else ""
            out[acct] = entry
            continue

        logged_in = a.get("logged_in") is True
        jar_cookies = a.get("jar_cookies", 0)
        # jar_exists：仅当显式给出 jar_cookies 且 >0 且 logged_in 时判真
        explicit_jar = "jar_cookies" in a
        try:
            jar_count_ok = explicit_jar and int(a["jar_cookies"]) > 0
        except (TypeError, ValueError):
            jar_count_ok = False
        jar_exists = bool(logged_in and jar_count_ok)

        fr = freshness(a)
        # 显式 jar 不存在（jar_cookies<=0）或显式登出 → 不假报 FRESH
        if explicit_jar and not jar_count_ok:
            fr = "UNKNOWN"
            logged_in = False

        out[acct] = {
            "logged_in": logged_in,
            "last_refresh": a.get("last_refresh", "") if isinstance(a.get("last_refresh", ""), str) else "",
            "jar_cookies": jar_cookies,
            "jar_exists": jar_exists,
            "last_error": a.get("last_error", "") if isinstance(a.get("last_error", ""), str) else "",
            "freshness": fr,
        }
    return out


def refresh_command(acct):
    """返回可跑的刷新命令原文（默认不执行）。无效账号返回空串。

    PC 侧命令模板：python keepalive.py refresh [A|B|C]（在 cookie_keepalive 目录执行）。
    """
    a = str(acct).upper()
    if a not in ACCOUNTS:
        return ""
    return "python keepalive.py refresh %s" % a


def status_command():
    """返回可跑的状态读回命令原文（默认不执行）。"""
    return "python keepalive.py status"


def probe(store):
    """零副作用只读探针：能读到 state 且三账号字段齐、类型对=绿；否则红。

    正向夹具（临时合法 state）绿、负向夹具（state 缺失/字段乱/类型错）红。
    只 open 读文件，不写、不执行任何命令。
    """
    path = _state_path(store)
    state = _load_state(store)
    if state is None:
        return {"ok": False, "detail": "state 不可读/非法 JSON/非 dict: %s" % path}
    bad = []
    for acct in ACCOUNTS:
        a = state.get(acct)
        if not isinstance(a, dict):
            bad.append("%s:缺失或非dict" % acct)
            continue
        for key, typ in _REQUIRED_FIELDS:
            if key not in a:
                bad.append("%s.%s:缺字段" % (acct, key))
            elif type(a[key]) is not typ:
                bad.append("%s.%s:类型非%s" % (acct, key, typ.__name__))
    if bad:
        return {"ok": False, "detail": "字段校验失败: " + "; ".join(bad)}
    return {"ok": True, "detail": "state 可读且三账号字段齐类型对: %s" % path}


def selftest():
    """模块自检：返回 (passed, total, lines)。全绿 ⇔ passed==total。"""
    import tempfile

    passed = 0
    total = 0
    lines = []

    def check(name, cond):
        nonlocal passed, total
        total += 1
        if cond:
            passed += 1
            lines.append("PASS " + name)
        else:
            lines.append("FAIL " + name)

    class FakeStore(object):
        def __init__(self, root):
            self.root = root

        def load_config(self):
            return {"pc_root": self.root}

    with tempfile.TemporaryDirectory() as td:
        st = FakeStore(td)
        state_dir = os.path.join(td, "cookie_keepalive", "state")
        path = os.path.join(state_dir, "accounts_state.json")

        # -- 契约常量 --
        check("ACCOUNTS_exact", ACCOUNTS == ("A", "B", "C"))

        # -- 读不到 state：三账号齐 + 全 UNKNOWN（异源恒 UNKNOWN） --
        s0 = status(st)
        check("status_missing_three_accts", set(s0) == set(ACCOUNTS))
        check("status_missing_all_unknown",
              all(s0[a]["freshness"] == "UNKNOWN" and s0[a]["logged_in"] is False for a in ACCOUNTS))
        check("probe_missing_red", probe(st)["ok"] is False)

        # -- 造合法 state（用相对当前时间，离线可测，无时间炸弹） --
        # 旧夹具写死 10:00，status() 用真实 now 判新鲜度；随真实时间推移，
        # 一旦 last_refresh 距今 > max_age_s(3600s) 就从 FRESH 变 STALE，夹具随时间变红。
        # 改为「当前时刻 - 100s」，任何时刻跑都在 FRESH 窗口内，且仍离 STALE 阈值有充足余量。
        base = datetime.now(timezone(timedelta(hours=8))) - timedelta(seconds=100)
        ts = base.strftime("%Y-%m-%dT%H:%M:%S%z")
        os.makedirs(state_dir, exist_ok=True)
        good = {}
        for a in ACCOUNTS:
            good[a] = {"logged_in": True, "email": "x@y.z", "last_login": ts,
                       "last_refresh": ts, "jar_cookies": 5, "last_error": ""}
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(good, fh, ensure_ascii=False)

        # -- status 正向：三账号齐 + FRESH + jar_exists --
        s1 = status(st)
        check("status_good_three_accts", set(s1) == set(ACCOUNTS))
        check("status_good_fresh", all(s1[a]["freshness"] == "FRESH" for a in ACCOUNTS))
        check("status_good_logged_in", all(s1[a]["logged_in"] is True for a in ACCOUNTS))
        check("status_good_jar_exists", all(s1[a]["jar_exists"] is True for a in ACCOUNTS))
        check("status_field_keys", all(set(s1[a]) == {"logged_in", "last_refresh", "jar_cookies",
                                                      "jar_exists", "last_error", "freshness"}
                                       for a in ACCOUNTS))
        check("probe_good_green", probe(st)["ok"] is True)

        # -- freshness 三态（注入 now，能红能绿） --
        check("freshness_FRESH", freshness({"logged_in": True, "last_refresh": ts, "jar_cookies": 5},
                                           now=base + timedelta(seconds=100)) == "FRESH")
        check("freshness_STALE", freshness({"logged_in": True, "last_refresh": ts, "jar_cookies": 5},
                                           now=base + timedelta(seconds=3700), max_age_s=3600) == "STALE")
        check("freshness_UNKNOWN_bad_time",
              freshness({"logged_in": True, "last_refresh": "not-a-time"}, now=base) == "UNKNOWN")
        check("freshness_UNKNOWN_logout",
              freshness({"logged_in": False, "last_refresh": ts}, now=base) == "UNKNOWN")
        check("freshness_UNKNOWN_empty", freshness({}, now=base) == "UNKNOWN")
        check("freshness_UNKNOWN_future",
              freshness({"last_refresh": ts}, now=base - timedelta(seconds=10)) == "UNKNOWN")

        # -- probe 负向：字段乱/类型错 → 红 --
        bad = {"A": {"logged_in": "yes", "last_refresh": 123, "jar_cookies": "5", "last_error": ""}}
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(bad, fh, ensure_ascii=False)
        check("probe_bad_types_red", probe(st)["ok"] is False)
        # state 里 logged_in=False 且 jar_cookies=0 → 不假报 FRESH
        sb = status(st)
        check("status_bad_not_fresh", sb["A"]["freshness"] == "UNKNOWN")

        # -- 命令原文字串 + 不执行副作用（调用前后目录文件集合不变） --
        before = set(os.listdir(td))
        c1 = refresh_command("A")
        c2 = status_command()
        after = set(os.listdir(td))
        check("refresh_command_is_str", isinstance(c1, str) and "refresh" in c1 and "A" in c1)
        check("status_command_is_str", isinstance(c2, str) and "status" in c2)
        check("refresh_command_invalid_acct", refresh_command("X") == "")
        check("no_side_effect", before == after)

    return passed, total, lines


if __name__ == "__main__":
    p, t, ls = selftest()
    for line in ls:
        print(line)
    print("selftest: %d/%d" % (p, t))
    raise SystemExit(0 if p == t else 1)
