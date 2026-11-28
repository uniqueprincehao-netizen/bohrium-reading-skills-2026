#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify.py -- 锚点与断言的可复核性检查。

三类检查，性质不同，必须分开报告：

1. 锚点是否真的落在所claim的页上（机器可判定）。
   回到页文本做归一化子串匹配；失败时给出实际页码与最近匹配，便于一次修好。
2. 断言里的每个数字是否出现在所引句子中（机器可判定）。
   笔记允许改写，但不允许出现原文没有的数值。
3. 断言与所引句子的词汇支撑度（机器给信号，人工定夺）。
   低于阈值只标记 weak_support，不自动判定为错——改写与推断是合法的。

归一化覆盖：全角/半角、连字（ﬁ）、弯引号、破折号、行末断词、空白。
"""

import difflib
import re
import unicodedata

from sent import numbers, num_keys

LIG = {"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl"}
DASH = dict.fromkeys(map(ord, "‐‑‒–—―−"), "-")
QUOTE = dict.fromkeys(map(ord, "‘’‚‛“”„‟′″"), "'")

STOP = set("""a an the of in on at to for from by with without into onto over under
and or but if then than that this these those it its their our we you they
is are was were be been being do does did have has had can could may might
will would should shall not no nor as such which who whom whose what when where
how why all any both each few more most other some very own same so too s t
""".split())

CJK_STOP = set("的了和与及或在是为对从中把被将就也都而及其这那有")


def norm(s):
    """用于匹配的归一化：不改变语序，只抹平排版差异。"""
    s = unicodedata.normalize("NFKC", s or "")
    for k, v in LIG.items():
        s = s.replace(k, v)
    s = s.translate(DASH).translate(QUOTE)
    s = re.sub(r"-\s*\n\s*", "", s)          # 行末断词
    s = re.sub(r"\s+", "", s)                 # 全部空白去掉，规避换行/双栏空格差异
    return s.lower()


def page_index(doc):
    out = {}
    for p in doc["page"]:
        parts = []
        for b in p["blocks"]:
            if b["kind"] != "text":
                continue
            parts.extend(ln["text"] for ln in b["lines"])
        out[p["number"]] = norm(" ".join(parts))
    return out


def verify_anchor(anchor, pidx, window=1):
    """返回 (状态, 实际页, 相似度)。状态: exact / shifted / fuzzy / missing。"""
    q = norm(anchor.get("quote", ""))
    page = anchor.get("page")
    if not q:
        return "missing", page, 0.0
    if page in pidx and q in pidx[page]:
        return "exact", page, 1.0
    for delta in range(1, window + 1):
        for cand in (page - delta, page + delta):
            if cand in pidx and q in pidx[cand]:
                return "shifted", cand, 1.0
    # 模糊：取引文前 40 字做窗口定位
    probe = q[:40]
    best, best_ratio = page, 0.0
    for pno, txt in pidx.items():
        pos = txt.find(probe)
        if pos >= 0:
            seg = txt[pos:pos + len(q)]
            ratio = difflib.SequenceMatcher(None, q, seg).ratio()
            if ratio > best_ratio:
                best, best_ratio = pno, ratio
    if best_ratio >= 0.90:
        return "fuzzy", best, round(best_ratio, 3)
    return "missing", page, round(best_ratio, 3)


def tokens(text):
    """英文按词、中文按二元组，去掉停用词与纯数字。"""
    text = unicodedata.normalize("NFKC", text or "").lower()
    words = re.findall(r"[a-z][a-z\-]{1,}", text)
    words = [w for w in words if w not in STOP and len(w) > 2]
    cjk = re.findall(r"[\u4e00-\u9fff]+", text)
    grams = []
    for run in cjk:
        run = "".join(ch for ch in run if ch not in CJK_STOP)
        grams.extend(run[i:i + 2] for i in range(max(0, len(run) - 1)))
    return set(words) | set(grams)


def support(claim, evidence_text):
    ct = tokens(claim)
    if not ct:
        return 1.0
    et = tokens(evidence_text)
    if not et:
        return 0.0
    return round(len(ct & et) / len(ct), 3)


def check_claim(value, anchor_objs, units_by_id):
    """对一条断言做数字一致性与支撑度检查。"""
    ev_text = " ".join(units_by_id.get(a["uid"], {}).get("text", "") for a in anchor_objs)
    claim_nums = numbers(value)
    ev_texts = [units_by_id.get(a["uid"], {}).get("text", "") for a in anchor_objs]
    ev_keys = set()
    for t in ev_texts:
        ev_keys |= num_keys(t)
    claim_keys = num_keys(value)
    bad = []
    for n in claim_nums:
        if not (num_keys(n) & ev_keys):
            bad.append(n)
    return {
        "support": support(value, ev_text) if ev_text else 0.0,
        "numbers_in_claim": claim_nums,
        "numbers_not_in_evidence": bad,
        "numeric_ok": not bad,
    }


def summarize(anchors):
    total = len(anchors)
    ok = sum(1 for a in anchors if a.get("match") in ("exact", "shifted", "fuzzy"))
    exact = sum(1 for a in anchors if a.get("match") == "exact")
    return {
        "anchor_count": total,
        "verified": ok,
        "exact": exact,
        "verified_rate": round(ok / total, 3) if total else 0.0,
        "exact_rate": round(exact / total, 3) if total else 0.0,
        "missing": [a["id"] for a in anchors if a.get("match") == "missing"],
    }
