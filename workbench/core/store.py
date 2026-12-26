# -*- coding: utf-8 -*-
"""云GPU开发工作台 数据层（worker A）。

职责：纯函数式读 data/*.json 与 data/flywheel.jsonl；文件不存在或坏 JSON 时
返回空结构不崩；UTF-8 显式编码；所有路径相对产品根 work/forge 解析
（PRODUCT_ROOT = 本文件上级的上级），不写死创造者绝对路径。

暴露给 worker C 的 flywheel.py 的接口（consume/store 参数即本模块）：
    load_experience() -> list[dict]      # 用于校验 eb_ref 是否存在
    load_flywheel_events() -> list[dict] # 读历史复利事件（jsonl）
    append_flywheel(event: dict) -> None # 落账一条事件到 flywheel.jsonl
"""
import json
import os

from core import paths

# 程序资源根与运行数据根由统一路径解析器提供；测试仍可覆盖 DATA_DIR。
PRODUCT_ROOT = str(paths.PRODUCT_ROOT)
DATA_DIR = str(paths.resolve_data_dir())

# 契约 §3 的默认配置：文件缺失时按此兜底，易变值（端口/token）仍从文件读
# token 零明文：默认不再写死开发串，真实值由 core.secrets.get_token() 从环境变量/.env 取。
DEFAULT_CONFIG = {
    "port": 8199,
    "token": "<stored-in-env>",
    "invite_url": "https://developer.amd.com.cn/register",
    "pc_root": ".",
    "card_dir": "./instances",
    "wb_bind": "127.0.0.1:8199",
    "review_base_url": "http://127.0.0.1:18201",
    # 默认不暴露：非回环监听必须显式置 true（docs/architecture/security-boundary.md）
    "allow_public_bind": False,
    "version": "0.0.1",
}


def _path(name):
    """把文件名解析为 DATA_DIR 下的绝对路径。"""
    return os.path.join(DATA_DIR, name)


def _read_json(name, default):
    """读 data/<name>；不存在 / 坏 JSON / 非预期类型 → 返回 default 的副本。"""
    try:
        with open(_path(name), "r", encoding="utf-8") as fh:
            value = json.load(fh)
    except (OSError, ValueError, UnicodeDecodeError):
        # 文件不存在、坏 JSON、编码问题一律兜底，不让服务崩
        return _clone(default)
    if type(value) is not type(default):
        return _clone(default)
    return value


def _clone(value):
    """浅层结构化拷贝（默认结构都是 JSON 可序列化的 list/dict）。"""
    if isinstance(value, (list, dict)):
        return json.loads(json.dumps(value, ensure_ascii=False))
    return value


def _write_json(name, value):
    """原子写 data/<name>：唯一临时名 + os.replace（M2 并发安全）。"""
    from core import atomic
    atomic.atomic_write_json(_path(name), value)


# ---------- 五类内置数据（worker C/D 落文件，A 只读） ----------

def load_experience():
    """读本机已授权落盘的 EB 经验卡数组；无服务端授权数据时兜底 []。

    私有机制数据不随包分发（明文/密文均不进发行包，见
    docs/private-data-architecture.md）；状态语义见 experience_status()。
    """
    return _read_json("experience.json", [])


def experience_status():
    """NOT_CONFIGURED when no server-authorized experience data is present."""
    if not os.path.isfile(_path("experience.json")):
        return {"ok": False, "status": "NOT_CONFIGURED",
                "error": "private experience data is not configured on this device",
                "count": 0}
    rows = load_experience()
    return {"ok": True, "status": "READY" if rows else "EMPTY", "count": len(rows)}


def load_recipes():
    """读配方数组；兜底 []。"""
    return _read_json("recipes.json", [])


def load_workflows():
    """读工作流数组；兜底 []。"""
    return _read_json("workflows.json", [])


def load_config():
    """读配置并与默认值合并；文件缺失/坏 JSON 时返回默认配置。"""
    stored = _read_json("config.json", {})
    merged = dict(DEFAULT_CONFIG)
    if isinstance(stored, dict):
        merged.update(stored)
    return merged


def save_config_partial(updates):
    """部分更新 config：并发调用串行化，避免不同调用互相覆盖。"""
    if not isinstance(updates, dict):
        return False, []
    from core import atomic
    updated = list(updates)
    atomic.atomic_write_json_locked(
        _path("config.json"),
        load_config,
        lambda current: current.update(updates),
    )
    return True, updated


# ---------- 复利事件（flywheel.jsonl，worker C 写，A 提供低层读写） ----------

def load_flywheel_events():
    """逐行读 flywheel.jsonl；坏行跳过；文件不存在返回 []。"""
    events = []
    try:
        with open(_path("flywheel.jsonl"), "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    events.append(obj)
    except (OSError, UnicodeDecodeError):
        return []
    return events


def append_flywheel(event):
    """跨线程/进程追加一条复利事件（JSONL 一行）。"""
    if not isinstance(event, dict):
        return False
    from core import atomic
    atomic.append_text_locked(
        _path("flywheel.jsonl"), json.dumps(event, ensure_ascii=False) + "\n"
    )
    return True


# 兼容别名（供 worker C 以不同命名调用）
get_flywheel_events = load_flywheel_events


# ---------- 项目 / 批次（worker A 自有的运行时状态） ----------



def json_transaction_lock(name):
    """持有 JSON 文件的进程锁，供复杂读-改-写业务流程使用。"""
    from contextlib import contextmanager
    from core import atomic

    @contextmanager
    def locked():
        with atomic._LOCK:
            with atomic._process_lock(_path(name)):
                yield

    return locked()


def mutate_json(name, default, mutator):
    """跨线程/进程保护的 JSON 读-改-写事务，返回 mutator 的结果。"""
    from core import atomic
    outcome = {}

    def loader():
        return _read_json(name, default)

    def apply(value):
        outcome["result"] = mutator(value)

    atomic.atomic_write_json_locked(_path(name), loader, apply)
    return outcome.get("result")


def load_projects():
    """读项目数组；兜底 []。契约未给 projects.json，属 A 运行时状态。"""
    return _read_json("projects.json", [])


def save_projects(projects):
    """整体写回项目数组。"""
    _write_json("projects.json", projects)


def load_batches():
    """读批次数组；兜底 []。"""
    return _read_json("batches.json", [])


def save_batches(batches):
    """整体写回批次数组。"""
    _write_json("batches.json", batches)


# ---------- 查询辅助 ----------

def search_experience(query):
    """在 title/symptom/root_cause/probe/fix/tags 中做不区分大小写的子串匹配。"""
    q = (query or "").strip().lower()
    if not q:
        return load_experience()
    hits = []
    for card in load_experience():
        if not isinstance(card, dict):
            continue
        haystack = " ".join(
            str(card.get(k, "")) for k in ("title", "symptom", "root_cause", "probe", "fix")
        )
        tags = card.get("tags", [])
        if isinstance(tags, list):
            haystack += " " + " ".join(str(t) for t in tags)
        if q in haystack.lower():
            hits.append(card)
    return hits


def get_workflow(workflow_id):
    """按 id 精确取一个工作流；找不到返回 None。"""
    for wf in load_workflows():
        if isinstance(wf, dict) and str(wf.get("id", "")) == str(workflow_id):
            return wf
    return None
