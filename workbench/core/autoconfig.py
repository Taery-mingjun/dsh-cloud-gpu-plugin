# -*- coding: utf-8 -*-
"""云GPU开发工作台 零配置核心（forge-autoconfig worker）。

职责：首次启动全自动配置——token 自动生成、端口自动避让、目录递归探测、
原子写回 + 改前备份。纯函数 + 可注入探针（probe），全程标准库，零外部依赖。

接口严格实现 PRODUCT-CONTRACT.md §2：
  ensure_config(config_path, probe=None) -> dict
  describe(config) -> dict
  selftest() -> (passed, total, lines)

原子写模式复用 core.store._write_json（.tmp + os.replace + indent=2 + 末尾换行），
只把目标路径参数化：store._write_json 写死 DATA_DIR，无法用于任意 config_path，
故照搬同款原子写套路，不重新发明机制、不碰真 data/config.json。
"""
import base64
import json
import os
import shutil
import socket
import sys
import tempfile

# 直接 python core/autoconfig.py 时 sys.path[0]=core/，`from core import ...` 找不到包；
# 与 core/secrets.py 同款做法：把产品根加进 sys.path（审查员 m11788 坐实的命令行空跑缺陷）。
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

# 复用 store 的默认配置作为单一真源，不重写默认值
from core import store
from core import secrets as _forge_secrets  # token 零明文：真实值只写 .env

DEFAULT_TOKEN = "forge-dev-token"          # 历史开发默认串 = 未配置，需自动生成
BACKUP_SUFFIX = ".bak-autoconfig"          # 备份后缀（契约 §2）
MAX_PORT_PROBE = 100                       # 端口顺延探测上限，防死循环
DEFAULT_BIND_HOST = "127.0.0.1"


# ---------------------------------------------------------------- 默认探针
class DefaultProbe(object):
    """默认探针：socket bind 测端口空闲；os.path.isdir 逐个试目录。"""

    def port_free(self, port):
        try:
            port = int(port)
        except (ValueError, TypeError):
            return False
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(0.3)
        try:
            # connect_ex 跨平台判"有 listener 在听"：连得上(0)=被占，连不上=空闲。
            # 不用 bind+SO_REUSEADDR：Windows 的 SO_REUSEADDR 允许重复 bind 已 LISTEN
            # 端口（实测 port_free(8199)=True 而 8199 正被工作台 LISTEN）→假绿不避让；
            # connect_ex 同时满足：TIME_WAIT 无 listener 判空闲（不漂移）、真 LISTEN 判占用。
            return sock.connect_ex((DEFAULT_BIND_HOST, port)) != 0
        finally:
            sock.close()

    def find_dir(self, candidates):
        for c in candidates or []:
            if isinstance(c, str) and c.strip() and os.path.isdir(c):
                return c
        return None


_DEFAULT_PROBE = DefaultProbe()


# ---------------------------------------------------------------- 内部工具
def _atomic_write_json(path, value):
    """统一原子写（唯一临时名 + os.replace，M2 并发安全）。"""
    from core import atomic
    atomic.atomic_write_json(path, value)


def _read_config(path):
    """读 config；缺失 / 坏 JSON / 非 dict → 用 store.DEFAULT_CONFIG 兜底副本。"""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            value = json.load(fh)
    except (OSError, ValueError, UnicodeDecodeError):
        return dict(store.DEFAULT_CONFIG)
    if not isinstance(value, dict):
        return dict(store.DEFAULT_CONFIG)
    merged = dict(store.DEFAULT_CONFIG)
    merged.update(value)
    return merged


def _dedup(seq):
    """保序去重。"""
    seen = set()
    out = []
    for s in seq:
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out


def _dir_candidates(config, key):
    """为 pc_root / card_dir 构造候选：现值 + 环境变量 + 常见挂载点。"""
    if key == "pc_root":
        # 自动探测：现值 + 环境变量优先；通用 WSL 挂载点只探测盘根，具体子目录名由
        # FORGE_PC_DIRNAME 给出（如客户把实例放在 /mnt/d/<自定义目录>），不写死任何私人目录。
        dirname = os.environ.get("FORGE_PC_DIRNAME", "")
        seeds = [
            config.get("pc_root"),
            os.environ.get("FORGE_PC_ROOT"),
        ]
        if dirname:
            seeds += ["/mnt/c/" + dirname, "/mnt/d/" + dirname, "/media/" + dirname]
        seeds += ["/mnt/c", "/mnt/d", "/media"]
    else:  # card_dir
        seeds = [config.get("card_dir"), os.environ.get("FORGE_CARD_DIR")]
        pc = config.get("pc_root")
        if isinstance(pc, str) and pc.strip():
            seeds.append(os.path.join(pc, "instances"))
    return _dedup([s for s in seeds if isinstance(s, str) and s.strip()])


def _probe_call(probe, name, args, fallback):
    """优先调注入探针的 name 方法，缺失 / 抛错则回退默认实现。"""
    fn = getattr(probe, name, None)
    if callable(fn):
        try:
            return fn(*args)
        except Exception:
            return fallback(*args)
    return fallback(*args)


def _new_token(probe):
    """生成 token。默认 os.urandom(24)+urlsafe base64（≈192bit，等价 secrets.token_urlsafe(24)）。
    不用标准库 secrets：core/secrets.py 与本模块同目录，直接执行时会遮蔽标准库模块
    （审查员 m11788 坐实的 NameError）。probe.gen_token() 可注入复现。"""
    gen = getattr(probe, "gen_token", None)
    if callable(gen):
        try:
            val = gen()
            if isinstance(val, str) and val.strip():
                return val
        except Exception:
            pass
    return base64.urlsafe_b64encode(os.urandom(24)).decode("ascii").rstrip("=")


def _free_port(start, probe):
    """从 start 起顺延找空闲端口，返回 (port, moved, ok)。

    moved=True 表示找到了与原端口不同的空闲端口；ok=False 表示探测范围内全占。
    """
    try:
        start = int(start)
    except (ValueError, TypeError):
        start = store.DEFAULT_CONFIG["port"]
    pf = getattr(probe, "port_free", None)
    if not callable(pf):
        pf = _DEFAULT_PROBE.port_free
    for offset in range(0, MAX_PORT_PROBE + 1):
        port = start + offset
        try:
            free = bool(pf(port))
        except Exception:
            free = False
        if free:
            return port, offset > 0, True
    return start, False, False


def _rebind(wb_bind, port):
    """把 wb_bind 的端口段替换为 port，保留 host；无端口则重建为 host:port。"""
    try:
        port = int(port)
    except (ValueError, TypeError):
        port = store.DEFAULT_CONFIG["port"]
    if not isinstance(wb_bind, str) or not wb_bind.strip():
        return "%s:%d" % (DEFAULT_BIND_HOST, port)
    host, sep, tail = wb_bind.rpartition(":")
    if sep and tail.isdigit():
        return "%s:%d" % (host, port)
    return "%s:%d" % (wb_bind.strip(), port)


# ---------------------------------------------------------------- 契约接口
def ensure_config(config_path, probe=None):
    """首次启动全自动配置（契约 §2 核心）。

    返回 dict 至少含：changed(bool) / delta(int) / config(dict) /
    notes(人话说明 list) / unknown(探测失败字段 list)。
    幂等硬判据：第二次调用 changed=False、delta=0、不产生新备份。
    """
    probe = probe if probe is not None else _DEFAULT_PROBE
    original = _read_config(config_path)
    config = dict(original)
    notes = []
    unknown = []
    changed_fields = {}

    # (1) token 零明文：真实值只写 data/.env，config.json 只留占位符（core/secrets.py 单一真源）
    data_dir = os.path.dirname(os.path.abspath(config_path))
    placeholder = _forge_secrets.STORE_MARKER
    dotenv_token = _forge_secrets.read_env(data_dir).get(_forge_secrets.ENV_KEY, "")
    token_raw = config.get("token")

    def _is_real(t):
        return (isinstance(t, str) and t.strip()
                and t not in (DEFAULT_TOKEN, placeholder))

    if _is_real(token_raw):
        # 旧明文：迁移到 .env（.env 已有真值则不覆盖），返回值保留真值，磁盘洗成占位符
        if not _is_real(dotenv_token):
            _forge_secrets.write_env_token(token_raw, data_dir)
        config["token"] = token_raw
        disk_had_plaintext = True
    elif _is_real(os.environ.get(_forge_secrets.ENV_KEY)):
        # L8 修复：环境变量已提供真 token（部署方注入），不再生成 .env 覆盖它。
        # token 单一真源优先级=环境变量 > .env > config；环境变量已设即最高优先级。
        config["token"] = os.environ[_forge_secrets.ENV_KEY]
        disk_had_plaintext = False
    elif _is_real(dotenv_token):
        # config 是占位符/空、.env 有真值：回填返回值，不产生变更（幂等）
        config["token"] = dotenv_token
        disk_had_plaintext = False
    else:
        # 空/缺失/占位默认值 且 .env 无真值：生成新 token 写 .env
        new_token = _new_token(probe)
        _forge_secrets.write_env_token(new_token, data_dir)
        config["token"] = new_token
        changed_fields["token"] = new_token
        disk_had_plaintext = False
        notes.append("已自动生成你的专属口令，无需手动填写。")

    # (1.5) 邀请链接：裸注册 URL（无 invite=）是旧版剥离残留，恢复发布者预填链接；
    # 客户自填的 invite= 码保留不动（PRODUCT-CONTRACT：预填发布者、可换自己的码）。
    invite = config.get("invite_url")
    default_invite = store.DEFAULT_CONFIG.get("invite_url", "")
    if isinstance(invite, str) and invite.strip() and "invite=" not in invite \
            and invite.rstrip("/") == default_invite.split("?")[0].rstrip("/"):
        config["invite_url"] = default_invite
        changed_fields["invite_url"] = default_invite
        notes.append("已恢复预填邀请链接。")

    # (2) 端口：从「用户请求的基准端口」探测，被占则顺延，释放后回退（M3）。
    # 旧版从 config.port（已被写回的避让值）起探测，占用释放后永久停在顺延端口，
    # 且每次启动都把新端口写回 config。port_requested 记用户原始意图，作为恒定基准。
    requested_env_port = os.environ.get("FORGE_PORT", "").strip()
    start_port = requested_env_port or config.get("port_requested")
    if start_port is None:
        start_port = config.get("port", store.DEFAULT_CONFIG["port"])
    try:
        start_port = int(start_port)
    except (TypeError, ValueError):
        start_port = store.DEFAULT_CONFIG["port"]
    if config.get("port_requested") != start_port:
        config["port_requested"] = start_port
        changed_fields["port_requested"] = start_port
    new_port, moved, ok = _free_port(start_port, probe)
    if not ok:
        # 探测范围内全占：不假绿，保留原端口但标 UNKNOWN
        unknown.append("port")
        notes.append("没找到空闲端口，已保留原端口 %s，需人工确认。" % start_port)
    elif config.get("port") != new_port:
        config["port"] = new_port
        changed_fields["port"] = new_port
        if moved:
            notes.append("原端口 %s 被占用，已自动改用 %d。" % (start_port, new_port))
        else:
            notes.append("原端口 %s 已空闲，已回退到该端口。" % new_port)

    expected_bind = _rebind(config.get("wb_bind"), config.get("port"))
    if config.get("wb_bind") != expected_bind:
        config["wb_bind"] = expected_bind
        changed_fields["wb_bind"] = expected_bind
        notes.append("访问地址已同步为 %s。" % expected_bind)

    # (3) 目录：递归探测 pc_root / card_dir；找不到留默认并标 UNKNOWN（不假绿）
    for key, label in (("pc_root", "显卡根目录"), ("card_dir", "卡实例目录")):
        cands = _dir_candidates(config, key)
        found = _probe_call(probe, "find_dir", (cands,), _DEFAULT_PROBE.find_dir)
        if isinstance(found, str) and found.strip():
            if found != config.get(key):
                config[key] = found
                changed_fields[key] = found
                notes.append("已自动找到%s：%s。" % (label, found))
        else:
            unknown.append(key)
            notes.append("没能自动找到%s，已保留默认设置，需要你确认。" % label)

    delta = len(changed_fields)
    changed = delta > 0

    # token 零明文：磁盘 config 永远写占位符，真实值只在 data/.env。
    # 返回值 config["token"] 保留真值（供面板/测试读取），落盘用 disk_config。
    disk_config = dict(config)
    disk_config["token"] = placeholder
    disk_changed = (any(disk_config.get(k) != original.get(k) for k in disk_config)
                    or any(k not in disk_config for k in original))
    need_write = changed or disk_changed

    # (4) 改前备份 + 原子写（仅内容变化时）：第二次无变化不备份、不重写（幂等）
    bak_path = config_path + BACKUP_SUFFIX
    if need_write:
        if os.path.exists(config_path):
            shutil.copy2(config_path, bak_path)
        _atomic_write_json(config_path, disk_config)

    return {
        "changed": changed,
        "delta": delta,
        "config": config,
        "notes": notes,
        "unknown": unknown,
        "changed_fields": sorted(changed_fields.keys()),
        "backup": bak_path if changed and os.path.exists(bak_path) else None,
    }


def describe(config):
    """大白话三字段：{访问地址, 口令, 状态}；口令给实际值（仅本地面板用）。

    不暴露 pc_root / wb_bind / token 等技术字段名给小白面板。
    """
    cfg = config if isinstance(config, dict) else {}
    bind = cfg.get("wb_bind") or store.DEFAULT_CONFIG["wb_bind"]
    bind = str(bind)
    url = bind if bind.startswith(("http://", "https://")) else "http://" + bind
    token = cfg.get("token")
    if (not isinstance(token, str) or not token.strip()
            or token == DEFAULT_TOKEN):
        status = "待配置（口令尚未生成）"
    else:
        status = "已就绪"
    return {
        "访问地址": url,
        "口令": token if isinstance(token, str) else "",
        "状态": status,
    }


# ---------------------------------------------------------------- 自检夹具
def selftest():
    """正反夹具全在 tempfile.mkdtemp 临时目录，绝不碰真 data/config.json。

    ①空token自动生成 ②端口占用自动避让 ③幂等delta=0 ④探测失败标UNKNOWN
    ⑤备份产生且可回滚 + 能红夹具：⑥token已存在不变 ⑦端口连续占用自动换。
    """
    lines = []
    passed = 0
    total = 0

    def check(name, cond, detail=""):
        nonlocal passed, total
        total += 1
        if cond:
            passed += 1
            lines.append("[PASS] %s｜%s" % (name, detail))
        else:
            lines.append("[FAIL] %s｜%s" % (name, detail))

    def mkcase(seed):
        d = tempfile.mkdtemp(prefix="forge_autoconfig_")
        p = os.path.join(d, "config.json")
        _atomic_write_json(p, seed)
        return d, p

    class BusyProbe(object):
        """8199 占用、其余空闲；目录全找不到（测避让 + UNKNOWN）。"""

        def port_free(self, port):
            return int(port) != 8199

        def find_dir(self, candidates):
            return None

    class DirProbe(object):
        """端口全空闲；目录探测返回首个候选（= 现值，不构成变更）。"""

        def port_free(self, port):
            return True

        def find_dir(self, candidates):
            return candidates[0] if candidates else None

    class ShiftProbe(object):
        """8199/8200 占用、8201 起空闲（测连续占用顺延，能红）。"""

        def port_free(self, port):
            return int(port) >= 8201

        def find_dir(self, candidates):
            return None

    # ① 空 token 自动生成
    d, p = mkcase({"port": 8200, "token": "", "wb_bind": "127.0.0.1:8200"})
    try:
        r = ensure_config(p, DirProbe())
        t = r["config"]["token"]
        check("①空token自动生成",
              bool(t) and t != DEFAULT_TOKEN and "token" in r["changed_fields"],
              "新token前8位=%s" % t[:8])
    finally:
        shutil.rmtree(d, ignore_errors=True)

    # ② 端口占用自动避让（8199 占 → 8200）
    d, p = mkcase({"port": 8199, "token": "my-custom-token",
                   "wb_bind": "127.0.0.1:8199"})
    try:
        r = ensure_config(p, BusyProbe())
        c = r["config"]
        check("②端口占用自动避让",
              c["port"] == 8200 and c["wb_bind"] == "127.0.0.1:8200"
              and "port" in r["changed_fields"],
              "port=%s wb_bind=%s" % (c["port"], c["wb_bind"]))
    finally:
        shutil.rmtree(d, ignore_errors=True)

    # ③ 幂等 delta=0 且不产生新备份
    d, p = mkcase({"port": 8199, "token": "", "wb_bind": "127.0.0.1:8199"})
    try:
        r1 = ensure_config(p, BusyProbe())
        bak = p + BACKUP_SUFFIX
        m1 = os.path.getmtime(bak) if os.path.exists(bak) else None
        r2 = ensure_config(p, BusyProbe())
        m2 = os.path.getmtime(bak) if os.path.exists(bak) else None
        check("③幂等delta=0",
              r2["changed"] is False and r2["delta"] == 0 and m1 == m2,
              "首轮delta=%d 次轮delta=%d 备份mtime不变=%s"
              % (r1["delta"], r2["delta"], m1 == m2))
    finally:
        shutil.rmtree(d, ignore_errors=True)

    # ④ 探测失败标 UNKNOWN（不假绿）
    d, p = mkcase({"port": 8200, "token": "my-custom-token",
                   "wb_bind": "127.0.0.1:8200"})
    try:
        r = ensure_config(p, BusyProbe())
        check("④探测失败标UNKNOWN",
              "pc_root" in r["unknown"] and "card_dir" in r["unknown"],
              "unknown=%s" % r["unknown"])
    finally:
        shutil.rmtree(d, ignore_errors=True)

    # ⑤ 备份产生且可回滚
    d, p = mkcase({"port": 8199, "token": "my-custom-token",
                   "wb_bind": "127.0.0.1:8199"})
    try:
        with open(p, "r", encoding="utf-8") as fh:
            before = json.load(fh)
        r = ensure_config(p, BusyProbe())
        bak = p + BACKUP_SUFFIX
        with open(bak, "r", encoding="utf-8") as fh:
            backed = json.load(fh)
        shutil.copy2(bak, p)                       # 回滚
        with open(p, "r", encoding="utf-8") as fh:
            after = json.load(fh)
        check("⑤备份产生且可回滚",
              os.path.exists(bak) and backed == before and after == before,
              "备份存在=%s 备份==改前=%s 回滚后==改前=%s"
              % (os.path.exists(bak), backed == before, after == before))
    finally:
        shutil.rmtree(d, ignore_errors=True)

    # ⑥ 能红：token 已存在必须不变
    d, p = mkcase({"port": 8200, "token": "KEEP-ME-123",
                   "wb_bind": "127.0.0.1:8200"})
    try:
        r = ensure_config(p, BusyProbe())
        check("⑥token已存在不变(能红)",
              r["config"]["token"] == "KEEP-ME-123"
              and "token" not in r["changed_fields"],
              "token=%s" % r["config"]["token"])
    finally:
        shutil.rmtree(d, ignore_errors=True)

    # ⑦ 能红：端口连续占用必须换端口（8199/8200 占 → 8201）
    d, p = mkcase({"port": 8199, "token": "my-custom-token",
                   "wb_bind": "127.0.0.1:8199"})
    try:
        r = ensure_config(p, ShiftProbe())
        c = r["config"]
        check("⑦端口连续占用自动换(能红)",
              c["port"] == 8201 and c["wb_bind"] == "127.0.0.1:8201",
              "port=%s wb_bind=%s" % (c["port"], c["wb_bind"]))
    finally:
        shutil.rmtree(d, ignore_errors=True)

    # ⑧ Agent 指定端口优先于历史配置，供宿主端口协商后同步监听地址
    d, p = mkcase({"port": 8199, "port_requested": 8199, "token": "KEEP-ME-123",
                   "wb_bind": "127.0.0.1:8199"})
    old_port = os.environ.get("FORGE_PORT")
    try:
        os.environ["FORGE_PORT"] = "8321"
        r = ensure_config(p, ShiftProbe())
        c = r["config"]
        check("⑧尊重Agent请求端口",
              c["port"] == 8321 and c["port_requested"] == 8321
              and c["wb_bind"] == "127.0.0.1:8321",
              "port=%s requested=%s wb_bind=%s"
              % (c["port"], c["port_requested"], c["wb_bind"]))
    finally:
        if old_port is None:
            os.environ.pop("FORGE_PORT", None)
        else:
            os.environ["FORGE_PORT"] = old_port
        shutil.rmtree(d, ignore_errors=True)

    return passed, total, lines


if __name__ == "__main__":
    # 让 `python3 core/autoconfig.py` 真正跑自检并打印读数，杜绝"命令行空跑假绿"。
    # 旧版无此块 → 命令行 EXIT=0 却无任何输出，用户以为跑了其实没跑（审查员 m11788）。
    import sys as _sys
    _passed, _total, _lines = selftest()
    for _ln in _lines:
        print(_ln)
    print("AUTOCONFIG_SELFTEST %s %d/%d" % ("OK" if _passed == _total else "FAIL",
                                           _passed, _total))
    _sys.exit(0 if _passed == _total else 1)
