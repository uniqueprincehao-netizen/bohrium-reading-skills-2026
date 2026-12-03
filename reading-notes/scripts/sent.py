#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sent.py -- 句子层：切句、编号、打分、提数。

产物是「可引用单元」(unit)：每个 unit 一定有 page / block / para / sent 四元定位，
且 text 是页文本的连续子串（按空白归一后）。所有笔记只能引用 unit id，
页码与引文由脚本回填，模型不手写锚点——这是「找得回」的结构性保证。
"""

import re
from decimal import Decimal, InvalidOperation

from pdfx import norm_space
from sect import _numeric_row

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
ABBR = {"al", "e.g", "i.e", "fig", "figs", "eq", "eqs", "vs", "etc", "cf", "approx",
        "no", "pp", "ref", "refs", "sec", "tab", "dr", "prof", "mr", "mrs", "ms",
        "inc", "ltd", "co", "st", "vol", "ch", "resp", "suppl"}

CUE_EN = ["we propose", "we present", "we show", "we find", "we demonstrate", "we introduce",
          "we report", "we conclude", "we argue", "we observe", "we measure", "we estimate",
          "this paper", "this study", "in this work", "our results", "our approach",
          "our method", "our model", "results show", "results suggest", "results indicate",
          "compared with", "compared to", "in contrast", "significant", "outperform",
          "improv", "achiev", "suggest", "indicat", "demonstrat", "conclud", "limitation",
          "future work", "we assume", "assumption", "we define"]
CUE_ZH = ["本文", "本研究", "本实验", "提出", "结果表明", "研究发现", "结果显示", "显著",
          "相比", "对比", "局限", "不足", "假设", "定义", "结论", "贡献", "创新"]
DEF_EN = ["is defined as", "are defined as", "refers to", "refer to", "denotes", "we define",
          "is called", "we refer to"]
DEF_ZH = ["是指", "定义为", "称为", "指的是", "记作"]


# --------------------------------------------------------------------------- #
# 切句
# --------------------------------------------------------------------------- #
def split_sentences(text):
    """中英混排切句。保护小数、缩写、编号，避免把 "et al. 2019" 切碎。"""
    text = norm_space(text)
    if not text:
        return []
    out, start, i, n = [], 0, 0, len(text)
    while i < n:
        ch = text[i]
        if ch not in ".!?。！？":
            i += 1
            continue
        j = i + 1
        while j < n and text[j] in "”’\"')]}）】」』":
            j += 1
        nxt = text[j] if j < n else ""
        ok = False
        if ch in "。！？":
            ok = True
        elif nxt == "":
            ok = True
        elif nxt.isdigit():
            ok = False                      # 小数 / 版本号
        elif nxt.isspace() or nxt in "“\"'（([":
            k = j
            while k < n and text[k].isspace():
                k += 1
            nc = text[k] if k < n else ""
            ok = bool(nc) and (nc.isupper() or nc.isdigit() or bool(CJK_RE.match(nc))
                               or nc in "“\"'（(《[")
        if ok and ch == ".":
            m = re.search(r"([A-Za-z][A-Za-z\.]*)$", text[max(0, i - 14):i])
            if m:
                w = m.group(1).lower().rstrip(".")
                if w in ABBR or len(w) == 1:
                    ok = False
        if ok:
            seg = text[start:j].strip()
            if len(seg) >= 28:
                out.append(seg)
                start, i = j, j
                continue
        i += 1
    tail = text[start:].strip()
    if tail:
        out.append(tail)

    merged = []
    for s in out:
        if merged and (len(s) < 26 or s[0].islower() or s[0] in ",;:，；："):
            merged[-1] = merged[-1] + " " + s
        else:
            merged.append(s)
    return [m for m in merged if len(m) >= 8]


LATIN_UNITS = (r"per\s+cent|percent|pct|hours?|minutes?|seconds?|milliseconds?|secs?|mins?|hrs?|ms|μs|us|ns|"
               r"days?|weeks?|months?|years?|million|billion|thousand|"
               r"GFLOPS|TFLOPS|FLOPS|params?|parameters?|tokens?|samples?|"
               r"patients?|participants?|cases?|subjects?|images?|words?|documents?|"
               r"GB|TB|MB|KB|°C|eV|meV|keV|Hz|kHz|MHz|GHz|nm|μm|um|mm|cm|km|"
               r"kg|mg|μg|ug|g|L|mL|μL|mol|mM|μM|nM|Pa|kPa|MPa|bar|atm|"
               r"W|kW|MW|V|mV|mA|A|Ω|bp|kb|Mb|Gb|s|h|M|B|K")
CJK_UNITS = r"%|％|‰|小时|分钟|层|个|条|例|人|名|年|月|天|秒|万|亿|倍|次|组|篇|项|张|台|块|卡"
UNIT_PAT = r"(?:(?:" + LATIN_UNITS + r")(?![A-Za-z])|(?:" + CJK_UNITS + r"))"
ATOM = r"[+−-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+−-]?\d+)?"
NUM_RE = re.compile(r"(?<![0-9A-Za-z_.])(?:(<=|>=|[<>≤≥=])\s*)?(" + ATOM
                    + r"(?:\s*([±~–-])\s*(" + ATOM + r"))?)"
                    + r"\s*(" + UNIT_PAT + r")?")


SCALE = {"k": 1e3, "thousand": 1e3, "千": 1e3, "百": 1e2, "万": 1e4, "million": 1e6,
         "m": 1e6, "亿": 1e8, "billion": 1e9, "b": 1e9, "billion": 1e9}
UNIT_CANON = {
    "小时": "h", "h": "h", "hr": "h", "hrs": "h", "hour": "h", "hours": "h",
    "分钟": "min", "min": "min", "mins": "min", "minute": "min", "minutes": "min",
    "秒": "s", "s": "s", "sec": "s", "secs": "s", "second": "s", "seconds": "s",
    "天": "day", "day": "day", "days": "day", "年": "year", "year": "year", "years": "year",
    "月": "month", "month": "month", "months": "month", "周": "week", "week": "week", "weeks": "week",
    "％": "%", "%": "%", "‰": "permille",
    "percent": "%", "per cent": "%", "pct": "%",
    # 计量单位但语义为「个数」的，一律视为无量纲，避免 8个 / 8 GPUs 误报
    "个": "", "次": "", "条": "", "例": "", "人": "", "名": "", "项": "", "组": "", "篇": "",
    "层": "", "张": "", "台": "", "块": "", "卡": "", "倍": "x",
}


WORD_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
            "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "twenty": 20,
            "thirty": 30, "fifty": 50, "hundred": 100}
WORD_RE = re.compile(r"\b(" + "|".join(WORD_NUM) + r")\s+(?:[A-Za-z]?\d+[A-Za-z]?\s+)?"
                     r"(hours?|days?|weeks?|months?|years?|GPUs?|TPUs?|layers?|heads?|models?|"
                     r"steps?|epochs?|seconds?|minutes?)\b", re.I)


STANDALONE = re.compile(r"\b(" + "|".join(WORD_NUM) + r")\b(?!\s+of\b)", re.I)


def _expand_words(text):
    """把英文数词换成数字，避免 "twelve hours" 与 "12小时" 对不上。

    先处理「数词 + 单位」，再处理独立数词（"one learnable global token"）。
    独立数词放宽会略微降低检出严格度，但能避免大量跨语言误报。
    """
    text = WORD_RE.sub(lambda m: f"{WORD_NUM[m.group(1).lower()]} {m.group(2)}", text or "")
    return STANDALONE.sub(lambda m: str(WORD_NUM[m.group(1).lower()]), text)


def _scale(unit):
    if not unit:
        return 1.0, ""
    if unit in ("K", "M", "B"):
        return {"K": 1e3, "M": 1e6, "B": 1e9}[unit], ""
    u = re.sub(r"\s+", " ", unit.lower().strip())
    if u in SCALE:
        return SCALE[u], ""
    return 1.0, UNIT_CANON.get(unit, UNIT_CANON.get(u, (unit if len(unit) <= 4 else "")))


def num_keys(text):
    """把数值规范成 (数值, 单位) 键，用于跨语言/跨写法的数值一致性比较。

    "4.5 million" -> ("4.5e+06", "")；"450万" 同上；"12 hours" 与 "12小时" -> ("12", "h")。
    """
    keys = set()
    for m in NUM_RE.finditer(_expand_words(text)):
        comparison, raw, separator, upper, unit = m.groups()
        if unit == "K" and m.start(5) > m.end(2):
            mult, canon_unit = 1, "K"
        else:
            mult, canon_unit = _scale(unit)
        first = raw[:m.start(3) - m.start(2)].strip() if separator else raw
        def key(part):
            return str((Decimal(part.replace(",", "").replace("−", "-")) * Decimal(str(mult))).normalize())
        try:
            cmp = {"<=": "≤", ">=": "≥", "=": ""}.get(comparison, comparison or "")
            normalized = key(first)
            # Keep interval endpoints and uncertainties tied to each other.
            if separator:
                op = "±" if separator == "±" else "~"
                normalized += op + key(upper)
            keys.add(f"{cmp}{normalized}|{canon_unit}")
        except InvalidOperation:
            continue
    return keys


def numbers(text):
    """Return readable numeric expressions, including constraints and signs."""
    values = []
    for m in NUM_RE.finditer(text or ""):
        comparison, num, _, _, unit = m.groups()
        digits = re.sub(r"\D", "", num)
        if not unit and not comparison and "." not in num and len(digits) < 2:
            continue
        # Keep the actual value-to-unit separator (300 K is a temperature).
        literal = m.group().strip()
        if literal not in values:
            values.append(literal)
    return values


# --------------------------------------------------------------------------- #
# 打分
# --------------------------------------------------------------------------- #
def score_sentence(s, first_in_para=False):
    low = s.lower()
    sc = 0
    hits = sum(1 for c in CUE_EN if c in low)
    hits += sum(1 for c in CUE_ZH if c in s)
    sc += min(hits, 3) * 2
    if numbers(s):
        sc += 2
    if any(d in low for d in DEF_EN) or any(d in s for d in DEF_ZH):
        sc += 2
    if first_in_para:
        sc += 1
    if 60 <= len(s) <= 420:
        sc += 1
    if len(s) < 40:
        sc -= 3
    if len(s) > 900:
        sc -= 2
    if re.fullmatch(r"[\d\W]+", s):
        sc -= 4
    if re.match(r"^(https?://|www\.)", s, re.I):
        sc -= 3
    return sc


# --------------------------------------------------------------------------- #
# 段落与单元
# --------------------------------------------------------------------------- #
def paragraphs(doc, lines, skip_lines=None):
    """把连续同 (page, block) 的行合成段落；行索引沿用 lines 的下标。

    skip_lines 是标题行下标：标题是结构标记，不进入正文句子。
    """
    skip_lines = skip_lines or set()
    paras, buf, key = [], [], None
    for idx, ln in enumerate(lines):
        if ln["zone"] in ("top", "bottom", "table", "figure") or idx in skip_lines:
            if buf:
                paras.append(_mk_para(buf))
                buf, key = [], None
            continue
        k = (ln["page"], ln["block"])
        if key is not None and k != key:
            paras.append(_mk_para(buf))
            buf = []
        buf.append((idx, ln))
        key = k
    if buf:
        paras.append(_mk_para(buf))
    return [p for p in paras if p["text"]]


def _mk_para(buf):
    first = buf[0][1]
    text = norm_space(" ".join(ln["text"] for _, ln in buf))
    return {"page": first["page"], "block": first["block"],
            "line_start": buf[0][0], "line_end": buf[-1][0],
            "text": text, "bbox": first["bbox"], "size": first["size"]}


def assign_sections(paras, sect):
    """把段落分到最深一层的章节；返回 {para_index: section_index}。"""
    secs = sect["sections"]
    out = {}
    for pi, p in enumerate(paras):
        best, best_lv = None, -1
        for si, s in enumerate(secs):
            if s["line_start"] <= p["line_start"] <= s["line_end"] and s["level"] > best_lv:
                best, best_lv = si, s["level"]
        out[pi] = best
    return out


def build_units(doc, sect):
    """生成句子单元；同时返回每个一级章节的 unit 列表。"""
    lines = sect["lines"]
    heads = set(sect.get("heading_lines") or [s["line_start"] for s in sect["sections"]])
    paras = [p for p in paragraphs(doc, lines, heads) if not _numeric_row(p["text"])]
    amap = assign_sections(paras, sect)
    secs = sect["sections"]
    counter = {}
    units = []
    for pi, p in enumerate(paras):
        si = amap.get(pi)
        if si is None:
            continue
        sec = secs[si]
        sid = sec["top_id"]
        sents = split_sentences(p["text"])
        for k, s in enumerate(sents):
            n = counter.get(sid, 0) + 1
            counter[sid] = n
            units.append({
                "uid": f"{sid}#{n}", "section": sid, "section_title": sec["title"],
                "sub": "" if sec.get("is_top") else sec["title"],
                "n": n, "page": p["page"], "block": p["block"],
                "para_line": p["line_start"], "sent_in_para": k,
                # 上标脚注号常与下一词粘连（"7For example"）：text 去掉供阅读/比对，
                # quote 保留原样，确保与页文本逐字对应。
                "text": re.sub(r"^(\d{1,2})(?=[A-Z][a-z])", "", s), "quote": s[:280],
                "numbers": numbers(s),
                "score": score_sentence(s, first_in_para=(k == 0)),
                "bbox": p["bbox"],
            })
    return units, paras, amap


# --------------------------------------------------------------------------- #
# 摘要（供模型阅读，严格控字数）
# --------------------------------------------------------------------------- #
ROLE_HINT = {
    "abstract": ["research_question", "method", "key_findings"],
    "introduction": ["research_question", "gap", "contribution"],
    "related_work": ["gap", "positioning"],
    "method": ["data", "method", "preconditions"],
    "experiment": ["data", "method", "metrics"],
    "results": ["key_findings", "effect_size"],
    "discussion": ["interpretation", "limitations"],
    "conclusion": ["conclusions", "limitations", "future_work"],
    "limitations": ["limitations"],
    "appendix": ["supplementary"],
}


SKIP_ROLES = {"references", "acknowledgements", "funding", "data_availability",
              "contributions", "supplementary", "appendix"}


def digest(doc, sect, units, budget=24000, per_section=14, run_hash=""):
    """先覆盖正文章节，再按优先级补充证据句。"""
    by_sec = {}
    for u in units:
        by_sec.setdefault(u["section"], []).append(u)

    header = [
        "## DOC",
        f"title: {sect['title'] or '(未识别，见 uncertainty)'}",
        f"pages: {doc['pages']}  lang: {doc['language']}  backend: {doc['backend']}  structure: {sect['structure']}",
        f"body_font: {sect['body_size']}  sections: {len(sect['level1'])}",
        "",
        "## OUTLINE",
    ]
    if run_hash:
        header.insert(1, f"run: {run_hash}")
    compact_head = "\n".join(header[:2] if run_hash else header[:1])
    for i in sect["level1"]:
        s = sect["sections"][i]
        header.append(f"{s['id']} | {s['title']} | p.{s['page_start']}-{s['page_end']} | role={s['role']} | {s['confidence']}")
        for c in s["children"]:
            cs = sect["sections"][c]
            header.append(f"   {cs['title']} | p.{cs['page_start']}-{cs['page_end']} | role={cs['role']}")
    header.append("")
    header.append("## UNITS  (格式 ID|p页码|句子；引用时只写 ID)")
    head = "\n".join(header)

    sections = []
    for i in sect["level1"]:
        section = sect["sections"][i]
        if section["role"] in SKIP_ROLES:
            continue
        candidates = by_sec.get(section["id"], [])
        if not candidates:
            continue
        ranked = sorted(candidates, key=lambda unit: (-unit["score"], unit["n"]))[:per_section]
        heading = (f"\n### {section['id']} {section['title']} | p.{section['page_start']}-{section['page_end']}"
                   f" | role={section['role']} | hints={','.join(ROLE_HINT.get(section['role'], []))}")
        lines = []
        for unit in ranked:
            tag = f"[{unit['sub'][:40]}] " if unit.get("sub") else ""
            text = f"{unit['uid']}|p{unit['page']}| {tag}{unit['text'][:520]}"
            lines.append((unit["n"], text))
        sections.append((section["id"], heading, lines, len(candidates)))

    # Reserve space for one source unit per section before expanding any section.
    selected = [[] for _ in sections]
    minimum_sizes = [min(len(lines[0][1]), 110) + 1 if lines else 0
                     for _, _, lines, _ in sections]
    heading_size = sum(len(heading) + 1 for _, heading, _, _ in sections)
    if len(head) + heading_size + sum(minimum_sizes) > budget:
        head = compact_head + "\n## UNITS（完整目录见 sections.json）"
    head = head[:max(0, budget)]
    used = len(head) + heading_size
    depth = max((len(section[2]) for section in sections), default=0)
    for rank in range(depth):
        for i, (_, _, lines, _) in enumerate(sections):
            if rank >= len(lines):
                continue
            order, line = lines[rank]
            minimum = minimum_sizes[i] - 1
            available = budget - used - 1
            if rank == 0:
                available -= min(sum(minimum_sizes[i+1:]), max(0, available - minimum))
            if available < (minimum if rank == 0 else len(line)):
                continue
            if len(line) > available:
                line = line[:available-1] + "…"
            selected[i].append((order, line))
            used += len(line) + 1

    body_lines = []
    coverage = {}
    used = len(head)
    for (sid, heading, _, available), lines in zip(sections, selected):
        block = [heading, *(line for _, line in sorted(lines))]
        size = sum(len(line) + 1 for line in block)
        if used + size <= budget:
            body_lines.extend(block)
            used += size
        else:
            lines = []
        coverage[sid] = {"selected": len(lines), "available": available}
    text = "\n".join([head, *body_lines])
    stats = {
        "units": len(units), "chars": len(text), "budget": budget,
        "sections_with_units": len({unit["section"] for unit in units}),
        "truncated": any(item["selected"] < item["available"] for item in coverage.values()),
        "digest_coverage": coverage,
    }
    return text, stats
