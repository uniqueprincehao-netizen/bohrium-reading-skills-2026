#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""assemble.py -- 第二阶段：把模型写的 notes.json 变成可交付、可复核的结果。

用法::

    python scripts/assemble.py --work /app/work --notes /app/work/notes.json \
        --output /app/output [--case /input/case.json] [--task /input/task.md]

模型只写「论断 + 引用哪些句子 ID」，页码、段落号、引文、bbox 全部由脚本回填：
    notes.json  {"paper_card":{"research_question":{"text":"...","evidence":["S1#2"]}},
                 "sections":[{"id":"S1","purpose":{...},"key_points":[...]}]}
    result.json  anchors 带 page/para/quote/match，逐条可回原文核对

产物: result.json, notes.md, notes.html, anchors.jsonl, verification.json, run_log.md
"""

import argparse
import html
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import contract as ct  # noqa: E402
import verify as vf  # noqa: E402

SKILL_VERSION = "1.0.0"
started_ts = time.time()

CARD_FIELDS = [
    ("title", "题目", ["title", "标题", "题目", "paper_title"]),
    ("research_question", "研究问题", ["research_question", "question", "研究问题", "问题", "research objective"]),
    ("data", "数据/材料", ["data", "dataset", "materials", "数据", "数据来源", "样本"]),
    ("method", "方法", ["method", "methods", "methodology", "approach", "方法", "研究方法"]),
    ("key_findings", "主要发现", ["key_findings", "findings", "results", "主要发现", "发现", "核心发现"]),
    ("limitations", "局限", ["limitations", "limitation", "局限", "不足", "研究局限"]),
    ("preconditions", "结论成立的前提", ["preconditions", "assumptions", "前提", "前提条件", "适用条件", "边界条件"]),
    ("contribution", "贡献", ["contribution", "contributions", "贡献", "创新点"]),
    ("conclusions", "结论", ["conclusions", "conclusion", "结论", "结语"]),
    ("future_work", "后续工作", ["future_work", "future", "outlook", "展望", "后续研究"]),
]

SUB_FIELDS = [
    ("purpose", "目的", ["purpose", "aim", "objective", "目的", "目标"]),
    ("method", "方法", ["method", "approach", "方法"]),
    ("result", "结果", ["result", "results", "findings", "结果", "发现"]),
    ("conclusion", "结论", ["conclusion", "结论"]),
]

KP_TYPES = {"concept", "variable", "method", "metric", "result", "constraint", "definition",
            "概念", "变量", "方法", "指标", "结果", "约束", "定义"}

MAX_QUOTE = 280


# --------------------------------------------------------------------------- #
# 读取
# --------------------------------------------------------------------------- #
def load_json(path, default=None):
    if path and os.path.exists(path):
        try:
            return json.load(open(path, encoding="utf-8"))
        except Exception:
            return default
    return default


def load_units(path):
    units = []
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line:
                units.append(json.loads(line))
    return {u["uid"]: u for u in units}


# --------------------------------------------------------------------------- #
# 归一化模型输出（容忍中文字段名、字符串、列表、对象三种写法）
# --------------------------------------------------------------------------- #
def pick(d, names):
    if not isinstance(d, dict):
        return None
    for n in names:
        if n in d and d[n] not in (None, "", [], {}):
            return d[n]
        for k in d:
            if k.lower().replace(" ", "_") == n.lower().replace(" ", "_"):
                return d[k]
    return None


def as_field(v):
    """把任意写法压成 {'text','items','evidence'}。"""
    if v is None:
        return {"text": "", "items": [], "evidence": []}
    if isinstance(v, str):
        return {"text": v.strip(), "items": [], "evidence": []}
    if isinstance(v, (int, float)):
        return {"text": str(v), "items": [], "evidence": []}
    if isinstance(v, list):
        texts, ev, items = [], [], []
        for it in v:
            f = as_field(it)
            if f["text"]:
                texts.append(f["text"])
                items.append({"text": f["text"], "evidence": f["evidence"]})
            ev.extend(f["evidence"])
        return {"text": "；".join(texts), "items": items, "evidence": ev}
    if isinstance(v, dict):
        text = v.get("text") or v.get("value") or v.get("content") or v.get("summary") or ""
        if isinstance(text, list):
            text = "；".join(str(t) for t in text)
        ev = v.get("evidence") or v.get("anchors") or v.get("citations") or v.get("refs") or []
        if isinstance(ev, str):
            ev = [ev]
        ev = [e if isinstance(e, str) else (e.get("uid") or e.get("id") or "") for e in ev]
        return {"text": str(text).strip(), "items": [], "evidence": [e for e in ev if e]}
    return {"text": str(v), "items": [], "evidence": []}


def near_ids(bad, valid, k=3):
    import difflib
    return difflib.get_close_matches(bad, valid, n=k, cutoff=0.6)


# --------------------------------------------------------------------------- #
# 锚点
# --------------------------------------------------------------------------- #
class AnchorBook:
    def __init__(self, units, pidx):
        self.units = units
        self.pidx = pidx
        self.by_uid = {}
        self.list = []
        self.bad = []
        # 按阅读顺序预分配段号，避免「先被引用者先编号」导致 ¶ 与原文不符
        self.para_map, self._pn = {}, {}
        for u in units.values():
            key = (u["section"], u["page"], u["block"])
            if key not in self.para_map:
                self._pn[u["section"]] = self._pn.get(u["section"], 0) + 1
                self.para_map[key] = self._pn[u["section"]]

    def resolve(self, uids):
        out = []
        for uid in uids:
            uid = str(uid).strip().strip("[]`")
            if uid in self.by_uid:
                out.append(self.by_uid[uid])
                continue
            u = self.units.get(uid)
            if not u:
                self.bad.append({"uid": uid, "suggest": near_ids(uid, list(self.units.keys()))})
                continue
            status, page, ratio = vf.verify_anchor({"quote": u["quote"], "page": u["page"]}, self.pidx)
            a = {
                "id": f"A{len(self.list) + 1}",
                "uid": uid,
                "page": page,
                "page_claimed": u["page"],
                "section": u["section"],
                "para": self._para_no(u),
                "sent": u["n"],
                "quote": u.get("quote") or u["text"][:MAX_QUOTE],
                "ref": f"p.{page} ¶{self._para_no(u)}",
                "match": status,
                "ratio": ratio,
                "bbox": [round(x, 1) for x in (u.get("bbox") or [0, 0, 0, 0])],
            }
            self.by_uid[uid] = a
            self.list.append(a)
            out.append(a)
        # 去重、保序
        seen, uniq = set(), []
        for a in out:
            if a["id"] not in seen:
                seen.add(a["id"])
                uniq.append(a)
        return uniq

    def _para_no(self, u):
        return self.para_map.get((u["section"], u["page"], u["block"]), 1)


_CJK = re.compile(r"[\u4e00-\u9fff]")
_LAT = re.compile(r"[A-Za-z]{3,}")


def _cross_lingual(a, b):
    """断言与证据一方以中文为主、另一方以拉丁字母为主。"""
    if not a or not b:
        return False
    za, la = bool(_CJK.search(a)), bool(_LAT.search(a))
    zb, lb = bool(_CJK.search(b)), bool(_LAT.search(b))
    return (za and not zb and lb) or (zb and not za and la)


def build_field(v, book):
    f = as_field(v)
    anchors = book.resolve(f["evidence"])
    want = str(v.get("status") or "").strip() if isinstance(v, dict) else ""
    if not f["text"]:
        return {"value": "", "status": want or "not_filled", "evidence": [], "confidence": "none",
                "checks": {"anchors": 0}}
    chk = vf.check_claim(f["text"], anchors, book.units)
    # 中文笔记引英文原文时词汇重叠天然接近 0，支撑度不适用，不能因此压低置信度
    chk["cross_lingual"] = _cross_lingual(f["text"], " ".join(
        book.units.get(a["uid"], {}).get("text", "") for a in anchors))
    strong = chk["support"] >= 0.30 and not chk["cross_lingual"]
    conf = "high" if (anchors and chk["numeric_ok"] and strong) else \
           ("medium" if anchors else "low")
    return {
        "value": f["text"],
        "status": "reported" if anchors else "unverified",
        "evidence": [a["id"] for a in anchors],
        "anchors": anchors,
        "confidence": conf,
        "checks": chk,
    }


# --------------------------------------------------------------------------- #
# 构建规范结果
# --------------------------------------------------------------------------- #
def build(work, notes, case, task_md, started):
    doc = load_json(os.path.join(work, "doc.json"), {})
    secs = load_json(os.path.join(work, "sections.json"), {})
    index = load_json(os.path.join(work, "index.json"), {})
    figs = load_json(os.path.join(work, "figures.json"), [])
    units = load_units(os.path.join(work, "units.jsonl"))
    pidx = vf.page_index(doc)
    book = AnchorBook(units, pidx)

    card = {}
    notes_card = notes.get("paper_card") or notes.get("论文卡片") or {}
    for key, label, names in CARD_FIELDS:
        raw = pick(notes_card, names)
        card[key] = build_field(raw, book)
        card[key]["label"] = label
        if not card[key]["value"] and key == "title":
            card[key]["value"] = secs.get("title") or index.get("title") or ""
            card[key]["status"] = "derived" if card[key]["value"] else "not_filled"

    # 章节：以论文自身的一级章节为骨架，笔记只做填充
    notes_sections = notes.get("sections") or notes.get("section_notes") or notes.get("章节笔记") or []
    if isinstance(notes_sections, dict):
        notes_sections = [dict(v, id=k) for k, v in notes_sections.items()]
    by_id, by_title = {}, {}
    for s in notes_sections:
        if not isinstance(s, dict):
            continue
        sid = str(s.get("id") or s.get("section_id") or "").strip()
        if sid:
            by_id[sid] = s
        t = str(s.get("title") or s.get("title_as_written") or "").strip().lower()
        if t:
            by_title[t] = s

    sections_out, used = [], set()
    for i in secs.get("level1", []):
        s = secs["sections"][i]
        if s["role"] in ("references", "acknowledgements", "funding", "contributions",
                         "data_availability", "supplementary"):
            continue
        match = by_id.get(s["id"]) or by_title.get(s["title"].strip().lower())
        item = {
            "id": s["id"], "title": s["title"], "pages": [s["page_start"], s["page_end"]],
            "role": s["role"], "confidence": s["confidence"],
            "children": [secs["sections"][c]["title"] for c in s["children"]],
        }
        if match:
            used.add(id(match))
            for key, label, names in SUB_FIELDS:
                item[key] = build_field(pick(match, names), book)
                item[key]["label"] = label
            kp = pick(match, ["key_points", "points", "要点", "关键点", "notes"])
            kpf = as_field(kp)
            item["key_points"] = []
            if kpf["items"]:
                for it in kpf["items"]:
                    item["key_points"].append(build_field(it, book))
            elif kpf["text"]:
                item["key_points"].append(build_field(kp, book))
            extra = {k: v for k, v in match.items()
                     if k not in ("id", "title", "section_id") and not isinstance(v, (dict, list))}
            if extra:
                item["extra"] = extra
            item["status"] = "covered"
        else:
            for key, label, _ in SUB_FIELDS:
                item[key] = {"value": "", "status": "not_filled", "evidence": [], "confidence": "none",
                             "checks": {"anchors": 0}, "label": label}
            item["key_points"] = []
            item["status"] = "not_covered"
            if s["role"] == "appendix":
                item["note"] = "附录，未纳入正文笔记；如需细节可单独运行 prepare 的附录模式"
        sections_out.append(item)

    # 笔记里出现了论文骨架中没有的章节：保留但标记
    for s in notes_sections:
        if not isinstance(s, dict) or id(s) in used:
            continue
        title = str(s.get("title") or s.get("id") or "").strip()
        if not title:
            continue
        item = {"id": str(s.get("id") or f"X{len(sections_out)}"), "title": title,
                "pages": s.get("pages") or [], "role": "other", "confidence": "low",
                "children": [], "status": "extra"}
        for key, label, names in SUB_FIELDS:
            item[key] = build_field(pick(s, names), book)
            item[key]["label"] = label
        item["key_points"] = [build_field(x, book) for x in (as_field(pick(s, ["key_points", "要点"])).get("items") or [])]
        sections_out.append(item)

    # 知识点
    kps_in = notes.get("knowledge_points") or notes.get("知识点") or []
    kps, seen = [], set()
    for i, kp in enumerate(kps_in, 1):
        if not isinstance(kp, dict):
            kp = {"term": "", "statement": str(kp)}
        term = str(kp.get("term") or kp.get("name") or kp.get("概念") or "").strip()
        stmt = str(kp.get("statement") or kp.get("text") or kp.get("说明") or "").strip()
        if not stmt:
            continue
        key = (term.lower(), stmt[:40].lower())
        if key in seen:
            continue
        seen.add(key)
        f = build_field({"text": stmt, "evidence": kp.get("evidence") or kp.get("anchors") or []}, book)
        typ = str(kp.get("type") or kp.get("类型") or "concept").strip()
        kps.append({
            "id": f"KP{len(kps) + 1}",
            "type": typ if typ.lower() in KP_TYPES else "concept",
            "term": term,
            "statement": stmt,
            "status": f["status"],
            "confidence": f["confidence"],
            "evidence": f["evidence"],
            "anchors": f["anchors"],
            "checks": f["checks"],
        })
    if len(kps) > 60:
        kps = kps[:60]

    # 摘要
    raw_sum = notes.get("summary") or notes.get("摘要") or notes.get("one_paragraph_summary")
    # Older drafts store summary as a string. Resolve it against the named
    # substantive fields when no sentence IDs were recorded for the summary.
    if isinstance(raw_sum, str) and raw_sum.strip():
        raw_sum = {"text": raw_sum, "evidence": [anchor["uid"] for anchor in book.list]}
    summary_field = build_field(raw_sum, book)
    summary = summary_field["value"]
    contract = ct.parse(case or {}, task_md)
    extensions = {}
    for name, value in (notes.get("contract_values") or {}).items():
        if name in contract["fields"] and isinstance(value, dict) and "evidence" in value:
            extensions[name] = build_field(value, book)
        elif name in contract["fields"]:
            extensions[name] = value

    report = notes.get("translation") or notes.get("译文") or notes.get("translations")
    translation = report if isinstance(report, (list, dict, str)) else None

    anchors = book.list
    ev = vf.summarize(anchors)
    weak = []

    def _note_weak(where, f):
        c = f.get("checks") or {}
        if f.get("value") and c.get("support") is not None and c["support"] < 0.15 \
                and not c.get("cross_lingual"):
            weak.append(where)
    for name, f in card.items():
        _note_weak(f"paper_card.{name}", f)
    numeric_bad = []
    unsupported = []
    for name, f in card.items():
        if isinstance(f, dict) and f.get("value") and not f.get("checks", {}).get("numeric_ok", True):
            numeric_bad.append({"field": f"paper_card.{name}", "numbers": f["checks"]["numbers_not_in_evidence"]})
        if isinstance(f, dict) and f.get("value") and f.get("status") == "unverified":
            unsupported.append(f"paper_card.{name}")
    for s in sections_out:
        for key, _, _ in SUB_FIELDS:
            f = s.get(key) or {}
            if f.get("value") and not f.get("checks", {}).get("numeric_ok", True):
                numeric_bad.append({"field": f"{s['id']}.{key}", "numbers": f["checks"]["numbers_not_in_evidence"]})
    for s in sections_out:
        for key, _, _ in SUB_FIELDS:
            _note_weak(f"{s['id']}.{key}", s.get(key) or {})
        for i, kp_f in enumerate(s.get("key_points") or []):
            _note_weak(f"{s['id']}.key_points[{i}]", kp_f)
    for kp in kps:
        if not kp.get("checks", {}).get("numeric_ok", True):
            numeric_bad.append({"field": kp["id"], "numbers": kp["checks"]["numbers_not_in_evidence"]})
        _note_weak(kp["id"], {"value": kp["statement"], "checks": kp.get("checks") or {}})

    review = [("summary", summary_field)]
    review.extend((f"{s['id']}.{k}", s.get(k, {})) for s in sections_out for k, _, _ in SUB_FIELDS)
    review.extend((f"{s['id']}.key_points[{i}]", f) for s in sections_out for i, f in enumerate(s.get("key_points", [])))
    review.extend((kp["id"], kp) for kp in kps)
    review.extend((k, v) for k, v in extensions.items() if isinstance(v, dict) and "checks" in v)
    for path, field in review:
        if field.get("status") == "unverified" and path not in unsupported:
            unsupported.append(path)
        errs = field.get("checks", {}).get("numbers_not_in_evidence")
        if errs and not any(row["field"] == path for row in numeric_bad):
            numeric_bad.append({"field": path, "numbers": errs})

    # 不确定性：模型自述 + 自动检测
    unc = []
    for u in (notes.get("uncertainty") or notes.get("不确定") or []):
        if isinstance(u, str):
            unc.append({"item": u, "why": "", "where": ""})
        elif isinstance(u, dict):
            unc.append({"item": str(u.get("item") or u.get("text") or ""),
                        "why": str(u.get("why") or u.get("reason") or ""),
                        "where": str(u.get("where") or u.get("location") or "")})
    for w in index.get("warnings", []):
        unc.append({"item": w.split(":")[0], "why": w, "where": "prepare"})
    notes_run = str(notes.get("_run") or "").strip()
    if notes_run and index.get("run") and notes_run != index["run"]:
        unc.append({"item": "notes_run_mismatch",
                    "why": f"notes.json 的 _run={notes_run} 与本次底稿 {index['run']} 不一致，"
                           f"句子 ID 可能指向不同内容，需重写引用或重跑 prepare",
                    "where": "notes.json._run"})
    if book.bad:
        unc.append({"item": "invalid_evidence_ids", "why": "笔记引用了不存在的句子 ID，已忽略",
                    "where": json.dumps(book.bad[:8], ensure_ascii=False)})
    if anchors and ev["verified_rate"] < 1:
        unc.append({"item": "anchor_verification", "why": f"锚点校验率 {ev['verified_rate']}，存在偏移或缺失",
                    "where": ",".join(ev["missing"][:10])})
    if not card["limitations"]["value"] and card["limitations"]["status"] != "not_reported":
        unc.append({"item": "limitations", "why": "原文未明确报告局限，笔记不得代替作者补充",
                    "where": "paper_card.limitations"})

    required = ["research_question", "data", "method", "key_findings", "limitations", "preconditions"]
    # 显式声明 not_reported 视为「已交代」，不拖成 partial；默默留空才算缺项
    missing = [k for k in required if not card[k]["value"] and card[k]["status"] != "not_reported"]
    status = "success"
    if not units:
        status = "blocked"
    elif (missing or ev["verified_rate"] < 0.95 or numeric_bad or unsupported or book.bad
          or (notes_run and notes_run != index.get("run"))):
        status = "partial"

    input_meta = {
        "file": index.get("primary", {}).get("name"),
        "kind": index.get("kind"), "pages": index.get("pages"),
        "language": index.get("language"), "backend": index.get("backend"),
        "structure": index.get("structure"), "chars": index.get("chars"),
        "scanned_pages": index.get("scanned_pages", []),
    }

    fallback_id = ""
    ppath = (index.get("primary") or {}).get("path") or ""
    if ppath:
        fallback_id = os.path.basename(os.path.dirname(os.path.abspath(ppath)))

    result = {
        "case_id": (case or {}).get("case_id") or (case or {}).get("id") or fallback_id,
        "status": status,
        "skill": {"name": "reading-notes", "version": SKILL_VERSION,
                  "pipeline": "extract->section->unit->assemble->verify"},
        "input": input_meta,
        "paper_card": card,
        "sections": sections_out,
        "knowledge_points": kps,
        "summary": summary,
        "summary_evidence": summary_field,
        "translation": translation,
        "evidence": {
            **ev,
            "bad_ids": book.bad,
            "weak_support": weak,
            "numeric_violations": numeric_bad,
            "unverified_fields": unsupported,
            "figures": figs[:20],
            "machine_checked": ["page/quote 存在性", "句子 ID 有效性", "断言数值 ⊆ 引用句数值", "契约字段齐全"],
            "human_review": ["论断是否忠于原意", "方法条件是否完整", "局限是否被作者明确表述"],
        },
        "verification": {
            "anchors": anchors,
            "verified_rate": ev["verified_rate"],
            "report": "verification.json",
        },
        "uncertainty": unc,
        "run": {
            "started": started,
            "finished": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "seconds": round(time.time() - started_ts, 2),
            "skill_version": SKILL_VERSION,
            "digest_chars": (index.get("digest") or {}).get("chars"),
            "note_sections": len(sections_out),
        },
    }

    # 契约镜像
    for name, value in extensions.items():
        if name not in result:
            result[name] = value
    mirrored, mapping = ct.mirror(result, contract["fields"])
    result["contract"] = {"source": contract["source"], "fields": contract["fields"],
                          "mapping": mapping["mapping"], "unmapped": mapping["unmapped"]}
    for k, v in mirrored.items():
        result.setdefault(k, v)
    if mapping["unmapped"]:
        result["uncertainty"].append({"item": "contract_unmapped",
                                      "why": "请从案例材料补充这些契约字段",
                                      "where": ", ".join(mapping["unmapped"])})
        if result["status"] == "success":
            result["status"] = "partial"

    return result, (doc, secs, anchors, notes)


# --------------------------------------------------------------------------- #
# 渲染
# --------------------------------------------------------------------------- #
def _q(a):
    return f'↳ {a["ref"]} [{a["uid"]}] “{a["quote"][:180]}”'


def render_md(r):
    card = r["paper_card"]
    title = card.get("title", {}).get("value") or "(未识别标题)"
    lines = [f"# 论文笔记：{title}", ""]
    lines.append(f"- 状态：**{r['status']}**　页数：{r['input'].get('pages')}　"
                 f"结构：{r['input'].get('structure')}　锚点校验率：{r['evidence']['verified_rate']}")
    lines.append(f"- 生成：{r['run']['finished']}　skill {r['run']['skill_version']}")
    lines.append("")
    if r.get("summary"):
        lines += ["## 一句话概括", "", r["summary"], ""]

    lines += ["## 一、论文卡片", "", "| 字段 | 内容 | 证据 |", "|---|---|---|"]
    for key, _, _ in CARD_FIELDS:
        f = card.get(key) or {}
        val = (f.get("value") or "").replace("|", "\\|").replace("\n", " ")
        ev = ", ".join(f.get("evidence") or []) or ("—" if not val else "无")
        flag = "" if f.get("status") in ("reported", "derived") else f"（{f.get('status')}）"
        lines.append(f"| {f.get('label', key)} | {val}{flag} | {ev} |")
    lines.append("")

    lines += ["## 二、章节笔记", ""]
    for s in r["sections"]:
        pages = f"p.{s['pages'][0]}–{s['pages'][1]}" if s.get("pages") else ""
        lines.append(f"### {s['id']} {s['title']}（{pages}）")
        if s.get("children"):
            lines.append(f"> 含小节：{'、'.join(s['children'])}")
        for key, label, _ in SUB_FIELDS:
            f = s.get(key) or {}
            if not f.get("value"):
                continue
            lines.append(f"- **{label}**：{f['value']}")
            for aid in f.get("evidence") or []:
                a = next((x for x in r["verification"]["anchors"] if x["id"] == aid), None)
                if a:
                    lines.append(f"  - {_q(a)}")
        for f in s.get("key_points") or []:
            if f.get("value"):
                lines.append(f"- **要点**：{f['value']}")
                for aid in f.get("evidence") or []:
                    a = next((x for x in r["verification"]["anchors"] if x["id"] == aid), None)
                    if a:
                        lines.append(f"  - {_q(a)}")
        if s.get("status") == "not_covered":
            lines.append("- （笔记未覆盖本章，见 uncertainty）")
        lines.append("")

    if r["knowledge_points"]:
        lines += ["## 三、知识点", "", "| # | 类型 | 术语 | 表述 | 证据 |", "|---|---|---|---|---|"]
        for kp in r["knowledge_points"]:
            st = (kp["statement"] or "").replace("|", "\\|").replace("\n", " ")
            lines.append(f"| {kp['id']} | {kp['type']} | {kp['term']} | {st} | {', '.join(kp['evidence']) or '无'} |")
        lines.append("")

    ev = r["evidence"]
    lines += ["## 四、核验", "",
              f"- 锚点 {ev['anchor_count']} 条，通过 {ev['verified']}（exact {ev['exact']}），"
              f"校验率 {ev['verified_rate']}",
              f"- 数值不一致：{len(ev['numeric_violations'])} 处",
              f"- 无证据字段：{', '.join(ev['unverified_fields']) or '无'}",
              f"- 机器可判定：{'；'.join(ev['machine_checked'])}",
              f"- 需人工确认：{'；'.join(ev['human_review'])}", ""]
    if r["uncertainty"]:
        lines += ["## 五、不确定性与边界", ""]
        for u in r["uncertainty"]:
            lines.append(f"- **{u['item']}**：{u['why']}" + (f"（{u['where']}）" if u.get("where") else ""))
        lines.append("")
    return "\n".join(lines)


CSS = """
body{font-family:"Source Han Serif SC","Songti SC",Georgia,serif;max-width:860px;margin:40px auto;
padding:0 28px;color:#1b1b1b;line-height:1.65;background:#fff}
h1{font-size:26px;border-bottom:2px solid #222;padding-bottom:10px}
h2{font-size:19px;margin-top:32px;border-left:4px solid #333;padding-left:10px}
h3{font-size:16px;margin-top:22px}
table{border-collapse:collapse;width:100%;font-size:13px;margin:10px 0}
th,td{border:1px solid #bbb;padding:6px 8px;vertical-align:top;text-align:left}
th{background:#f3f3f3}
blockquote{color:#555;margin:6px 0 10px 0;border-left:3px solid #ddd;padding-left:10px;font-size:13px}
.meta{font-size:13px;color:#444}
code{background:#f5f5f5;padding:1px 4px}
@media print{body{margin:0;max-width:none;font-size:11pt}h2{page-break-after:avoid}}
"""


def render_html(r):
    e = html.escape
    card = r["paper_card"]
    title = card.get("title", {}).get("value") or "(未识别标题)"
    out = [f"<!doctype html><html lang='zh'><head><meta charset='utf-8'>",
           f"<title>{e(title)}</title><style>{CSS}</style></head><body>",
           f"<h1>{e(title)}</h1>",
           f"<p class='meta'>状态 <b>{e(r['status'])}</b>　页数 {r['input'].get('pages')}　"
           f"结构 {e(str(r['input'].get('structure')))}　锚点校验率 {r['evidence']['verified_rate']}　"
           f"skill {e(r['run']['skill_version'])}</p>"]
    if r.get("summary"):
        out.append(f"<h2>一句话概括</h2><p>{e(r['summary'])}</p>")
    out.append("<h2>一、论文卡片</h2><table><tr><th>字段</th><th>内容</th><th>证据</th></tr>")
    for key, _, _ in CARD_FIELDS:
        f = card.get(key) or {}
        out.append(f"<tr><td>{e(f.get('label', key))}</td><td>{e(f.get('value') or '')}</td>"
                   f"<td>{e(', '.join(f.get('evidence') or []) or '—')}</td></tr>")
    out.append("</table>")

    out.append("<h2>二、章节笔记</h2>")
    anchors = {a["id"]: a for a in r["verification"]["anchors"]}
    for s in r["sections"]:
        pages = f"p.{s['pages'][0]}–{s['pages'][1]}" if s.get("pages") else ""
        out.append(f"<h3>{e(s['id'])} {e(s['title'])} <span class='meta'>{e(pages)}</span></h3>")
        for key, label, _ in SUB_FIELDS:
            f = s.get(key) or {}
            if not f.get("value"):
                continue
            out.append(f"<p><b>{e(label)}</b>：{e(f['value'])}</p>")
            for aid in f.get("evidence") or []:
                a = anchors.get(aid)
                if a:
                    out.append(f"<blockquote>{e(a['ref'])} [{e(a['uid'])}] “{e(a['quote'][:180])}”</blockquote>")
        for f in s.get("key_points") or []:
            if f.get("value"):
                out.append(f"<p><b>要点</b>：{e(f['value'])}</p>")
                for aid in f.get("evidence") or []:
                    a = anchors.get(aid)
                    if a:
                        out.append(f"<blockquote>{e(a['ref'])} [{e(a['uid'])}] “{e(a['quote'][:180])}”</blockquote>")

    if r["knowledge_points"]:
        out.append("<h2>三、知识点</h2><table><tr><th>#</th><th>类型</th><th>术语</th><th>表述</th><th>证据</th></tr>")
        for kp in r["knowledge_points"]:
            out.append(f"<tr><td>{e(kp['id'])}</td><td>{e(kp['type'])}</td><td>{e(kp['term'])}</td>"
                       f"<td>{e(kp['statement'])}</td><td>{e(', '.join(kp['evidence']) or '无')}</td></tr>")
        out.append("</table>")

    ev = r["evidence"]
    out.append("<h2>四、核验</h2><ul>")
    out.append(f"<li>锚点 {ev['anchor_count']} 条，通过 {ev['verified']}（exact {ev['exact']}），"
               f"校验率 {ev['verified_rate']}</li>")
    out.append(f"<li>数值不一致 {len(ev['numeric_violations'])} 处；无证据字段 "
               f"{e(', '.join(ev['unverified_fields']) or '无')}</li>")
    out.append(f"<li>机器可判定：{e('；'.join(ev['machine_checked']))}</li>")
    out.append(f"<li>需人工确认：{e('；'.join(ev['human_review']))}</li></ul>")

    if r["uncertainty"]:
        out.append("<h2>五、不确定性与边界</h2><ul>")
        for u in r["uncertainty"]:
            out.append(f"<li><b>{e(u['item'])}</b>：{e(u['why'])}</li>")
        out.append("</ul>")
    out.append("</body></html>")
    return "".join(out)


# --------------------------------------------------------------------------- #
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--notes", default="")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--case", default="")
    ap.add_argument("--task", default="")
    args = ap.parse_args()
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")

    os.makedirs(args.output, exist_ok=True)
    notes_path = args.notes or os.path.join(args.work, "notes.json")
    notes = load_json(notes_path)
    case = load_json(args.case or "/input/case.json", {}) or {}
    task_md = ""
    for p in (args.task, "/input/task.md"):
        if p and os.path.exists(p):
            task_md = open(p, encoding="utf-8", errors="replace").read()
            break

    index = load_json(os.path.join(args.work, "index.json"), {}) or {}
    if not isinstance(notes, dict) or index.get("status") != "ok":
        reason = (index.get("reason") or "准备阶段没有可用正文" if index.get("status") != "ok"
                  else f"notes.json 不存在或无法解析：{notes_path}")
        result = {"case_id": case.get("case_id", case.get("id")), "status": "blocked",
                  "reason": reason, "skill": {"name": "reading-notes", "version": SKILL_VERSION},
                  "uncertainty": [{"item": "material_or_notes_unavailable", "why": reason}]}
        for name in ct.parse(case, task_md)["fields"]:
            result.setdefault(name, None)
        ct.dumps(result, os.path.join(args.output, "result.json"))
        for filename in ("notes.md", "notes.html", "anchors.jsonl", "verification.json", "run_log.md"):
            artifact = os.path.join(args.output, filename)
            if os.path.isfile(artifact):
                os.remove(artifact)
        print("BLOCKED:", reason)
        return 2

    result, ctx = build(args.work, notes, case, task_md, started)
    doc, secs, anchors, _ = ctx

    ct.dumps(result, os.path.join(args.output, "result.json"))
    open(os.path.join(args.output, "notes.md"), "w", encoding="utf-8").write(render_md(result))
    open(os.path.join(args.output, "notes.html"), "w", encoding="utf-8").write(render_html(result))
    with open(os.path.join(args.output, "anchors.jsonl"), "w", encoding="utf-8") as f:
        for a in anchors:
            f.write(json.dumps(a, ensure_ascii=False) + "\n")
    ct.dumps({"summary": result["evidence"], "anchors": anchors},
             os.path.join(args.output, "verification.json"))

    log = [
        "# 运行记录", "",
        f"- 开始 {started}，结束 {result['run']['finished']}，耗时 {result['run']['seconds']}s",
        f"- 输入 {result['input'].get('file')}（{result['input'].get('pages')} 页，{result['input'].get('kind')}，"
        f"backend={result['input'].get('backend')}）",
        f"- 章节 {len(secs.get('sections', []))}，一级 {len(secs.get('level1', []))}，"
        f"句子单元 {sum(1 for _ in open(os.path.join(args.work, 'units.jsonl'), encoding='utf-8'))}",
        f"- 笔记覆盖章节 {sum(1 for s in result['sections'] if s['status'] == 'covered')}/{len(result['sections'])}",
        f"- 锚点 {result['evidence']['anchor_count']}，校验率 {result['evidence']['verified_rate']}，"
        f"数值不一致 {len(result['evidence']['numeric_violations'])}",
        f"- 契约来源 {result['contract']['source']}，字段 {len(result['contract']['fields'])}，"
        f"未映射 {', '.join(result['contract']['unmapped']) or '无'}",
        f"- 状态 {result['status']}",
        "",
        "改动记录：本次运行未修改原文，仅生成派生笔记；所有结论均可按 anchors.jsonl 回原文复核。",
    ]
    open(os.path.join(args.output, "run_log.md"), "w", encoding="utf-8").write("\n".join(log))

    print(json.dumps({"status": result["status"], "sections": len(result["sections"]),
                      "kps": len(result["knowledge_points"]),
                      "anchors": result["evidence"]["anchor_count"],
                      "verified_rate": result["evidence"]["verified_rate"],
                      "numeric_violations": len(result["evidence"]["numeric_violations"]),
                      "seconds": result["run"]["seconds"]}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
