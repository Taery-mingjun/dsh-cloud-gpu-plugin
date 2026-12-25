# -*- coding: utf-8 -*-
"""云GPU开发工作台 token 保密层（B 卡 forge-secrets）。

职责：token 零明文——环境变量优先 + data/.env 落盘（chmod 600）+ 旧 config 明文迁移 + 自动生成。

优先级（get_token）：
    1) os.environ["FORGE_TOKEN"]
    2) data/.env 里的 FORGE_TOKEN
    3) config.json 旧明文（读到即迁移写 .env 并从 config 清空）
    4) 自动生成随机串写 .env

纪律：纯标准库；.env 用 KEY=VALUE 行解析（# 注释/空行忽略，去引号）；写 .env 后 chmod 600，
Windows 无 POSIX 语义时降级不报错。所有路径相对 data_dir 解析，默认 store.DATA_DIR（动态，
测试可覆盖）——这样 test_api 把 store.DATA_DIR 指向临时目录时不会碰真 data/.env。

对外接口：
    get_token(config=None, data_dir=None, clear_disk=True) -> str
    read_env(data_dir=None) -> dict
    write_env_token(token, data_dir=None) -> (ok, path)
    load_env_to_os(data_dir=None) -> list[str]
    env_path(data_dir=None) -> str
    selftest() -> (passed, total, lines)
"""
import base64
import json
import os
import stat
import sys

# 直接 python core/secrets.py --selftest 时 sys.path[0]=core/，需把产品根加进来
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from core import store

ENV_KEY = "FORGE_TOKEN"
ENV_FILE = ".env"
STORE_MARKER = "<stored-in-env>"   # config.json 的占位符（非真实凭据）
DEV_DEFAULT = "forge-dev-token"    # 历史开发默认串，视为"未配置"，不当中性迁移源
_GEN_BYTES = 24                    # token_urlsafe(24) ≈ 32 字符，熵 192 bit


def env_path(data_dir=None):
    """.env 绝对路径。data_dir 缺省取 store.DATA_DIR（动态，测试可覆盖）。"""
    d = data_dir if data_dir is not None else store.DATA_DIR
    return os.path.join(d, ENV_FILE)


def _parse_env(path):
    """纯标准库解析 KEY=VALUE 行；# 注释/空行忽略；去成对引号。读失败返回 {}。"""
    out = {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for raw in fh:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key = key.strip()
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                    value = value[1:-1]
                if key:
                    out[key] = value
    except (OSError, UnicodeDecodeError):
        pass
    return out


def read_env(data_dir=None):
    """读 data/.env 全部键值；不存在/坏文件返回 {}。"""
    return _parse_env(env_path(data_dir))


def write_env_token(token, data_dir=None):
    """把 FORGE_TOKEN=<token> 写入 .env（保留其他键），chmod 600。返回 (ok, path)。

    原子写：先写 .tmp 再 os.replace，避免半截文件。权限收紧用 stat.S_IRUSR|S_IWUSR (0o600)；
    Windows 无 POSIX 语义时 os.chmod 抛错降级，不影响功能。
    """
    if not isinstance(token, str) or not token.strip():
        return False, ""
    path = env_path(data_dir)
    directory = os.path.dirname(path)
    try:
        os.makedirs(directory, exist_ok=True)
        values = _parse_env(path)
        values[ENV_KEY] = token
        from core import atomic
        lines = ["# 云GPU开发工作台 凭据文件，请勿提交到版本库\n"]
        for key in sorted(values):
            lines.append("%s=%s\n" % (key, values[key]))
        atomic.atomic_write_text(path, "".join(lines))
        try:
            os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)  # 0o600
        except (OSError, NotImplementedError):
            pass  # Windows 无 POSIX 权限语义，降级
        return True, path
    except (OSError, UnicodeEncodeError):
        return False, path


def load_env_to_os(data_dir=None):
    """把 .env 的键值加载到 os.environ（不覆盖已存在的键）。返回加载的键列表。"""
    loaded = []
    for key, value in read_env(data_dir).items():
        if key and key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded


def _clear_config_token(data_dir=None):
    """把 data_dir/config.json 的 token 字段清空（迁移后不留明文）。失败静默返回 False。"""
    d = data_dir if data_dir is not None else store.DATA_DIR
    path = os.path.join(d, "config.json")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
        if not isinstance(cfg, dict):
            return False
        if cfg.get("token") in ("", STORE_MARKER, None, DEV_DEFAULT):
            return False  # 非明文，无需清
        cfg["token"] = ""
        from core import atomic
        atomic.atomic_write_json(path, cfg)
        return True
    except (OSError, ValueError, UnicodeDecodeError):
        return False


def get_token(config=None, data_dir=None, clear_disk=True):
    """取真实 token（四级优先）。

    config 可为 dict / None；第 3 级迁移会就地把 config["token"] 置为 ""。
    clear_disk=True 时迁移会同时清空磁盘 config.json 的明文；autoconfig 自行写占位符时
    传 False，避免与其备份/原子写竞态。
    """
    # 1) 环境变量优先（行为尺：FORGE_TOKEN=envtest123 必须直接返回 envtest123）
    env_val = os.environ.get(ENV_KEY)
    if isinstance(env_val, str) and env_val.strip():
        return env_val

    # 2) .env
    dotenv = read_env(data_dir).get(ENV_KEY)
    if isinstance(dotenv, str) and dotenv.strip():
        return dotenv

    # 3) config 旧明文 → 迁移到 .env + 就地清空
    cfg = config if isinstance(config, dict) else {}
    raw = cfg.get("token")
    if isinstance(raw, str) and raw.strip() and raw not in (STORE_MARKER, DEV_DEFAULT):
        migrated, _ = write_env_token(raw, data_dir)
        # Never discard the only durable copy when the .env write failed.
        # Keep the legacy value available for this run and retry migration later.
        if migrated:
            cfg["token"] = ""
            if clear_disk:
                _clear_config_token(data_dir)
        return raw

    # 4) 自动生成随机串写 .env
    # 不用标准库 secrets：本模块名 secrets.py 在直接执行时会遮蔽标准库，
    # 改用 os.urandom + urlsafe base64（等价熵：24 字节 = 192 bit）。
    raw = os.urandom(_GEN_BYTES)
    generated = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    write_env_token(generated, data_dir)
    return generated


def selftest():
    """正反夹具（全在 tempfile 临时目录，绝不碰真 data/.env）。

    ①env 注入优先 ②env 优先不建/不改 .env ③.env 其次 ④config 旧明文迁移并返回原值
    ⑤迁移后 config 就地清空 ⑥迁移后 .env 含旧值 ⑦自动生成随机串 ⑧自动生成写 .env
    ⑨无明文残留（旧值不在 config） ⑩chmod 600（非 Windows） ⑪能红：占位符不当明文迁移
    """
    import tempfile
    import shutil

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

    dirs = []
    saved_env = os.environ.get(ENV_KEY)

    def mk():
        d = tempfile.mkdtemp(prefix="forge_secrets_")
        dirs.append(d)
        return d

    try:
        # ①② env 注入优先（verify_production V4 同款行为尺）
        d1 = mk()
        os.environ[ENV_KEY] = "envtest123"
        t1 = get_token({"token": "legacy-should-not-be-used"}, data_dir=d1)
        check("①env注入优先", t1 == "envtest123", "get_token=%s" % t1)
        check("②env优先不建.env", not os.path.exists(env_path(d1)),
              ".env存在=%s" % os.path.exists(env_path(d1)))

        # ③ .env 其次
        os.environ.pop(ENV_KEY, None)
        d2 = mk()
        write_env_token("dotenv-token-456", d2)
        t2 = get_token({}, data_dir=d2)
        check("③.env其次", t2 == "dotenv-token-456", "get_token=%s" % t2)

        # ④⑤⑥⑨ config 旧明文迁移
        d3 = mk()
        cfg3 = {"token": "legacy-secret-789"}
        t3 = get_token(cfg3, data_dir=d3)
        check("④迁移返回原值", t3 == "legacy-secret-789", "token=%s" % t3)
        check("⑤迁移后config清空", cfg3.get("token") == "", "config.token=%r" % cfg3.get("token"))
        check("⑥迁移后.env含旧值", read_env(d3).get(ENV_KEY) == "legacy-secret-789",
              ".env=%s" % read_env(d3).get(ENV_KEY))
        check("⑨无明文残留", "legacy-secret-789" not in json.dumps(cfg3),
              "config已无旧明文=%s" % ("legacy-secret-789" not in json.dumps(cfg3)))

        # ⑦⑧ 自动生成
        d4 = mk()
        t4 = get_token({}, data_dir=d4)
        check("⑦自动生成随机串", isinstance(t4, str) and len(t4) >= 20 and t4 != DEV_DEFAULT,
              "长度=%d 前8位=%s" % (len(t4), t4[:8]))
        check("⑧自动生成写.env", read_env(d4).get(ENV_KEY) == t4, ".env与返回一致=%s" % (read_env(d4).get(ENV_KEY) == t4))

        # ⑩ 权限 600（非 Windows）
        if os.name != "nt":
            mode = os.stat(env_path(d4)).st_mode & 0o777
            check("⑩.env权限600", mode == 0o600, "mode=%o" % mode)
        else:
            check("⑩Windows权限降级", True, "os.name=nt，跳过 POSIX chmod 断言")

        # ⑪ 能红：占位符不能被当明文迁移（占位符 + .env 有真值 → 返回 .env 真值）
        d5 = mk()
        write_env_token("real-from-dotenv", d5)
        cfg5 = {"token": STORE_MARKER}
        t5 = get_token(cfg5, data_dir=d5)
        check("⑪占位符不当明文迁移", t5 == "real-from-dotenv" and read_env(d5).get(ENV_KEY) == "real-from-dotenv",
              "get_token=%s .env=%s" % (t5, read_env(d5).get(ENV_KEY)))
    finally:
        # env 复位，绝不污染调用进程
        if saved_env is None:
            os.environ.pop(ENV_KEY, None)
        else:
            os.environ[ENV_KEY] = saved_env
        for d in dirs:
            shutil.rmtree(d, ignore_errors=True)

    print("core.secrets 自检（%d/%d）" % (passed, total))
    for ln in lines:
        print("  " + ln)
    if passed == total:
        print("SELFTEST_OK %d/%d" % (passed, total))
    else:
        print("SELFTEST_FAIL %d/%d" % (passed, total))
    return passed, total, lines


if __name__ == "__main__":
    import sys
    p, t, _ = selftest()
    sys.exit(0 if p == t else 1)
