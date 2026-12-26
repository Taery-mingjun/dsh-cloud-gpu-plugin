# -*- coding: utf-8 -*-
"""云GPU开发工作台 · adapter 层（对接既有 7900 资产，不重实现）。

真源：WIZARD-CONTRACT.md §1（九步状态机）/ §6（adapter 层）；CONTRACT.md §3（config.pc_root）。
导出：ADAPTERS（注册表）· probe_adapter(name) · list_adapters()。零外部依赖，UTF-8。

设计纪律：
  1. adapter 只做「编排调用 + 读回判据」的登记，不复制 amd_*/open_card/deploy 的脚本逻辑。
  2. 路径参数化：{pc_root} 从 config.json 读（默认 .，由 autoconfig 自动探测），本地副本从
     work/7900_pack/ 推导，不把创造者绝对路径写死进逻辑判定。
  3. probe 只读：py 用 ast.parse（不执行被测脚本）、sh 用 bash -n（只查语法）、config/json 只读、
     api_route/ui 只读源码。绝不执行开卡/答题/兑换/部署/登录等副作用命令。
  4. 异源不可达报 unknown，不假报 ready（能力缺失判据）：path 是 Windows 绝对路径且当前非
     win32（PC 端 Windows 路径在 Termux 不可达）→ status=unknown，即使本地副本语法探针绿也只作为
     旁证写进 detail，不替 PC 端假报 ready；本地路径项按探针结果判 ready/missing。

资产路径（仅作定位提示，状态由只读 probe 现测，不写死）：
  - PC <PC_ROOT>\\open_card.py —— 跨设备不可达时保持 UNKNOWN；本地副本 work/7900_pack/open_card.py
    （客户填自己的 PC 目录；默认 pc_root=. 由 autoconfig 自动探测）
  - work/7900_pack/scripts/amd_collect.py —— 积分、活动等只读数据采集
  - work/7900_pack/scripts/amd_redeem_prep.py —— 兑换信息准备；不代替用户确认
  - work/7900_pack/scripts/deploy.sh / probe_live.py —— 部署与只读探测
"""

import ast
import json
import os
import re
import subprocess
import sys

# ---- config 风格路径常量（默认值可覆盖，不写死进逻辑）----
DEFAULT_PC_ROOT = "."                       # config.json 的 pc_root 缺省值（autoconfig 自动探测）
_FORGE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # work/forge
_PACK_ROOT = os.path.normpath(os.path.join(_FORGE_ROOT, os.pardir, "7900_pack"))  # work/7900_pack
_SCRIPTS = os.path.join(_PACK_ROOT, "scripts")                             # work/7900_pack/scripts
_CONFIG_PATH = os.path.join(_FORGE_ROOT, "data", "config.json")
_API_SOURCE = os.path.join(_FORGE_ROOT, "core", "api.py")
_WIZARD_UI = os.path.join(_FORGE_ROOT, "web", "wizard.html")


def _load_config():
    """只读 config.json；损坏/缺失时回退默认，不抛异常到调用方。"""
    try:
        with open(_CONFIG_PATH, encoding="utf-8") as fh:
            cfg = json.load(fh)
        return cfg if isinstance(cfg, dict) else {}
    except Exception:
        return {}


def _pc_root(cfg=None):
    cfg = cfg if cfg is not None else _load_config()
    return cfg.get("pc_root") or DEFAULT_PC_ROOT


def _is_windows_abs(path):
    """形如 X:\\somewhere\\x.py 的 Windows 绝对路径（X 为任意盘符）。"""
    return bool(re.match(r"^[A-Za-z]:[\\/]", path or ""))


def _pc_reachable(cfg=None):
    """L3 修复：旧版仅凭 os.name=='nt' 判可达，不探真实 pc_root。

    新的可达判据（行为尺，不假报）：在 Windows 上且配置里的 pc_root 指向
    真实存在的目录 → 可达；其余（含 pc_root='.' 未配置、目录不存在）→ 不可达。
    """
    if os.name != "nt":
        return False
    cfg = cfg if cfg is not None else _load_config()
    root = _pc_root(cfg)
    return bool(root) and os.path.isdir(root)


def _resolve(template, cfg=None):
    """把 {pc_root}/{pack_scripts}/{forge_root} 占位符替换成现测根。"""
    cfg = cfg if cfg is not None else _load_config()
    return (template.replace("{pc_root}", _pc_root(cfg))
                    .replace("{pack_scripts}", _SCRIPTS)
                    .replace("{forge_root}", _FORGE_ROOT))


# ---- 只读探针实现（无一执行被测脚本的副作用动作）----
def _probe_py(paths):
    """ast.parse 语法探针：只读源码、不执行、不写 pyc。全绿→(True,读数)。"""
    readbacks = []
    for p in paths:
        if not os.path.isfile(p):
            return False, "缺文件: %s" % p
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                src = fh.read()
            ast.parse(src, filename=p)
        except SyntaxError as exc:
            return False, "语法错: %s (%s)" % (os.path.basename(p), exc.msg)
        except Exception as exc:
            return False, "读失败: %s (%s)" % (os.path.basename(p), str(exc)[:80])
        readbacks.append("%s:%dB/语法OK" % (os.path.basename(p), len(src.encode("utf-8"))))
    return True, " | ".join(readbacks)


def _probe_sh(paths):
    """bash -n 语法探针：只查语法，不执行部署/下载。超时 8s。"""
    readbacks = []
    for p in paths:
        if not os.path.isfile(p):
            return False, "缺文件: %s" % p
        try:
            proc = subprocess.run(["bash", "-n", p], capture_output=True, text=True, timeout=8)
        except subprocess.TimeoutExpired:
            return False, "bash -n 超时(8s): %s" % os.path.basename(p)
        except Exception as exc:
            return False, "bash -n 失败: %s (%s)" % (os.path.basename(p), str(exc)[:80])
        if proc.returncode != 0:
            return False, "bash -n 红: %s %s" % (os.path.basename(p), (proc.stderr or "")[:120])
        readbacks.append("%s:%dB/语法OK" % (os.path.basename(p), os.path.getsize(p)))
    return True, " | ".join(readbacks)


def _probe_config():
    cfg = _load_config()
    if not cfg:
        return False, "config.json 缺失或不可解析: %s" % _CONFIG_PATH
    url = str(cfg.get("invite_url", ""))
    # 预填发布者邀请链接（invite=gmoprpbmtlud）：客户通过它注册即可；可改成自己的邀请码。
    # 合法 http(s) URL 即过，不强制校验具体码值（发布者真码/客户自填码都放行）。
    if not url.startswith(("http://", "https://")) or len(url) <= 12:
        return False, "invite_url 非合法 http(s) URL: %s" % url[:80]
    tag = "含发布者邀请码" if "invite=gmoprpbmtlud" in url else ("含 invite= 参数" if "invite=" in url else "注册链接(未带 invite= 参数)")
    return True, "config.json 可解析; invite_url %s (pc_root=%s)" % (tag, _pc_root(cfg))


def _probe_api_route():
    if not os.path.isfile(_API_SOURCE):
        return False, "缺文件: %s" % _API_SOURCE
    with open(_API_SOURCE, encoding="utf-8", errors="replace") as fh:
        src = fh.read()
    if "agent_spec" not in src or "h_agent_spec" not in src:
        return False, "api.py 无 /api/agent_spec 路由"
    return True, "core/api.py 含 /api/agent_spec 路由与 h_agent_spec handler"


def _probe_ui():
    if os.path.isfile(_WIZARD_UI):
        return True, "web/wizard.html 在位（浏览器引导入口）"
    return False, "缺少 web/wizard.html（浏览器引导入口不可用）"


# ---- ADAPTERS 注册表（覆盖 §1 九步 + probe_live 行为尺）----
# 每项字段：name/step/path/probe/judge/human/status（+ detail 现测读数）。
# 内部键以 _ 开头：_kind 探针类型、_local 本地副本（相对 _PACK_ROOT）。
# path 定位遵循任务第 3 点：open_card.py 属 PC <PC_ROOT>（客户自填）；amd_*/deploy/probe_live 属本地 scripts/。
ADAPTERS = {
    "invite_config": {
        "name": "invite_config", "step": 1,
        "path": "{forge_root}/data/config.json",
        "probe": "python -c \"import json;c=json.load(open('data/config.json',encoding='utf-8'));assert c['invite_url'].startswith(('http://','https://'))\"",
        "judge": "config.invite_url 已预填发布者邀请链接（invite=gmoprpbmtlud），客户通过它注册即可；可改成自己的邀请码（合法 http(s) URL 且能打开；GET 200 或客户确认已打开）",
        "human": False, "status": "unknown", "detail": "",
        "_kind": "config", "_local": [],
    },
    "account_register": {
        "name": "account_register", "step": 2,
        "path": "{forge_root}/web/wizard.html",
        "probe": "read-only: os.path.isfile(web/wizard.html) —— 无副作用（浏览器引导能力）",
        "judge": "客户提供账号邮箱写入 wizard_state.accounts[].email；后续 login 判据通过",
        "human": "register", "status": "unknown", "detail": "",
        "_kind": "ui", "_local": [],
    },
    "amd_collect": {
        "name": "amd_collect", "step": 3,
        "path": "{pack_scripts}/amd_collect.py",
        "probe": "python -c \"import ast;ast.parse(open('<path>',encoding='utf-8').read())\" —— 只读语法探针，不执行采集",
        "judge": "GetUserInfo.IsProfileComplete=true（amd_collect 异源读回，非自报）",
        "human": "profile", "status": "unknown", "detail": "",
        "_kind": "py", "_local": ["scripts/amd_collect.py"],
    },
    "amd_collect_points": {
        "name": "amd_collect_points", "step": 4,
        "path": "{pack_scripts}/amd_cdp_approve.py + amd_course_click.py + amd_collect.py",
        "probe": "ast.parse(amd_cdp_approve.py, amd_course_click.py, amd_collect.py) —— 只读语法探针，不执行脚本",
        "judge": "内部脚本按其自身结果记录积分变化；积分余额读取成功与否由 collect_points 数据契约独立判定",
        "human": "captcha", "status": "unknown", "detail": "",
        "_kind": "py", "_local": ["scripts/amd_cdp_approve.py", "scripts/amd_course_click.py", "scripts/amd_collect.py"],
    },
    "amd_redeem_prep": {
        "name": "amd_redeem_prep", "step": 5,
        "path": "{pack_scripts}/amd_redeem_prep.py + amd_collect.py",
        "probe": "ast.parse(amd_redeem_prep.py, amd_collect.py) —— 只读语法探针，不打开兑换页不点滑块",
        "judge": "GetLabVoucherExchangeRecords 出现新记录且 ExpiresAt>now（过期券过滤）",
        "human": "captcha", "status": "unknown", "detail": "",
        "_kind": "py", "_local": ["scripts/amd_redeem_prep.py", "scripts/amd_collect.py"],
    },
    "open_card_ssh": {
        "name": "open_card_ssh", "step": 6,
        "path": "{pc_root}\\open_card.py ensure_ssh_key",
        "probe": "ast.parse(open_card.py 本地副本) —— 只读语法探针，不注册公钥不连平台；PC 端异源不假报 ready",
        "judge": "GET /radeon/api/profile/ssh-key 返回含预期公钥（幂等集合比对）",
        "human": False, "status": "unknown", "detail": "",
        "_kind": "py", "_local": ["open_card.py"],
    },
    "open_card": {
        "name": "open_card", "step": 7,
        "path": "{pc_root}\\open_card.py open --account",
        "probe": "ast.parse(open_card.py 本地副本) —— 只读语法探针，绝不执行 open/notice/stop；PC 端异源不假报 ready",
        "judge": "card_info.txt 的 SSH= 端点出现且 probe_live.py 真连 SSH_OK",
        "human": "captcha", "status": "unknown", "detail": "",
        "_kind": "py", "_local": ["open_card.py"],
    },
    "deploy": {
        "name": "deploy", "step": 8,
        "path": "{pack_scripts}/deploy.sh",
        "probe": "bash -n deploy.sh —— 只查语法，不部署不下载不重启 ComfyUI",
        "judge": "probe_live.py: comfy 8188 /system_stats=200 + 关键模型文件在位",
        "human": False, "status": "unknown", "detail": "",
        "_kind": "sh", "_local": ["scripts/deploy.sh"],
    },
    "probe_live": {
        "name": "probe_live", "step": 8,
        "path": "{pack_scripts}/probe_live.py",
        "probe": "ast.parse(probe_live.py) —— 只读语法探针，不真连卡（真连属验收动作，非装配探针）",
        "judge": "三把行为尺：SSH 真连 SSH_OK / comfy 8188 /system_stats=200 / 近180min 产出",
        "human": False, "status": "unknown", "detail": "",
        "_kind": "py", "_local": ["scripts/probe_live.py"],
    },
    "produce_agent_spec": {
        "name": "produce_agent_spec", "step": 9,
        "path": "{forge_root}/core/api.py (GET /api/agent_spec)",
        "probe": "read-only: 读 core/api.py 源码确认 /api/agent_spec 路由注册",
        "judge": "生产任务写入 inbox 且工作台 API /api/ledger 有回执",
        "human": False, "status": "unknown", "detail": "",
        "_kind": "api", "_local": [],
    },
}


def probe_adapter(name):
    """只读探测单个 adapter，更新其 status 并返回该 adapter 的浅拷贝（含现测 detail）。

    status:
      ready   —— 本地 path 探针绿
      missing —— 本地 path 明确不存在（非异源）
      unknown —— path 是 PC Windows 绝对路径且当前异源不可达（不假报 ready）；
                 本地副本语法探针结果作为旁证写进 detail。
    副作用：零。不执行任何开卡/答题/兑换/部署/登录命令。
    """
    a = ADAPTERS.get(name)
    if a is None:
        return {"name": name, "status": "unknown", "detail": "未注册的 adapter: %s" % name}
    cfg = _load_config()
    kind = a.get("_kind")
    pc_path = _resolve(a["path"], cfg)
    # 「异源恒 UNKNOWN」(MECHANISMS-CONTRACT §0)：PC 端步骤（step 6/7 等）的目标脚本
    # 位于客户自己的 PC 上。只要当前不在 Windows（_pc_reachable()=False），无论 pc_root
    # 是 Windows 绝对路径还是参数化后的 ".", 都不能拿本地副本语法绿去假报 PC 端 ready。
    # 旧写法 `cross_host = _is_windows_abs(pc_path) and not _pc_reachable()` 在 pc_root="."
    # 时被绕过 → 步骤 6/7 假变 ready（审查员 m11788 坐实）。
    _pc_target = a.get("_kind") in ("py", "sh") and a.get("step") in (6, 7)
    cross_host = (not _pc_reachable()) and (_is_windows_abs(pc_path) or _pc_target)

    probe_fn = {"py": _probe_py, "sh": _probe_sh}.get(kind)
    ok = False
    rb = ""
    if kind in ("py", "sh"):
        local_paths = [os.path.normpath(os.path.join(_PACK_ROOT, rel)) for rel in a.get("_local", [])]
        if not local_paths:
            ok, rb = False, "未登记本地副本（无法只读验证）"
        elif all(os.path.isfile(p) for p in local_paths):
            ok, rb = probe_fn(local_paths)
        elif cross_host:
            ok, rb = False, "异源不可达且本地副本缺失: %s" % pc_path
        else:
            ok, rb = False, "路径不存在: %s" % ", ".join(local_paths)
    elif kind == "config":
        ok, rb = _probe_config()
    elif kind == "api":
        ok, rb = _probe_api_route()
    elif kind == "ui":
        ok, rb = _probe_ui()
    else:
        ok, rb = False, "未知探针类型: %s" % kind

    if cross_host:
        a["status"] = "unknown"
        a["detail"] = "PC 端 %s 异源不可达（不假报 ready）；本地副本探针%s: %s" % (
            pc_path, "绿" if ok else "红", rb)
    elif ok:
        a["status"] = "ready"
        a["detail"] = rb
    else:
        a["status"] = "missing"
        a["detail"] = rb

    out = dict(a)
    out["path_resolved"] = pc_path
    return out


def list_adapters(probe=True):
    """返回全部 adapter 及当前 status，供 handlers.adapter.list 调用。

    probe=True（默认）先对每项跑一次只读探针，保证贴出的 status 是现测值而非陈旧快照。
    """
    rows = []
    for name in ADAPTERS:
        rows.append(probe_adapter(name) if probe else dict(ADAPTERS[name]))
    return rows


if __name__ == "__main__":
    for row in list_adapters():
        print("%-20s step=%s status=%-7s human=%-8s %s" % (
            row["name"], row["step"], row["status"], str(row["human"]), row["detail"]))
