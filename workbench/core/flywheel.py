#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""云GPU开发工作台 · 复利引擎 flywheel.py（worker C）。

纯标准库、零外部依赖、UTF-8。导出：
  - consume(store, event) -> (ok: bool, event_id: str, rates: dict)
  - compute_rates(store) -> dict
  - selftest() -> (passed: int, total: int, lines: list[str])

契约真源：CONTRACT.md §4（复利事件契约与三率计算）。
"""
import os
import re
import json
import uuid
import tempfile
import shutil

_HERE = os.path.dirname(os.path.abspath(__file__))
_PRODUCT_ROOT = os.path.dirname(_HERE)   # work/forge/
_EB_RE = re.compile(r"^EB-\d{3}$")


# ---------- store 适配层（不硬依赖 worker A 的 store.py 形态） ----------
def _normalize_store(store):
    """Use the shared store module when callers omit an explicit store adapter."""
    if store is not None:
        return store
    from core import store as default_store
    return default_store


def _pick(store, names, default=None):
    """从 dict / 对象取第一个存在的属性或键。"""
    for n in names:
        if isinstance(store, dict) and n in store:
            return store[n]
        if hasattr(store, n):
            return getattr(store, n)
    return default


def _load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _data_dir(store):
    d = _pick(store, ("data_dir", "data_path"))
    if d:
        return str(d)
    # 优先复用 worker A store 模块的 DATA_DIR（唯一账本落点）
    dd = _pick(store, ("DATA_DIR",))
    if dd:
        return str(dd)
    return os.path.join(_PRODUCT_ROOT, "data")


def _flywheel_path(store):
    p = _pick(store, ("flywheel_path", "flywheel_file", "ledger_path"))
    if p:
        return str(p)
    return os.path.join(_data_dir(store), "flywheel.jsonl")


def _get_experience(store):
    """取经验卡列表，兼容多种 store 形态；最后回退直读 data/experience.json。"""
    # 优先调用 worker A store 模块暴露的原语（单一真源）
    for m in ("load_experience", "get_experience", "experience_all"):
        fn = getattr(store, m, None) if store is not None else None
        if callable(fn):
            try:
                r = fn()
                if isinstance(r, (list, tuple)):
                    return list(r)
            except Exception:
                pass
    exp = _pick(store, ("experience", "experiences", "exp"))
    if exp is not None:
        if callable(exp):
            try:
                exp = exp()
            except Exception:
                exp = None
        if isinstance(exp, (list, tuple)):
            return list(exp)
    data = _pick(store, ("data",))
    if isinstance(data, dict):
        e = data.get("experience")
        if isinstance(e, (list, tuple)):
            return list(e)
    fn = getattr(store, "load", None) if store is not None else None
    if callable(fn):
        try:
            r = fn("experience")
            if isinstance(r, (list, tuple)):
                return list(r)
        except Exception:
            pass
    r = _load_json(os.path.join(_data_dir(store), "experience.json"))
    return r if isinstance(r, list) else []


def _experience_ids(store):
    ids = set()
    for c in _get_experience(store):
        if isinstance(c, dict) and isinstance(c.get("id"), str):
            ids.add(c["id"])
    return ids


def _read_events(store):
    """从 append-only 账本读全部事件记录；优先复用 store 模块原语。"""
    for m in ("load_flywheel_events", "get_flywheel_events"):
        fn = getattr(store, m, None) if store is not None else None
        if callable(fn):
            try:
                r = fn()
                if isinstance(r, (list, tuple)):
                    return [e for e in r if isinstance(e, dict)]
            except Exception:
                pass
    path = _flywheel_path(store)
    out = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict):
                        out.append(obj)
                except Exception:
                    continue  # 坏行跳过，不污染统计
    except FileNotFoundError:
        pass
    return out


# ---------- 校验 ----------
def _validate(event, ids):
    if not isinstance(event, dict):
        return False, "event_not_object"
    if event.get("event") != "consume":
        return False, "event_not_consume"
    eb = event.get("eb_ref")
    if not isinstance(eb, str) or not _EB_RE.match(eb):
        return False, "eb_ref_missing_or_bad_format"
    if eb not in ids:
        return False, "eb_ref_dangling"
    if not isinstance(event.get("recall_hit"), bool):
        return False, "recall_hit_not_bool"
    if event.get("changed_decision") is True:
        b, a = event.get("decision_before"), event.get("decision_after")
        if (not isinstance(b, str) or not b.strip() or
                not isinstance(a, str) or not a.strip() or b == a):
            return False, "changed_decision_needs_distinct_nonempty"
    ev = event.get("evidence")
    if not isinstance(ev, str) or not ev.strip():
        return False, "evidence_empty"
    return True, "ok"


# ---------- 三率 ----------
def _better(treatment, control):
    """adj_mean 越大越好（动作/质量分）；缺值或不可比判 False。"""
    if isinstance(treatment, bool) or isinstance(control, bool):
        return False
    if not isinstance(treatment, (int, float)) or not isinstance(control, (int, float)):
        return False
    return treatment > control


def _ratio(num, den):
    if den == 0:
        return "UNMEASURED"
    return round(float(num) / float(den), 4)


def compute_rates(store):
    """按 CONTRACT §4 计算 R1/R2/R3；分母 0 或空库报 UNMEASURED（反假绿）。"""
    store = _normalize_store(store)
    exp = _get_experience(store)
    detail = {}
    if not exp:
        detail["reason"] = "no_experience"
        return {"R1": "UNMEASURED", "R2": "UNMEASURED",
                "R3": "UNMEASURED", "detail": detail}

    ids = _experience_ids(store)
    events = [e for e in _read_events(store) if e.get("event") == "consume"]
    n_consume = len(events)
    n_hit = sum(1 for e in events if e.get("recall_hit") is True)
    n_ab = 0
    n_ab_win = 0
    for e in events:
        ab = e.get("ab")
        if not isinstance(ab, dict):
            continue
        c, t = ab.get("control"), ab.get("treatment")
        if not isinstance(c, dict) or not isinstance(t, dict):
            continue
        n_ab += 1
        if e.get("eb_ref") in ids and _better(t.get("adj_mean"), c.get("adj_mean")):
            n_ab_win += 1

    detail["reason"] = "ok"
    detail["n_consume"] = n_consume
    detail["n_recall_hit"] = n_hit
    detail["n_with_ab"] = n_ab
    detail["n_ab_win"] = n_ab_win
    return {
        "R1": _ratio(n_hit, n_consume),
        "R2": _ratio(sum(1 for e in events
                         if e.get("recall_hit") is True and e.get("changed_decision") is True),
                     n_hit),
        "R3": _ratio(n_ab_win, n_ab),
        "detail": detail,
    }


# ---------- consume ----------
def consume(store, event):
    """校验 event；通过则 append 到 flywheel.jsonl 并返回最新三率。"""
    store = _normalize_store(store)
    ids = _experience_ids(store)
    ok, reason = _validate(event, ids)
    if not ok:
        return False, "", {"R1": "UNMEASURED", "R2": "UNMEASURED",
                           "R3": "UNMEASURED", "detail": {"reason": reason, "rejected": True}}
    record = dict(event)
    record.setdefault("feedback_to", "flywheel.jsonl")
    record["event_id"] = "evt_" + uuid.uuid4().hex[:16]
    # 优先复用 worker A store 的 append_flywheel，保证与读取同一账本
    app = getattr(store, "append_flywheel", None) if store is not None else None
    if callable(app):
        appended = app(record)
        if appended is False:
            return False, "", {
                "R1": "UNMEASURED", "R2": "UNMEASURED", "R3": "UNMEASURED",
                "detail": {"reason": "append_rejected", "rejected": True},
            }
    else:
        path = _flywheel_path(store)
        parent = os.path.dirname(path)
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        from core import atomic
        atomic.append_text_locked(path, json.dumps(record, ensure_ascii=False) + "\n")
    return True, record["event_id"], compute_rates(store)


# ---------- selftest ----------
def selftest():
    """≥4 条正反夹具，供 worker D 的 selftest.py 调用。返回 (passed, total, lines)。"""
    lines = []
    passed = 0
    total = 0

    def check(name, cond):
        nonlocal passed, total
        total += 1
        if cond:
            passed += 1
            lines.append("PASS %s" % name)
        else:
            lines.append("FAIL %s" % name)

    tmp = tempfile.mkdtemp(prefix="forge_flywheel_selftest_")
    try:
        exp = [{"id": "EB-001", "probe": "x"}, {"id": "EB-002", "probe": "y"}]
        path = os.path.join(tmp, "flywheel.jsonl")
        good_store = {"root": tmp, "flywheel_path": path, "experience": exp}
        empty_store = {"root": tmp, "flywheel_path": os.path.join(tmp, "empty.jsonl"),
                       "experience": []}

        base = {
            "event": "consume", "agent": "lead", "ts": "2026-12-21T10:00:00+08:00",
            "session_id": "selftest", "eb_ref": "EB-001", "kb_ref": "",
            "context": "fixture", "recall_hit": True,
            "ab": {"control": {"recipe_fp": "a", "elapsed_s": 10, "adj_mean": 3.0},
                   "treatment": {"recipe_fp": "b", "elapsed_s": 8, "adj_mean": 7.0}},
            "changed_decision": False, "decision_before": "", "decision_after": "",
            "evidence": "fixture://readback", "feedback_to": "flywheel.jsonl",
        }

        # 1) 缺 eb_ref 判红
        e1 = dict(base); e1.pop("eb_ref")
        check("missing_eb_ref_rejected", consume(good_store, e1)[0] is False)

        # 2) 悬空 eb_ref 判红
        e2 = dict(base); e2["eb_ref"] = "EB-999"
        check("dangling_eb_ref_rejected", consume(good_store, e2)[0] is False)

        # 3) changed_decision=true 但 before==after 判红
        e3 = dict(base); e3.update(changed_decision=True, decision_before="X", decision_after="X")
        check("changed_decision_equal_rejected", consume(good_store, e3)[0] is False)

        # 4) evidence 空判红
        e4 = dict(base); e4["evidence"] = ""
        check("empty_evidence_rejected", consume(good_store, e4)[0] is False)

        # 5) 正常 consume 落账成功
        ok5, eid5, rates5 = consume(good_store, base)
        wrote = os.path.isfile(path) and len(
            open(path, encoding="utf-8").read().strip().splitlines()) >= 1
        check("valid_consume_appended", ok5 is True and bool(eid5) and wrote)

        # 6) 正常 changed_decision 改变判绿
        e6 = dict(base); e6.update(changed_decision=True, decision_before="old", decision_after="new")
        check("valid_changed_decision_ok", consume(good_store, e6)[0] is True)

        # 7) 空库三率 UNMEASURED + no_experience（反假绿）
        rates7 = compute_rates(empty_store)
        check("empty_library_unmeasured",
              rates7["R1"] == "UNMEASURED" and rates7["R2"] == "UNMEASURED"
              and rates7["R3"] == "UNMEASURED"
              and rates7["detail"].get("reason") == "no_experience")

        # 8) 有账本后三率为数值（R1/R3 应可测）
        rates8 = compute_rates(good_store)
        check("rates_numeric_after_consume",
              isinstance(rates8["R1"], float) and isinstance(rates8["R3"], float)
              and rates8["detail"]["reason"] == "ok")

        # 9) worker A store 模块形态：复用其原语，单一账本
        class _StoreModule(object):
            def __init__(self):
                self._exp = [{"id": "EB-001", "probe": "x"}]
                self._events = []

            def load_experience(self):
                return list(self._exp)

            def load_flywheel_events(self):
                return list(self._events)

            def append_flywheel(self, ev):
                self._events.append(dict(ev))
                return True

        modstore = _StoreModule()
        ok9, eid9, rates9 = consume(modstore, base)
        check("store_module_primitive_reuse",
              ok9 is True and len(modstore._events) == 1
              and modstore._events[0]["event_id"] == eid9
              and rates9["detail"]["n_consume"] == 1
              and rates9["R1"] == 1.0)

        # 10) store 明确拒绝写入时，不得返回成功（防止假阳性）
        class _RejectingStore(_StoreModule):
            def append_flywheel(self, ev):
                return False

        rejecting_store = _RejectingStore()
        ok10, eid10, rates10 = consume(rejecting_store, base)
        check("append_rejection_never_reports_success",
              ok10 is False and eid10 == ""
              and rates10["detail"].get("reason") == "append_rejected"
              and rejecting_store._events == [])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    return passed, total, lines


if __name__ == "__main__":
    p, t, ls = selftest()
    for ln in ls:
        print(ln)
    print("FLYWHEEL_SELFTEST %d/%d" % (p, t))
