# -*- coding: utf-8 -*-
"""云GPU开发工作台 · 九步向导状态机（worker E，零外部依赖）。

CCG 五要素:
  C 条件 = data/wizard_state.json 可读写；每步由服务端只读验证器独立读回
  C 目标 = 只有真实 PASS 才推进；用户自报、文件路径、fixture 均不能作为完成凭据
  G 动作 = load_state / save_state / init_state / advance / step_info / list_steps / reset
  G 判据 = PASS 才 done；FAIL/UNKNOWN 均阻断；历史无验证完成状态自动降级
  B 边界 = 只写本模块与 data/wizard_state.json；不碰 HTTP/CLI/MCP/KB/台账

advance 返回包含 ok/status/state 的结构化结果；验证器异常和缺失统一返回 UNKNOWN。
"""
import datetime
import http.client
import json
import math
import os
import re
import shutil
import subprocess
from urllib.parse import urlsplit

from core import paths

# 资产资源根与运行数据根分离；运行数据可由 FORGE_DATA_DIR 注入。
PRODUCT_ROOT = str(paths.PRODUCT_ROOT)
DATA_DIR = str(paths.resolve_data_dir())
STATE_FILE = os.path.join(DATA_DIR, "wizard_state.json")
BAK_FILE = STATE_FILE + ".bak"
VERSION = "0.0.1"
VERIFIER_VERSION = "2"

# 九步定义：WIZARD-CONTRACT §1 表格逐行照录（n, name, human, judge, adapter）
_STEP_DEFS = [
    (1, "邀请链接", "invite",
     "固定 AMD 官方 HTTPS 邀请链接 GET 200；拒绝任意主机与重定向",
     "无（本地 config）"),
    (2, "注册账号", "register",
     "AMD GetUserInfo 认证态有效且账号资料接口返回非空读回",
     "浏览器（human）"),
    (3, "填入信息", "profile",
     "GetUserInfo 的 IsProfileComplete=true（异源读回，非自报）",
     "amd_collect.py"),
    (4, "积分与活动", "learning",
     "积分余额可成功读回且为非负数（0 也是有效余额）；学习和答题由用户本人完成",
     "amd_collect.py（只读）"),
    (5, "兑换积分", "redeem",
     "GetLabVoucherExchangeRecords 出现新记录且 ExpiresAt > now（KB#395 过期券过滤）",
     "amd_redeem_prep.py + amd_collect.py"),
    (6, "SSH 预埋", False,
     "AMD SSH key API 返回的密钥类型与密钥体匹配本机预期公钥",
     "open_card.py ensure_ssh_key"),
    (7, "AI 自动开卡排队", False,
     "AMD card_status 返回 SSH 端点；严格 known_hosts 的 BatchMode SSH 只读 true 成功",
     "open_card.py open --account"),
    (8, "ComfyUI+模型部署", False,
     "ComfyUI system_stats=200、0.49.x、启动参数正确；矩阵模型文件字节/tensors/目录软链全部一致",
     "deploy.sh + probe_live.py"),
    (9, "AI 生产与作品审批", "review",
     "作品交付后，review_gate 记录用户 approved/rejected 决定，且作品回执可读回",
     "agent_spec + 工作台 API"),
]


def _now():
    """ISO8601 带时区（UTC）。"""
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def init_state():
    """按 §1 初始化 9 步：全 pending，current_step=1，version=0.0.1。纯构造，不落盘。"""
    ts = _now()
    steps = [
        {"n": n, "name": name, "status": "pending", "human": human,
         "judge": judge, "adapter": adapter, "readback": "", "evidence": "",
         "block_reason": "", "updated_at": ""}
        for (n, name, human, judge, adapter) in _STEP_DEFS
    ]
    return {
        "version": VERSION,
        "current_step": 1,
        "steps": steps,
        "accounts": [{"email": "", "account_id": "A|B|C"}],
        "points_baseline": {"A": 0, "B": 0, "C": 0},
        "created_at": ts,
        "updated_at": ts,
    }


def save_state(state):
    """原子写 data/wizard_state.json：唯一临时名 + os.replace（M2 并发安全）。"""
    if not isinstance(state, dict):
        return False
    from core import atomic
    atomic.atomic_write_json(STATE_FILE, state)
    return True


def _load_state_unlocked():
    """读状态；文件缺失/坏 JSON/结构不对 → init_state() 兜底并落盘。"""
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if (not isinstance(data, dict) or "steps" not in data
                or not isinstance(data["steps"], list) or len(data["steps"]) != 9):
            raise ValueError("bad state shape")
        # 同步职责元数据；旧版把开卡滑块标为人工、把作品审批漏掉，不能继续沿用。
        definitions = {row[0]: row for row in _STEP_DEFS}
        changed = False
        for step in data["steps"]:
            if not isinstance(step, dict):
                continue
            definition = definitions.get(step.get("n"))
            if not definition:
                continue
            n, name, human, judge, adapter = definition
            for key, value in (("name", name), ("human", human),
                               ("judge", judge), ("adapter", adapter)):
                if step.get(key) != value:
                    step[key] = value
                    changed = True
            if n == 7 and step.get("status") == "blocked":
                old_reason = str(step.get("block_reason") or "").lower()
                if "滑块" in old_reason or "captcha" in old_reason:
                    step["status"] = "pending"
                    step["block_reason"] = ""
                    data["current_step"] = min(int(data.get("current_step", 7) or 7), 7)
                    changed = True
            verification = step.get("verification")
            verified = (
                isinstance(verification, dict)
                and verification.get("status") == "PASS"
                and verification.get("verifier_version") == VERIFIER_VERSION
            )
            if step.get("status") == "done" and not verified:
                # 旧版允许任意非空文件/fixture://推进；历史 done 一律视为未验证。
                step["legacy_unverified"] = {
                    "readback": step.get("readback", ""),
                    "evidence": step.get("evidence", ""),
                    "updated_at": step.get("updated_at", ""),
                }
                step["status"] = "pending"
                step["readback"] = ""
                step["evidence"] = ""
                step["verification"] = {
                    "status": "UNKNOWN",
                    "verifier_version": VERIFIER_VERSION,
                    "checked_at": _now(),
                }
                step["block_reason"] = "历史完成记录未经过服务端真实验证，必须重新检查。"
                try:
                    data["current_step"] = min(int(data.get("current_step", n) or n), n)
                except (TypeError, ValueError):
                    data["current_step"] = n
                changed = True
        if changed:
            # 迁移前保留一次原状态备份，不覆盖已有备份。
            try:
                if os.path.isfile(STATE_FILE) and not os.path.exists(BAK_FILE):
                    shutil.copy2(STATE_FILE, BAK_FILE)
                save_state(data)
            except OSError:
                # 备份/写入失败时不伪称迁移已持久化；当前读取仍返回同步后的内存视图。
                pass
        return data
    except (OSError, ValueError, UnicodeDecodeError, KeyError, TypeError):
        fresh = init_state()
        save_state(fresh)
        return fresh


def load_state():
    """在状态文件锁内读取并执行必要迁移，避免并发迁移覆盖新状态。"""
    from core import store
    with store.json_transaction_lock(STATE_FILE):
        return _load_state_unlocked()


def _find_step(state, n):
    try:
        n = int(n)
    except (TypeError, ValueError):
        return None
    for s in state.get("steps", []):
        if isinstance(s, dict) and s.get("n") == n:
            return s
    return None


def _verification(status, reason, readback="", evidence=""):
    return {
        "status": status,
        "reason": reason,
        "readback": readback,
        "evidence": evidence,
        "verifier_version": VERIFIER_VERSION,
        "checked_at": _now(),
    }


def _unknown_verifier(_state):
    return _verification("UNKNOWN", "该步骤尚无可用的服务端独立验证器。")


def _verify_invite(_state):
    """步骤 1：仅探测固定 AMD 官方主机，不跟随重定向、不访问任意配置主机。"""
    try:
        from core import store
        invite = store.load_config().get("invite_url", "")
        parsed = urlsplit(invite if isinstance(invite, str) else "")
        if (parsed.scheme != "https" or parsed.hostname != "developer.amd.com.cn"
                or parsed.username or parsed.password
                or parsed.port not in (None, 443)):
            return _verification("UNKNOWN", "邀请链接不是受支持的 AMD 官方 HTTPS 地址。")
        target = parsed.path or "/"
        if parsed.query:
            target += "?" + parsed.query
        conn = http.client.HTTPSConnection(
            "developer.amd.com.cn", 443, timeout=8,
        )
        try:
            conn.request("GET", target, headers={
                "Accept": "text/html", "User-Agent": "CloudGPUWorkbench-HealthCheck/1",
            })
            response = conn.getresponse()
            status = int(response.status)
            response.read(512)
        finally:
            conn.close()
        if status == 200:
            return _verification("PASS", "", "AMD 官方邀请页面返回 HTTP 200", "HTTPS GET developer.amd.com.cn")
        if status in (404, 410):
            return _verification("FAIL", "AMD 官方邀请页面不存在或已失效（HTTP %d）。" % status)
        return _verification("UNKNOWN", "AMD 邀请页面暂不可确认（HTTP %d；不跟随重定向）。" % status)
    except Exception as exc:
        return _verification("UNKNOWN", "AMD 邀请链接探测失败（%s）。" % type(exc).__name__)


def _read_amd_user_info():
    """只读 GetUserInfo；不返回或持久化个人资料原文。"""
    try:
        from core import studio
        client, error = studio._amd_client({})
        if error:
            return None
        result = client._call("GET", "/api/api/User/GetUserInfo")
        if not isinstance(result, dict) or not result.get("ok"):
            return None
        data = result.get("data")
        return data if isinstance(data, (dict, list)) and data else None
    except Exception:
        return None


def _find_profile_complete(value):
    if isinstance(value, dict):
        for key in ("IsProfileComplete", "isProfileComplete", "profile_complete"):
            if isinstance(value.get(key), bool):
                return value[key]
        for child in value.values():
            found = _find_profile_complete(child)
            if found is not None:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _find_profile_complete(child)
            if found is not None:
                return found
    return None


def _verify_registration(_state):
    """步骤 2：有效的外部认证态 + 成功读取账号资料，证明账号可登录。"""
    user_info = _read_amd_user_info()
    if isinstance(user_info, (dict, list)) and user_info:
        return _verification("PASS", "", "平台认证成功，账号资料接口可读回", "AMD GetUserInfo")
    return _verification("UNKNOWN", "无法从 AMD 平台验证有效登录态；请检查用户自行配置的认证。")


def _verify_profile(_state):
    """步骤 3：通过 AMD 只读用户资料接口验证，不接受用户自报。"""
    user_info = _read_amd_user_info()
    if user_info is None:
        return _verification("UNKNOWN", "AMD 资料读取失败或授权不可用。")
    complete = _find_profile_complete(user_info)
    if complete is True:
        return _verification("PASS", "", "平台读回：资料完整", "AMD GetUserInfo")
    if complete is False:
        return _verification("FAIL", "平台读回资料尚未填写完整。", "平台读回：资料未完成", "AMD GetUserInfo")
    return _verification("UNKNOWN", "平台没有返回可验证的资料完整状态。")


def _read_expected_public_key():
    """只读取配置的公开密钥或私钥旁边的 .pub 文件；绝不读取/输出私钥内容。"""
    try:
        from core import store
        cfg = store.load_config()
    except Exception:
        return ""
    direct = cfg.get("ssh_public_key")
    if isinstance(direct, str) and direct.strip().startswith("ssh-"):
        return direct.strip()
    path = cfg.get("ssh_public_key_file")
    if not isinstance(path, str) or not path.strip():
        private_path = cfg.get("ssh_key_file")
        path = (private_path + ".pub") if isinstance(private_path, str) and private_path else ""
    if not path:
        return ""
    try:
        with open(os.path.expanduser(path), "r", encoding="utf-8") as handle:
            for line in handle:
                key = line.strip()
                if key.startswith("ssh-") and len(key.split()) >= 2:
                    return key
    except (OSError, UnicodeDecodeError):
        return ""
    return ""


def _ssh_key_identity(value):
    if not isinstance(value, str):
        return None
    parts = value.strip().split()
    if len(parts) >= 2 and parts[0].startswith("ssh-"):
        return (parts[0], parts[1])
    return None


def _collect_ssh_key_identities(value):
    found = set()
    if isinstance(value, str):
        identity = _ssh_key_identity(value)
        if identity:
            found.add(identity)
    elif isinstance(value, dict):
        for child in value.values():
            found.update(_collect_ssh_key_identities(child))
    elif isinstance(value, list):
        for child in value:
            found.update(_collect_ssh_key_identities(child))
    return found


def _verify_ssh_key(_state):
    """步骤 6：把本机预期公钥与 AMD 平台只读读回的公钥做密钥体精确比对。"""
    expected = _read_expected_public_key()
    identity = _ssh_key_identity(expected)
    if not identity:
        return _verification("UNKNOWN", "未配置可读取的预期 SSH 公钥（仅接受公钥文本或 .pub 文件）。")
    try:
        from core import studio
        client, error = studio._amd_client({})
        if error:
            return _verification("UNKNOWN", "AMD SSH 公钥读取授权不可用。")
        result = client.get_ssh_key()
    except Exception as exc:
        return _verification("UNKNOWN", "AMD SSH 公钥读取失败（%s）。" % type(exc).__name__)
    if not isinstance(result, dict) or not result.get("ok"):
        return _verification("UNKNOWN", "AMD SSH 公钥接口读取失败。")
    remote = _collect_ssh_key_identities(result.get("data", {}))
    if not remote:
        return _verification("UNKNOWN", "平台响应未包含可识别的 SSH 公钥。")
    if identity not in remote:
        return _verification("FAIL", "平台已返回 SSH 公钥，但与本机预期公钥不匹配。")
    return _verification("PASS", "", "平台已读回与本机预期密钥一致的 SSH 公钥。",
                         "AMD GET /radeon/api/profile/ssh-key")


def _verify_points(_state):
    """步骤 4：通过真实积分只读接口验证，余额 0 是合法值。"""
    try:
        from core import studio
        result = studio.op_collect_points({})
    except Exception as exc:
        return _verification("UNKNOWN", "AMD 积分读取不可用（%s）。" % type(exc).__name__)
    if not isinstance(result, dict) or not result.get("ok"):
        return _verification("UNKNOWN", "AMD 积分读取失败或授权不可用。")
    data = result.get("data") if isinstance(result.get("data"), dict) else {}
    points = data.get("points")
    if isinstance(points, str):
        try:
            points = float(points.strip())
        except ValueError:
            points = None
    if (isinstance(points, (int, float)) and not isinstance(points, bool)
            and math.isfinite(float(points)) and points >= 0):
        return _verification("PASS", "", "平台读回积分余额：%s" % points, "AMD GetCurrentUserDataSummary")
    return _verification("UNKNOWN", "平台未返回有效的非负积分余额。")


def _verify_ssh_connectivity(_state):
    """步骤 7：重新读取 AMD SSH 端点，并用严格 known_hosts 的 BatchMode SSH 执行只读 true。"""
    try:
        from core import studio, store
        client, error = studio._amd_client({})
        if error:
            return _verification("UNKNOWN", "AMD 实例状态读取授权不可用。")
        status = client.card_status()
        if not isinstance(status, dict) or not status.get("ok"):
            return _verification("UNKNOWN", "AMD 实例状态暂不可读取。")
        endpoint = client.parse_ssh_endpoint(status.get("data") or {})
        if not isinstance(endpoint, dict):
            return _verification("UNKNOWN", "AMD 平台尚未返回 SSH 端点。")
        host = endpoint.get("host")
        user = endpoint.get("user") or "root"
        try:
            port = int(endpoint.get("port") or 22)
        except (TypeError, ValueError):
            return _verification("UNKNOWN", "AMD 平台返回的 SSH 端口无效。")
        if (not isinstance(host, str) or not host.strip()
                or any(ch.isspace() for ch in host)
                or not isinstance(user, str) or not user
                or any(ch.isspace() for ch in user)
                or not (1 <= port <= 65535)):
            return _verification("UNKNOWN", "AMD 平台返回的 SSH 端点格式无效。")
        cfg = store.load_config()
        deployment = studio._state().get("deployment") or {}
        key_file = cfg.get("ssh_key_file") or deployment.get("key_file_path")
        if not isinstance(key_file, str) or not os.path.isfile(os.path.expanduser(key_file)):
            return _verification("UNKNOWN", "未配置可用的 SSH 私钥文件。")
        ssh = shutil.which("ssh")
        if not ssh:
            return _verification("UNKNOWN", "当前系统未安装 OpenSSH 客户端。")
        command = [
            ssh,
            "-T",
            "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=yes",
            "-o", "IdentitiesOnly=yes",
            "-o", "PasswordAuthentication=no",
            "-o", "KbdInteractiveAuthentication=no",
            "-o", "ConnectTimeout=8",
            "-o", "ServerAliveInterval=5",
            "-o", "ServerAliveCountMax=1",
            "-i", os.path.expanduser(key_file),
            "-p", str(port),
            "%s@%s" % (user, host),
            "true",
        ]
        result = subprocess.run(command, capture_output=True, text=True, timeout=15)
        if result.returncode == 0:
            return _verification("PASS", "", "已通过严格主机密钥校验并完成 SSH 只读连通验证。",
                                 "AMD card_status + OpenSSH BatchMode/StrictHostKeyChecking")
        detail = ((result.stderr or "") + "\n" + (result.stdout or "")).lower()
        if ("remote host identification has changed" in detail
                or "host key verification failed" in detail and "offending" in detail):
            return _verification("FAIL", "SSH 主机密钥与本机信任记录冲突，已拒绝连接。")
        if "permission denied" in detail:
            return _verification("FAIL", "SSH 服务可达，但当前密钥未获登录授权。")
        return _verification("UNKNOWN", "SSH 连接尚未通过；主机密钥、网络或实例状态需要检查。")
    except subprocess.TimeoutExpired:
        return _verification("UNKNOWN", "SSH 只读连通探测超时。")
    except Exception as exc:
        return _verification("UNKNOWN", "SSH 只读连通探测不可用（%s）。" % type(exc).__name__)


def _verify_comfy_deployment(_state):
    """步骤 8：经严格 SSH 信任执行远端只读探针，核 ComfyUI 与已验证矩阵模型。"""
    try:
        from core import studio, store
        cfg = store.load_config()
        studio_state = studio._state()
        selection = studio_state.get("model_selection") or {}
        deployment = studio_state.get("deployment") or {}
        gpu_id = selection.get("gpu_id") or selection.get("card_key")
        precision_tier = selection.get("precision_tier")
        if selection.get("verified") is not True or not gpu_id or not precision_tier:
            return _verification("UNKNOWN", "尚未选择已验证的 GPU × 精细度矩阵项。")
        from core import matrix_provider
        selected = matrix_provider.select(gpu_id, precision_tier)
        if not selected.get("ok"):
            return _verification("UNKNOWN", selected.get("error") or "外部模型矩阵 Provider 不可用。")
        matrix = selected.get("template") or {}
        if (not isinstance(matrix, dict) or matrix.get("verified") is not True
                or matrix_provider.template_hash(matrix) != selection.get("template_hash")):
            return _verification("UNKNOWN", "当前 Provider 模板与已保存选择不一致；需要重新选择。")
        if deployment.get("status") != "DEPLOYED":
            return _verification("UNKNOWN", "尚无已记录成功的 ComfyUI 部署目标。")
        comfy_dir = deployment.get("remote_dir")
        if (not isinstance(comfy_dir, str) or not comfy_dir.startswith("/")
                or any(ch in comfy_dir for ch in ("\\n", "\\r", "\\x00"))
                or any(part == ".." for part in comfy_dir.split("/"))):
            return _verification("UNKNOWN", "已记录的远端 ComfyUI 根目录无效。")
        key_file = cfg.get("ssh_key_file") or deployment.get("key_file_path")
        if not isinstance(key_file, str) or not os.path.isfile(os.path.expanduser(key_file)):
            return _verification("UNKNOWN", "未配置可用的 SSH 私钥文件。")
        ssh = shutil.which("ssh")
        if not ssh:
            return _verification("UNKNOWN", "当前系统未安装 OpenSSH 客户端。")
        try:
            comfy_port = int(cfg.get("comfy_port") or 8188)
        except (TypeError, ValueError):
            return _verification("UNKNOWN", "ComfyUI 端口配置无效。")
        if not (1 <= comfy_port <= 65535):
            return _verification("UNKNOWN", "ComfyUI 端口配置无效。")

        chains = matrix.get("chains") or {}
        required_chains = matrix.get("required_chains") or []
        if (not isinstance(chains, dict) or not isinstance(required_chains, list)
                or not required_chains or any(not isinstance(name, str) or not name for name in required_chains)):
            return _verification("UNKNOWN", "外部矩阵模板未提供可验证的 required_chains。")
        models = []
        for chain_name in required_chains:
            chain = chains.get(chain_name)
            if not isinstance(chain, dict) or chain.get("verified") is not True:
                return _verification("UNKNOWN", "模型矩阵缺少已验证链路：%s。" % chain_name)
            entries = chain.get("models")
            if not isinstance(entries, list) or not entries:
                return _verification("UNKNOWN", "模型矩阵链路缺少必需模型清单：%s。" % chain_name)
            for item in entries:
                if not isinstance(item, dict):
                    return _verification("UNKNOWN", "模型矩阵包含无效模型条目。")
                rel = item.get("file")
                kind = item.get("type")
                normalized = os.path.normpath(rel) if isinstance(rel, str) else ""
                if (not normalized or os.path.isabs(normalized)
                        or normalized == ".." or normalized.startswith(".." + os.sep)
                        or kind not in (matrix.get("symlink_map") or {})):
                    return _verification("UNKNOWN", "模型矩阵包含不安全的模型路径。")
                models.append({
                    "type": kind,
                    "file": normalized.replace(os.sep, "/"),
                    "bytes": item.get("bytes"),
                    "tensors": item.get("tensors"),
                })
        if not models:
            return _verification("UNKNOWN", "模型矩阵没有可验证的必需模型。")

        pool_dir = cfg.get("model_pool_dir") or (matrix.get("overlay_rule") or {}).get("model_pool_dir")
        if (not isinstance(pool_dir, str) or not pool_dir.startswith("/")
                or any(ch in pool_dir for ch in ("\n", "\r", "\x00"))
                or any(part == ".." for part in pool_dir.split("/"))):
            return _verification("UNKNOWN", "未配置有效的远端模型池目录。")
        runtime = matrix.get("runtime") or {}
        if not isinstance(runtime, dict):
            return _verification("UNKNOWN", "外部矩阵模板 runtime 配置无效。")
        required_cmdline_flags = runtime.get("required_cmdline_flags") or []
        version_prefixes = runtime.get("comfyui_version_prefixes") or []
        if (not isinstance(required_cmdline_flags, list) or not isinstance(version_prefixes, list)
                or any(not isinstance(value, str) for value in required_cmdline_flags + version_prefixes)):
            return _verification("UNKNOWN", "外部矩阵模板 runtime 约束格式无效。")
        remote_python = cfg.get("remote_python") or runtime.get("python") or "/usr/bin/python3"
        if (not isinstance(remote_python, str)
                or not re.fullmatch(r"/[A-Za-z0-9_./-]+", remote_python)
                or any(part == ".." for part in remote_python.split("/"))):
            return _verification("UNKNOWN", "远端 Python 解释器路径无效。")

        client, error = studio._amd_client({})
        if error:
            return _verification("UNKNOWN", "AMD 实例状态读取授权不可用。")
        status = client.card_status()
        if not isinstance(status, dict) or not status.get("ok"):
            return _verification("UNKNOWN", "AMD 实例状态暂不可读取。")
        endpoint = client.parse_ssh_endpoint(status.get("data") or {})
        if not isinstance(endpoint, dict):
            return _verification("UNKNOWN", "AMD 平台尚未返回 SSH 端点。")
        host = endpoint.get("host")
        user = endpoint.get("user") or "root"
        try:
            port = int(endpoint.get("port") or 22)
        except (TypeError, ValueError):
            return _verification("UNKNOWN", "AMD 平台返回的 SSH 端口无效。")
        if (not isinstance(host, str) or not host.strip()
                or any(ch.isspace() for ch in host)
                or not isinstance(user, str) or not user
                or any(ch.isspace() for ch in user)
                or not (1 <= port <= 65535)):
            return _verification("UNKNOWN", "AMD 平台返回的 SSH 端点格式无效。")
        try:
            deployed_port = int(deployment.get("port"))
        except (TypeError, ValueError):
            return _verification("UNKNOWN", "已记录部署没有有效端口。")
        if (deployment.get("host") != host or deployed_port != port
                or deployment.get("user", "root") != user):
            return _verification("UNKNOWN", "当前 AMD 实例端点与已记录部署目标不一致；必须重新部署。")

        spec = {
            "models": models,
            "model_pool_dir": pool_dir,
            "comfy_dir": comfy_dir,
            "comfy_port": comfy_port,
            "required_cmdline_flags": required_cmdline_flags,
            "comfyui_version_prefixes": version_prefixes,
        }
        payload = json.dumps(spec, ensure_ascii=False)
        remote_script = (
            "import json, os, sys, urllib.request\n"
            "SPEC = json.loads(%r)\n" % payload
        )
        remote_script += """def emit(status, reason, version="", checked=0):
    print(json.dumps({
        "status": status, "reason": reason,
        "comfyui_version": version, "models_checked": checked,
    }, ensure_ascii=False))
    raise SystemExit(0)

try:
    url = "http://127.0.0.1:%d/system_stats" % SPEC["comfy_port"]
    with urllib.request.urlopen(url, timeout=8) as response:
        if response.getcode() != 200:
            emit("UNKNOWN", "ComfyUI system_stats 未返回 HTTP 200")
        stats = json.loads(response.read().decode("utf-8"))
    system = stats.get("system") if isinstance(stats, dict) else None
    if not isinstance(system, dict):
        emit("UNKNOWN", "system_stats 缺少 system 对象")
    cmdline = system.get("cmdline")
    if not isinstance(cmdline, str):
        emit("UNKNOWN", "system_stats 未返回可验证的启动参数")
    for flag in SPEC.get("required_cmdline_flags", []):
        if flag not in cmdline:
            emit("FAIL", "ComfyUI 缺少矩阵要求的启动参数：" + flag)
    version = system.get("comfyui_version")
    if not isinstance(version, str):
        emit("UNKNOWN", "system_stats 未返回 ComfyUI 版本")
    prefixes = SPEC.get("comfyui_version_prefixes", [])
    if prefixes and not any(version.startswith(prefix) for prefix in prefixes):
        emit("FAIL", "ComfyUI 版本不符合外部矩阵 Provider 的运行时约束", version)
    extra_paths = os.path.join(SPEC["comfy_dir"], "extra_model_paths.yaml")
    if not os.path.isfile(extra_paths):
        emit("FAIL", "extra_model_paths.yaml 缺失", version)
    import yaml
    with open(extra_paths, "r", encoding="utf-8") as handle:
        extra_config = yaml.safe_load(handle)
    modelcache = extra_config.get("modelcache") if isinstance(extra_config, dict) else None
    if (not isinstance(modelcache, dict)
            or os.path.realpath(str(modelcache.get("base_path") or "")) !=
               os.path.realpath(SPEC["model_pool_dir"])
            or modelcache.get("is_default") is not True):
        emit("FAIL", "extra_model_paths.yaml 未正确指向默认模型池", version)
    from safetensors import safe_open
    for model in SPEC["models"]:
        source = os.path.join(SPEC["model_pool_dir"], model["file"])
        pool_type_dir = os.path.join(SPEC["model_pool_dir"], model["type"])
        comfy_type_dir = os.path.join(SPEC["comfy_dir"], "models", model["type"])
        if not os.path.isfile(source):
            emit("FAIL", "模型文件缺失：" + model["file"], version)
        expected_bytes = model.get("bytes")
        if expected_bytes is not None and os.path.getsize(source) != int(expected_bytes):
            emit("FAIL", "模型文件字节数不匹配：" + model["file"], version)
        if (not os.path.islink(comfy_type_dir)
                or os.path.realpath(comfy_type_dir) != os.path.realpath(pool_type_dir)):
            emit("FAIL", "模型目录软链缺失或目标不匹配：" + model["type"], version)
        linked_file = os.path.join(comfy_type_dir, os.path.basename(model["file"]))
        if (not os.path.isfile(linked_file)
                or os.path.realpath(linked_file) != os.path.realpath(source)):
            emit("FAIL", "ComfyUI 模型文件软链缺失或断链：" + model["file"], version)
        expected_tensors = model.get("tensors")
        if expected_tensors is not None:
            with safe_open(source, framework="pt", device="cpu") as handle:
                tensor_count = len(handle.keys())
            if tensor_count != int(expected_tensors):
                emit("FAIL", "模型 tensors 数不匹配：" + model["file"], version)
    emit("PASS", "", version, len(SPEC["models"]))
except ImportError:
    emit("UNKNOWN", "远端 YAML/safetensors 验证运行库不可用")
except Exception as exc:
    emit("UNKNOWN", "远端只读探针异常：" + type(exc).__name__)
"""
        command = [
            ssh,
            "-T",
            "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=yes",
            "-o", "IdentitiesOnly=yes",
            "-o", "PasswordAuthentication=no",
            "-o", "KbdInteractiveAuthentication=no",
            "-o", "ConnectTimeout=8",
            "-o", "ServerAliveInterval=5",
            "-o", "ServerAliveCountMax=1",
            "-i", os.path.expanduser(key_file),
            "-p", str(port),
            "%s@%s" % (user, host),
            remote_python, "-",
        ]
        result = subprocess.run(
            command, input=remote_script, capture_output=True, text=True, timeout=120,
        )
        if result.returncode != 0:
            return _verification("UNKNOWN", "SSH 远端模型验证进程未正常结束。")
        lines = (result.stdout or "").strip().splitlines()
        if not lines:
            return _verification("UNKNOWN", "远端模型验证没有返回结构化结果。")
        try:
            report = json.loads(lines[-1])
        except ValueError:
            return _verification("UNKNOWN", "远端模型验证返回格式无效。")
        status = report.get("status")
        if status not in ("PASS", "FAIL", "UNKNOWN"):
            return _verification("UNKNOWN", "远端模型验证状态无效。")
        reason = str(report.get("reason") or "")
        version = str(report.get("comfyui_version") or "")
        checked = report.get("models_checked", 0)
        if status == "PASS":
            return _verification(
                "PASS", "",
                "ComfyUI %s 就绪，已核验 %s 个必需模型文件、软链、字节数及可用 tensors 数。"
                % (version, checked),
                "AMD platform adapter SSH strict-host probe + ComfyUI system_stats + external MatrixProvider template",
            )
        return _verification(status, reason or "ComfyUI/模型部署未通过独立读回。")
    except subprocess.TimeoutExpired:
        return _verification("UNKNOWN", "ComfyUI 与模型只读验证超时。")
    except Exception as exc:
        return _verification("UNKNOWN", "ComfyUI 与模型只读验证不可用（%s）。" % type(exc).__name__)


def _verify_review(_state):
    """步骤 9：只读检查审核回执与交付文件；不接受前端传入的审核结果。"""
    try:
        from core import studio
        state = studio._state()
    except Exception as exc:
        return _verification("UNKNOWN", "作品审核状态不可读取（%s）。" % type(exc).__name__)
    items = state.get("items", []) if isinstance(state, dict) else []
    reviewed = [
        item for item in items
        if isinstance(item, dict)
        and item.get("stage") in ("approved", "rejected")
        and item.get("reviewed_at")
    ]
    if not reviewed:
        return _verification("UNKNOWN", "尚无可读回的人工审核决定。")
    for item in reviewed:
        path = item.get("path")
        if not isinstance(path, str) or not path or not os.path.isfile(path):
            return _verification("FAIL", "审核记录存在，但作品回执文件缺失。")
        try:
            if os.path.getsize(path) <= 0:
                return _verification("FAIL", "审核记录存在，但作品回执文件为空。")
        except OSError:
            return _verification("FAIL", "审核记录存在，但作品回执文件无法读取。")
    return _verification(
        "PASS", "",
        "已读回 %d 条人工审核决定，作品文件均存在且非空。" % len(reviewed),
        "studio_state.json + delivered files",
    )


# 每个步骤必须显式注册验证器；未注册步骤默认 UNKNOWN，绝不接受通用文件证据。
VERIFIERS = {
    1: _verify_invite,
    2: _verify_registration,
    3: _verify_profile,
    4: _verify_points,
    6: _verify_ssh_key,
    7: _verify_ssh_connectivity,
    8: _verify_comfy_deployment,
    9: _verify_review,
}


def advance(n):
    """仅运行服务端步骤验证器；验证、判定和持久化作为一个跨进程事务。"""
    from core import store
    with store.json_transaction_lock(STATE_FILE):
        return _advance_unlocked(n)


def _advance_unlocked(n):
    state = _load_state_unlocked()
    step = _find_step(state, n)
    if step is None:
        return {"ok": False, "status": "FAIL", "step": n,
                "reason": "no_such_step", "state": state}

    ni = int(n)
    current = state.get("current_step", 1)
    if ni != current:
        return {"ok": False, "status": "FAIL", "step": ni,
                "reason": "只能验证当前步骤（当前步骤：%s）。" % current,
                "state": state}

    verifier = VERIFIERS.get(ni, _unknown_verifier)
    try:
        result = verifier(state)
    except Exception as exc:
        result = _verification("UNKNOWN", "验证器异常（%s）。" % type(exc).__name__)
    if not isinstance(result, dict) or result.get("status") not in ("PASS", "FAIL", "UNKNOWN"):
        result = _verification("UNKNOWN", "验证器返回格式无效。")

    status = result["status"]
    checked = _verification(
        status,
        str(result.get("reason") or ""),
        str(result.get("readback") or ""),
        str(result.get("evidence") or ""),
    )
    step["verification"] = checked
    step["updated_at"] = checked["checked_at"]
    step["readback"] = checked["readback"]
    step["evidence"] = checked["evidence"]
    step["block_reason"] = checked["reason"]

    if status == "PASS":
        step["status"] = "done"
        state["current_step"] = min(ni + 1, len(state["steps"]))
        state["updated_at"] = _now()
        save_state(state)
        return {"ok": True, "status": "PASS", "step": ni,
                "current_step": state["current_step"], "state": state}

    step["status"] = "blocked"
    state["current_step"] = ni
    state["updated_at"] = _now()
    save_state(state)
    return {"ok": False, "status": status, "step": ni,
            "reason": checked["reason"], "current_step": ni, "state": state}


def step_info(n):
    """返回第 n 步详情 dict；无此步返回 None。"""
    return _find_step(load_state(), n)


def list_steps():
    """返回 9 步列表。"""
    return load_state()["steps"]


def reset():
    """跨进程串行重置：备份和新状态写入处于同一文件事务内。"""
    from core import store
    with store.json_transaction_lock(STATE_FILE):
        fresh = init_state()
        if os.path.isfile(STATE_FILE):
            try:
                shutil.copy2(STATE_FILE, BAK_FILE)
            except OSError:
                pass  # 备份失败不阻断重置，但正常路径下 .bak 必留
        save_state(fresh)
        return fresh
