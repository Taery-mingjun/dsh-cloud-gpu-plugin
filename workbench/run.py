#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""云GPU开发工作台 一键启动器（零外部依赖，仅用 Python 标准库）。

用法：python run.py
流程：查 Python 版本 → 读 data/config.json → 查端口占用 → 导入 app.py 的启动入口
      → 打印中文访问地址与 token 提示 → 把控制权交给 app.py。

退出码：0=正常退出(Ctrl+C)  2=Python 版本不足  3=配置缺失/损坏
        4=端口被占用  5=app.py 缺失或无启动入口  6=服务启动异常
"""
import os
import sys
import json
import socket

SCRIPT_ROOT = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_ROOT not in sys.path:
    sys.path.insert(0, SCRIPT_ROOT)

from core import paths


def resolve_runtime_paths(path_provider=paths):
    """Resolve immutable app resources separately from writable per-user data."""
    root = str(path_provider.PRODUCT_ROOT)
    data_dir = str(path_provider.resolve_data_dir())
    return root, data_dir, os.path.join(data_dir, "config.json")


ROOT, DATA_DIR, CONFIG_PATH = resolve_runtime_paths()
MIN_PY = (3, 10)

# --daemon：由 core.launcher.spawn_detached 以脱离会话方式拉起。
# 该模式下 stdout/stderr 重定向到 data/daemon.log，任何展示型 print（尤其 token）
# 都会落盘泄密，因此全部走 display() 静默。退出码约定不变。
DAEMON = "--daemon" in sys.argv[1:]


def display(*args, **kwargs):
    """用户可见输出；daemon 模式一律静默。诊断信息仍由 die() 写 stderr（日志）。"""
    if DAEMON:
        return
    print(*args, **kwargs)


def die(code, title, *lines):
    """打印统一格式的中文错误并以指定退出码退出。"""
    print("\n[启动失败] " + title, file=sys.stderr)
    for line in lines:
        print("  " + str(line), file=sys.stderr)
    print("", file=sys.stderr)
    sys.exit(code)


def check_python():
    if sys.version_info < MIN_PY:
        die(2, "Python 版本不足",
            "当前版本：%s" % sys.version.split()[0],
            "要求版本：Python %d.%d 及以上" % MIN_PY,
            "请升级 Python 后重试。")


def load_config():
    if not os.path.isfile(CONFIG_PATH):
        die(3, "找不到配置文件",
            "期望路径：%s" % CONFIG_PATH,
            "请确认 data/config.json 存在（可复制 config.template.json 改名）。")
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg = json.load(f)
    except json.JSONDecodeError as e:
        die(3, "配置文件格式错误（不是合法 JSON）",
            "文件：%s" % CONFIG_PATH,
            "错误：%s" % e,
            "请用文本编辑器检查引号、逗号是否完整。")
    except Exception as e:
        die(3, "读取配置文件失败", "错误：%s" % e)

    if not isinstance(cfg, dict):
        die(3, "配置文件顶层必须是 JSON 对象", "实际类型：%s" % type(cfg).__name__)

    port = cfg.get("port")
    if not isinstance(port, int) or not (1 <= port <= 65535):
        die(3, "配置项 port 非法", "当前值：%r（须为 1-65535 的整数）" % port)

    # token 零明文：从 .env/环境变量取真实值，config.json 只留占位符。
    # 用 secrets 取真值（四级优先），不要求 config 里有明文——占位符是合法状态。
    sys.path.insert(0, ROOT) if ROOT not in sys.path else None
    from core import secrets as forge_secrets
    token = forge_secrets.get_token(cfg, data_dir=DATA_DIR)
    if not isinstance(token, str) or not token.strip():
        die(3, "口令不可用",
            "环境变量 FORGE_TOKEN、data/.env 与 config 都拿不到有效口令。")
    return cfg, port, token


def check_port(port, host):
    """兜底确认端口无 listener；有 listener 返回 False，否则 True。

    与 autoconfig.DefaultProbe.port_free 同口径用 connect_ex：Windows 的
    SO_REUSEADDR 允许重复 bind 已 LISTEN 端口（bind 假绿），connect_ex 才可靠。
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.3)
    try:
        return s.connect_ex((host, port)) != 0
    finally:
        s.close()


def bind_host(cfg, port):
    """从 wb_bind 解析监听主机，缺省 127.0.0.1。"""
    wb = cfg.get("wb_bind", "")
    if isinstance(wb, str) and ":" in wb:
        host = wb.rsplit(":", 1)[0]
        return host or "127.0.0.1"
    return "127.0.0.1"


def find_entry(app_mod):
    """按约定探测 app.py 的启动入口：main / start / run / serve，返回可调用对象。"""
    for name in ("main", "start", "run", "serve"):
        fn = getattr(app_mod, name, None)
        if callable(fn):
            return fn
    return None


def call_entry(fn, cfg, port, token):
    """兼容不同签名的启动入口：先试带参，TypeError 再退回无参。"""
    # 环境变量兜底：app.py 若自行读配置，也能拿到端口与配置路径。
    os.environ.setdefault("FORGE_PORT", str(port))
    os.environ.setdefault("FORGE_CONFIG", CONFIG_PATH)
    tries = (
        lambda: fn(port=port, config=cfg),
        lambda: fn(port=port),
        lambda: fn(config=cfg),
        lambda: fn(),
    )
    last_type_error = None
    for invoke in tries:
        try:
            return invoke()
        except TypeError as e:
            last_type_error = e
            continue
    # 走到这里说明每次都因参数签名 TypeError 失败（不是服务内部抛的）。
    if last_type_error is not None:
        raise last_type_error
    return None


def main():
    check_python()

    # ---- 零配置第一步（PRODUCT-CONTRACT §2）：客户不用改任何配置文件 ----
    # 自动生成专属口令、自动避让被占端口、自动探测目录；幂等（第二次无变化）。
    # 客户看不到这步的技术细节，只看到下面打印的大白话结果。
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    # token 零明文第一步：把 data/.env 加载到 os.environ（不覆盖已有环境变量）。
    # 这样环境变量 FORGE_TOKEN 优先，.env 次之；autoconfig 再补迁移/生成。
    try:
        from core import secrets as forge_secrets
        forge_secrets.load_env_to_os(DATA_DIR)
    except Exception:
        pass  # .env 不存在/损坏时静默跳过，autoconfig 会重建
    try:
        from core import autoconfig as AC
        ac = AC.ensure_config(CONFIG_PATH)
    except Exception as e:
        die(3, "自动配置失败",
            "错误：%s" % e,
            "配置文件：%s" % CONFIG_PATH)
    if ac.get("changed"):
        display("[为你自动准备好]")
        for note in ac.get("notes", []):
            display("  · " + note)
        display("")

    cfg, port, token = load_config()
    host = bind_host(cfg, port)

    if host not in ("127.0.0.1", "localhost", "::1", "0.0.0.0", ""):
        display_host = host
    else:
        display_host = "127.0.0.1"
    if host not in ("127.0.0.1", "localhost", "::1", ""):
        if cfg.get("allow_public_bind") is not True or os.environ.get("FORGE_CONFIRM_PUBLIC_BIND") != "I_UNDERSTAND_PUBLIC_EXPOSURE":
            die(3, "非回环监听需要双重显式确认",
                "当前监听地址 %s 可能对局域网或公网开放。" % host,
                "先配置反向代理、HTTPS、强认证和防火墙，再设置 allow_public_bind=true 与环境变量 FORGE_CONFIRM_PUBLIC_BIND=I_UNDERSTAND_PUBLIC_EXPOSURE。")
        display("[安全警告] 已启用非回环监听；请确认反向代理、HTTPS、强认证和防火墙均已配置。")

    # ensure_config 已自动避让端口；这里兜底再查一次（异常情况下才报）
    if not check_port(port, host):
        die(4, "端口仍被占用",
            "自动避让后监听地址：%s:%d" % (host, port),
            "这种情况很少见，请把本窗口提示发给技术支持。")

    try:
        import app as app_mod
    except ImportError as e:
        die(5, "无法导入 app.py（等待 worker A 提供）",
            "错误：%s" % e,
            "请确认 app.py 位于本目录且可被 Python 导入。")

    entry = find_entry(app_mod)
    if entry is None:
        die(5, "app.py 没有可用的启动入口（等待 worker A 提供）",
            "约定：app.py 应暴露 main() / start() / run() / serve() 之一。")

    # token 只在前台展示；daemon 模式这条 print 必须屏蔽，否则口令落日志。
    display("=" * 56)
    display("云GPU开发工作台 v%s 正在启动……" % cfg.get("version", "0.0.1"))
    display("访问地址： http://%s:%d" % (display_host, port))
    display("写操作口令 token： %s" % token)
    display("提示：新建/修改等操作需在请求头带 X-Forge-Token:<上面的口令>")
    display("关闭服务：在本窗口按 Ctrl + C")
    display("=" * 56)
    if not DAEMON:
        sys.stdout.flush()

    try:
        rc = call_entry(entry, cfg, port, token)
    except KeyboardInterrupt:
        display("\n已停止。")
        sys.exit(0)
    except Exception as e:
        die(6, "服务启动异常", "错误：%s: %s" % (type(e).__name__, e))
    # L1 修复：app.main 的返回码（2=绑定失败/3=非回环拒绝）必须透传给进程，
    # 旧版丢弃返回值 → 启动失败仍 exit 0，守护进程/计划任务误判"服务正常"。
    if isinstance(rc, int) and rc != 0:
        sys.exit(rc)


if __name__ == "__main__":
    main()
