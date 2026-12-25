#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""云GPU开发工作台 · AI 自主排障 doctor.py（forge-doctor）。

症状 → EB 卡召回 → 可跑探针 → 修法 → 失败处置，五段齐。
纯标准库、零外部依赖、UTF-8。只召回 data/experience.json 中的排障经验卡；产品通用方法另存 data/methodology.json，不污染症状召回。

公开 API（MECHANISMS-CONTRACT §3 签名固定）：
  recall(symptom, experience, topk=3) -> list[dict]
      [{id,title,score,probe,fix,root_cause,tags}]，BM25（含长度归一化）打分。
  diagnose(symptom, store=None) -> dict
      {ok, symptom, hits, probe_runnable, detail}；无命中不编造。
  run_probe(hit, mock=False) -> dict
      {ok, code, detail}；默认静态可跑性检查，mock=True 沙箱模拟（不 spawn 进程）。
  selftest() -> (passed, total, lines)

判据锚（KB#1478 / KB#1475）：
  - 机制在 ≠ 可召回：命中卡必须带 probe 原文 + fix 原文 + root_cause/tags 失败处置。
  - 打分用真 BM25（分母 b*|D|/avgdl 做长度归一化），短精确经验不因正文长短被挤出 topK；
    绝不用「布尔命中累加 + IDF」那套长文档偏置写法（KB#1475 病根）。
  - 能红能绿：坏夹具（probe 指向不存在脚本）ok=False，好夹具（python -c "print(1)"）ok=True。
  - 无命中明确 detail="无匹配 EB 卡，需新卡"，不编造。
"""
import math
import os
import re
import json

_HERE = os.path.dirname(os.path.abspath(__file__))
_PRODUCT_ROOT = os.path.dirname(_HERE)   # work/forge/
_EXPERIENCE_PATH = os.path.join(_PRODUCT_ROOT, "data", "experience.json")

_ASCII_RE = re.compile(r"[a-z0-9]+")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")
# 形如 scripts/probe_live.py 或 ./foo.sh 的脚本引用，用于静态可跑性检查
_SCRIPT_RE = re.compile(
    r"(?<![\w])((?:[A-Za-z0-9_.-]+[/\\])*[A-Za-z0-9_.-]+\.(?:py|sh|js|mjs|bash))"
)
_SELF_CONTAINED_RE = re.compile(r"python3?\s+-c\b")
_PRINT_RE = re.compile(r"print\s*\(")

# BM25 参数：k1 控词频饱和，b 控长度归一化强度（0=不归一化，1=完全归一化）。
# b=0.65 让短精确卡占优但不抹掉长卡的多词命中（KB#1475 参数扫描取饱和拐点的做法）。
_K1 = 1.6
_B = 0.65

# 命中闸（KB#1478 硬闸 · 参谋闸缺口⑥）：BM25 对任何输入都给分，无关文字也有噪声分；
# 必须「绝对下限 AND 相对优势」双闸才判真命中，否则客户无关症状被误导到无关卡。
# 阈值取自现测分数分布（异源验收尺 + 8 卡完整 symptom + 客户真实短句）：
#   绝对闸：噪声 top∈[0, 5.33]，真命中 top∈[27.59, 134.66] → 10.0 落在 gap 内。
#   相对闸：噪声 dom∈[1.00, 1.26]，真命中「客户短句」dom∈[2.21, 2.79]、
#           「完整 symptom 原文」dom∈[2.26, 2.76] → gap=1.26→2.21，取中点偏下 1.7。
#   校准必须用客户真实短句（原文 dom 偏高，只对原文校准会误拒短句）；
#   相对闸是第二道保险，绝对闸先拦噪声；双闸 AND 缺一不可。
_MIN_ABS_SCORE = 10.0
_MIN_DOMINANCE = 1.7

_HIT_KEYS = ("id", "title", "score", "probe", "fix", "root_cause", "tags")


# ---------- 分词：ASCII 词 + CJK 单字/二元词组 ----------
def _tokenize(text):
    """ASCII 按 [a-z0-9]+，CJK 按单字 + 相邻双字（bigram）；query/doc 同一把尺。"""
    text = (text or "").lower()
    out = []
    for m in _ASCII_RE.finditer(text):
        out.append(m.group(0))
    for run in _CJK_RUN_RE.findall(text):
        for i, ch in enumerate(run):
            out.append(ch)
            if i + 1 < len(run):
                out.append(run[i:i + 2])
    return out


def _card_text(card):
    """把一张 EB 卡的可检索字段拼成单一文本。tags 重复一次以强化精确关键词。"""
    parts = []
    for key in ("title", "symptom", "root_cause", "probe", "fix"):
        v = card.get(key, "")
        if isinstance(v, str):
            parts.append(v)
    tags = card.get("tags", [])
    if isinstance(tags, (list, tuple)):
        tag_str = " ".join(str(t) for t in tags)
    elif isinstance(tags, str):
        tag_str = tags
    else:
        tag_str = ""
    if tag_str:
        parts.append(tag_str)
        parts.append(tag_str)   # 标签是人工精确关键词，权重 x2
    return " ".join(parts)


# ---------- recall：BM25 + 长度归一化 ----------
def recall(symptom, experience, topk=3):
    """按 BM25 给 EB 卡打分，返回 topk 命中（probe/fix 原文透传）。

    score = Σ IDF(q) * f(q,D)*(k1+1) / (f(q,D) + k1*(1-b + b*|D|/avgdl))
    分母的长度归一化项保证短卡不因正文短而得分低（反 KB#1475 长文档偏置）。
    """
    if not isinstance(experience, (list, tuple)):
        experience = []
    cards = [c for c in experience if isinstance(c, dict)]
    q_tokens = list(dict.fromkeys(_tokenize(symptom)))   # 去重，防重复计分
    if not cards or not q_tokens:
        return []

    doc_tokens = [_tokenize(_card_text(c)) for c in cards]
    n_docs = len(cards)
    avgdl = max(1.0, sum(len(d) for d in doc_tokens) / float(n_docs))

    df = {}
    for d in doc_tokens:
        for t in set(d):
            df[t] = df.get(t, 0) + 1

    scored = []
    for idx, card in enumerate(cards):
        d = doc_tokens[idx]
        dl = len(d)
        tf = {}
        for t in d:
            tf[t] = tf.get(t, 0) + 1
        score = 0.0
        for q in q_tokens:
            f = tf.get(q, 0)
            if f == 0:
                continue
            n_q = df.get(q, 0)
            idf = math.log(1.0 + (n_docs - n_q + 0.5) / (n_q + 0.5))
            denom = f + _K1 * (1.0 - _B + _B * dl / avgdl)
            score += idf * (f * (_K1 + 1.0)) / denom
        if score <= 0.0:
            continue                      # 零命中不进结果（反假阳性）
        tags = card.get("tags", [])
        if not isinstance(tags, (list, tuple)):
            tags = []
        scored.append({
            "id": str(card.get("id", "")),
            "title": str(card.get("title", "")),
            "score": round(score, 6),
            "probe": str(card.get("probe", "") or ""),
            "fix": str(card.get("fix", "") or ""),
            "root_cause": str(card.get("root_cause", "") or ""),
            "tags": list(tags),
        })

    scored.sort(key=lambda r: (-r["score"], r["id"]))
    try:
        topk = max(0, int(topk))
    except (TypeError, ValueError):
        topk = 3
    return scored[:topk]


# ---------- store 适配：默认读 experience.json，兼容多种注入形态 ----------
def is_confident_hit(hits):
    """命中闸：top 绝对分 AND top/mean 相对优势双闸；两闸都过才算真命中。

    纯函数，便于独立夹具验证能红能绿；score 为 0/空 hits 一律红。
    """
    if not hits:
        return False, "no_hits"
    top = float(hits[0].get("score", 0) or 0)
    if top < _MIN_ABS_SCORE:
        return False, "below_absolute_floor(%.3f<%.1f)" % (top, _MIN_ABS_SCORE)
    mean = sum(float(h.get("score", 0) or 0) for h in hits) / len(hits)
    if mean <= 0:
        return False, "zero_mean"
    dom = top / mean
    if dom < _MIN_DOMINANCE:
        return False, "below_dominance(%.2f<%.1f)" % (dom, _MIN_DOMINANCE)
    return True, "confident(top=%.3f dom=%.2f)" % (top, dom)


def _experience_from_store(store):
    if store is None:
        try:
            with open(_EXPERIENCE_PATH, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, list) else []
        except (OSError, ValueError, UnicodeDecodeError):
            return []
    if isinstance(store, (list, tuple)):
        return list(store)
    for m in ("load_experience", "get_experience", "experience_all"):
        fn = getattr(store, m, None)
        if callable(fn):
            try:
                r = fn()
                if isinstance(r, (list, tuple)):
                    return list(r)
            except Exception:
                pass
    if isinstance(store, dict):
        for key in ("experience", "experiences", "exp"):
            if isinstance(store.get(key), (list, tuple)):
                return list(store[key])
    exp = getattr(store, "experience", None)
    if callable(exp):
        try:
            exp = exp()
        except Exception:
            exp = None
    if isinstance(exp, (list, tuple)):
        return list(exp)
    return []


# ---------- diagnose：五段齐 ----------
def diagnose(symptom, store=None):
    """症状 → 召回 → 探针可跑性 → 修法 → 失败处置；无命中明确不编造。"""
    symptom = symptom if isinstance(symptom, str) else str(symptom)
    hits = recall(symptom, _experience_from_store(store), topk=3)
    confident, gate_detail = is_confident_hit(hits)
    if not confident:
        # 无命中 / 噪声分命中都明确不编造（KB#1478 硬闸）。
        # 完全无召回（hits=[]）时 detail 保持精确值；有召回但被闸拒才附命中闸读数。
        detail = "无匹配 EB 卡，需新卡"
        if hits:
            detail += "（命中闸：%s）" % gate_detail
        return {
            "ok": False,
            "symptom": symptom,
            "hits": [],
            "probe_runnable": False,
            "detail": detail,
        }
    probe_runnable = any(run_probe(h).get("ok", False) for h in hits)
    top = hits[0]
    detail = (
        "命中 %d 张 EB 卡；" % len(hits)
        + "可复测命令(probe)=%s；" % top["probe"]
        + "修法(fix)=%s；" % top["fix"]
        + "失败处置(root_cause)=%s；" % top["root_cause"]
        + "线索(tags)=%s。" % ",".join(str(t) for t in top["tags"])
    )
    return {
        "ok": True,
        "symptom": symptom,
        "hits": hits,
        "probe_runnable": bool(probe_runnable),
        "detail": detail,
    }


# ---------- run_probe：静态可跑性检查 / mock 沙箱 ----------
def _script_exists(path):
    if os.path.isabs(path):
        return os.path.exists(path)
    for base in (_PRODUCT_ROOT, os.getcwd()):
        if os.path.exists(os.path.join(base, path)):
            return True
    return False


def _static_probe_check(probe):
    probe = (probe or "").strip()
    if not probe:
        return False, 1, "probe 为空，不可跑"
    refs = _SCRIPT_RE.findall(probe)
    missing = [p for p in refs if not _script_exists(p)]
    if missing:
        return False, 1, "静态检查失败：引用脚本不存在 -> %s" % ", ".join(missing)
    if _SELF_CONTAINED_RE.search(probe):
        return True, 0, "静态检查通过：自包含 python -c 命令，无外部脚本依赖"
    if refs:
        return True, 0, "静态检查通过：引用脚本存在 -> %s" % ", ".join(refs)
    return True, 0, "静态检查通过：命令形态有效（curl/grep/ssh 等），未实际执行"


def run_probe(hit, mock=False):
    """默认只做静态可跑性检查；mock=True 跑沙箱夹具，绝不 spawn 进程/产生副作用。"""
    probe = ""
    if isinstance(hit, dict):
        probe = str(hit.get("probe", "") or "")
    elif isinstance(hit, str):
        probe = hit
    ok, code, detail = _static_probe_check(probe)
    if mock:
        if not ok:
            return {"ok": False, "code": 1,
                    "detail": "mock 沙箱：静态检查未过，未执行 | " + detail}
        if _SELF_CONTAINED_RE.search(probe) and _PRINT_RE.search(probe):
            return {"ok": True, "code": 0,
                    "detail": "mock 沙箱：python -c print 模拟执行 exit=0（无真实副作用）"}
        return {"ok": True, "code": 0,
                "detail": "mock 沙箱：命令形态接受，模拟 exit=0（无真实副作用，未 spawn 进程）"}
    return {"ok": ok, "code": code, "detail": detail}


# ---------- selftest：正反夹具齐 ----------
def selftest():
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

    # 长短两卡除填充外完全一致，唯一变量=正文长度；同一 deck 召回使 avgdl 固定，
    # 才能纯测长度归一化（单卡单独召回时 dl/avgdl 恒=1 属 BM25 正确行为，不是归一化失效）。
    base = "cookie latin-1 编码失效登录态 401"
    short_card = {
        "id": "EB-003", "title": "编码问题",
        "symptom": base, "root_cause": "latin-1 串味",
        "probe": "python -c \"print(1)\"", "fix": "utf-8", "tags": [],
    }
    long_card = dict(short_card)
    long_card["id"] = "EB-001"
    long_card["symptom"] = base + " " + "历史快照派生结论端口现测无关填充" * 200
    deck = [long_card, short_card]
    query = "cookie latin-1 编码"

    r = recall(query, deck, topk=2)
    check("short_card_survives_topk", any(x["id"] == "EB-003" for x in r))
    if len(r) == 2:
        by_id = {x["id"]: x["score"] for x in r}
        check("short_card_beats_long_card", by_id.get("EB-003", 0) > by_id.get("EB-001", 0))
    else:
        check("short_card_beats_long_card", False)
    check("hits_probe_fix_nonempty", all(x["probe"] and x["fix"] for x in r))
    check("hit_fields_complete", all(all(k in x for k in _HIT_KEYS) for x in r))
    check("topk_respected", len(recall(query, deck, topk=1)) <= 1)

    d0 = diagnose("zzz_quantum_xyz_99999", deck)
    check("no_hit_not_fabricated",
          d0["ok"] is False and d0["hits"] == []
          and d0["detail"] == "无匹配 EB 卡，需新卡")
    # 诊断自测使用合成夹具，不依赖随安装包分发的用户经验数据。
    fixture_deck = [
        {"id": "FIX-001", "title": "Session cookie encoding",
         "symptom": "cookie latin-1 encoding login session 401",
         "root_cause": "synthetic fixture charset mismatch",
         "probe": 'python -c "print(1)"', "fix": "use utf-8",
         "tags": ["cookie", "latin-1", "encoding"]},
        {"id": "FIX-002", "title": "Secondary fixture",
         "symptom": "cookie", "root_cause": "synthetic parser",
         "probe": 'python -c "print(1)"', "fix": "noop", "tags": []},
        {"id": "FIX-003", "title": "Tertiary fixture",
         "symptom": "latin", "root_cause": "synthetic charset",
         "probe": 'python -c "print(1)"', "fix": "noop", "tags": []},
    ] + [
        {"id": "FIX-%03d" % i, "title": "Unrelated fixture",
         "symptom": "unrelated network timeout", "root_cause": "synthetic",
         "probe": 'python -c "print(1)"', "fix": "retry safely", "tags": ["network"]}
        for i in range(4, 9)
    ]
    short_true = "cookie latin-1 encoding login session 401"
    ds = diagnose(short_true, fixture_deck)
    check("short_query_true_hit_passes_gate", ds["ok"] and bool(ds["hits"]))
    for noise in ("今天天气很好想吃火锅", "zzzz绝无此症状xyzzy"):
        dn = diagnose(noise, fixture_deck)
        check("noise_rejected_%s" % noise,
              dn["ok"] is False and dn["hits"] == []
              and "无匹配 EB 卡，需新卡" in dn["detail"])
    # 双闸纯函数正反夹具：噪声低分红、真命中高分绿
    check("gate_bad_low_score_red", is_confident_hit([{"score": 3.6}])[0] is False)
    check("gate_bad_low_dominance_red",
          is_confident_hit([{"score": 30.0}, {"score": 29.0}, {"score": 28.0}])[0] is False)
    check("gate_good_high_score_green",
          is_confident_hit([{"score": 30.0}, {"score": 5.0}, {"score": 4.0}])[0] is True)
    check("diagnose_five_fields",
          all(k in ds for k in ("ok", "symptom", "hits", "probe_runnable", "detail")))
    check("diagnose_carries_probe_fix_rootcause",
          ds["ok"] and ds["hits"][0]["probe"] in ds["detail"]
          and ds["hits"][0]["fix"] in ds["detail"])

    bad = {"probe": "python3 scripts/definitely_missing_probe.py"}
    good = {"probe": "python -c \"print(1)\""}
    check("run_probe_bad_red", run_probe(bad)["ok"] is False)
    check("run_probe_good_green", run_probe(good)["ok"] is True)
    check("run_probe_empty_red", run_probe({"probe": ""})["ok"] is False)
    check("mock_bad_red", run_probe(bad, mock=True)["ok"] is False)
    check("mock_good_green", run_probe(good, mock=True)["ok"] is True)
    check("mock_no_side_effect", "未 spawn" in run_probe(good, mock=True)["detail"]
          or "无真实副作用" in run_probe(good, mock=True)["detail"])

    default_experience = _experience_from_store(None)
    check("default_experience_empty", default_experience == [])
    dreal = diagnose("cookie latin-1 encoding login session", None)
    check("empty_default_does_not_fabricate", not dreal["ok"] and not dreal["hits"])

    return passed, total, lines


if __name__ == "__main__":
    p, t, ls = selftest()
    for ln in ls:
        print(ln)
    print("DOCTOR_SELFTEST %d/%d" % (p, t))
