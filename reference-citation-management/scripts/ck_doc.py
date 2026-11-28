#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ck_doc.py — manuscript segmentation, claim detection, citation anchoring,
and global renumbering.

Design notes
------------
* Every manuscript is converted to a list of Blocks (heading / para / list / caption).
* All citation markers are first normalised into opaque placeholders  {{C:KEY}}
  so that insertion, deletion, merging and renumbering all operate on one
  representation.  Numbers are only assigned once, at the very end, by order of
  first appearance in the document.  This is what keeps 正文编号 and 文末列表 in
  lock-step.
* Anchoring is clause-level, not paragraph-level: a citation lands on the clause
  that actually carries the claim.
"""

from __future__ import annotations

import os
import re
import zipfile

from ck_core import (CJK_RE, clean, coverage, detect_lang, idf_table, jaccard,
                     load_lexicon, make_ref, norm_doi, norm_title,
                     query_expansion, strip_markup, tokenize, xling_score)

PH = "{{C:%s}}"
PH_RE = re.compile(r"\{\{C:([^}]+)\}\}")

# --------------------------------------------------------------------------
# block parsing
# --------------------------------------------------------------------------

HEAD_MD = re.compile(r"^\s{0,3}(#{1,6})\s+(.*)$")
HEAD_NUM = re.compile(r"^\s*(?:第[一二三四五六七八九十]+[章节]|[一二三四五六七八九十]+[、.]|\d+(?:\.\d+)*[、.\s])\s*\S")
CAPTION = re.compile(r"^\s*(?:图|表|Fig\.?|Figure|Table|附表|附图)\s*\d+")
LIST_ITEM = re.compile(r"^\s*(?:[-*+•]|\d+[.)]|[（(]\d+[）)])\s+")
TEX_SEC = re.compile(r"^\s*\\(?:sub)*section\*?\{([^}]*)\}")


def parse_blocks(text, fmt="md"):
    """Return list of dict(kind, level, text) with original order preserved."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if fmt == "tex":
        return _parse_tex(text)

    blocks = []
    in_code = False
    buf = []

    def flush():
        if buf:
            para = ""
            for x in buf:
                x = x.strip()
                if not x:
                    continue
                if not para:
                    para = x
                elif re.search(r"[\u4e00-\u9fff。，、；：！？）》」”]$", para) and \
                        re.match(r"^[\u4e00-\u9fff（《「“]", x):
                    para += x          # 中文换行不补空格
                else:
                    para += " " + x
            para = para.strip()
            if para:
                blocks.append({"kind": "para", "level": 0, "text": para})
            buf.clear()

    for raw in text.split("\n"):
        line = raw.rstrip()
        if re.match(r"^\s*(```|~~~)", line):
            flush()
            in_code = not in_code
            continue
        if in_code:
            continue
        if not line.strip():
            flush()
            continue
        m = HEAD_MD.match(line)
        if m:
            flush()
            blocks.append({"kind": "heading", "level": len(m.group(1)),
                           "text": m.group(2).strip()})
            continue
        if CAPTION.match(line):
            flush()
            blocks.append({"kind": "caption", "level": 0, "text": line.strip()})
            continue
        if re.match(r"^\s*\|.*\|\s*$", line):
            flush()
            blocks.append({"kind": "table", "level": 0, "text": line.strip()})
            continue
        if LIST_ITEM.match(line) and len(line) < 2000:
            flush()
            blocks.append({"kind": "list", "level": 0, "text": line.strip()})
            continue
        if line.lstrip().startswith(">"):
            flush()
            blocks.append({"kind": "quote", "level": 0,
                           "text": line.lstrip()[1:].strip()})
            continue
        if HEAD_NUM.match(line) and len(line) < 60 and not line.strip().endswith(("。", "，")):
            flush()
            blocks.append({"kind": "heading", "level": 2, "text": line.strip()})
            continue
        buf.append(line)
    flush()
    if not blocks and text.strip():
        blocks = [{"kind": "para", "level": 0, "text": clean(text)}]
    return blocks


def _parse_tex(text):
    blocks = []
    body = text
    m = re.search(r"\\begin\{document\}(.*?)(\\end\{document\}|\Z)", text, re.S)
    if m:
        body = m.group(1)
    body = re.sub(r"(?<!\\)%.*", "", body)
    chunks = re.split(r"\n\s*\n", body)
    for ch in chunks:
        ch = ch.strip()
        if not ch:
            continue
        sm = TEX_SEC.match(ch)
        if sm:
            blocks.append({"kind": "heading", "level": 2, "text": clean(sm.group(1))})
            ch = ch[sm.end():].strip()
            if not ch:
                continue
        if re.match(r"^\\(begin|end)\{(table|figure|tabular)", ch):
            blocks.append({"kind": "caption", "level": 0, "text": clean(ch)[:400]})
            continue
        txt = clean(ch)
        if txt:
            blocks.append({"kind": "para", "level": 0, "text": txt})
    return blocks


def read_any(path, text=None):
    """Read .md/.txt/.tex/.docx into (text, fmt)."""
    if text is not None:
        return text, _guess_fmt_from_text(text)
    ext = os.path.splitext(path)[1].lower()
    if ext == ".docx":
        return read_docx(path), "md"
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        t = f.read()
    fmt = "tex" if ext == ".tex" else ("md" if ext in (".md", ".markdown") else _guess_fmt_from_text(t))
    return t, fmt


def _guess_fmt_from_text(t):
    if re.search(r"^\s*\\(?:documentclass\b|begin\{document\}|(?:sub)*section\*?\{)", t, re.M):
        return "tex"
    return "md"


def read_docx(path):
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    out = []
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml")
    except Exception:
        return ""
    try:
        import xml.etree.ElementTree as ET
        root = ET.fromstring(xml)
    except Exception:
        return ""
    for p in root.iter(W + "p"):
        style = ""
        ppr = p.find(W + "pPr")
        if ppr is not None:
            ps = ppr.find(W + "pStyle")
            if ps is not None:
                style = ps.get(W + "val", "")
        txt = "".join(t.text or "" for t in p.iter(W + "t"))
        txt = txt.strip()
        if not txt:
            out.append("")
            continue
        if "Heading" in style or "标题" in style:
            lvl = re.sub(r"\D", "", style) or "2"
            out.append("#" * min(6, max(1, int(lvl[:1] or 2))) + " " + txt)
        else:
            out.append(txt)
    return "\n".join(out)


# --------------------------------------------------------------------------
# reference section detection & reference-string parsing
# --------------------------------------------------------------------------

REF_HEAD = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:参\s*考\s*文\s*献|引用文献|文献列表|参考文献表|"
    r"references?|bibliography|works\s+cited|literature\s+cited)\s*[:：]?\s*$", re.I)


def split_ref_section(blocks):
    """Return (body_blocks, ref_blocks).  The reference section is the last
    heading named 参考文献/References plus everything after it."""
    idx = None
    for i, b in enumerate(blocks):
        if b["kind"] == "heading" or (b["kind"] == "para" and len(b["text"]) < 30):
            if REF_HEAD.match(re.sub(r"^#+\s*", "", b["text"]).strip()) or REF_HEAD.match(b["text"]):
                idx = i
    if idx is None:
        # fallback: trailing lines that look like "[1] ..." entries
        tail = []
        for b in reversed(blocks):
            if b["kind"] in ("list", "para") and re.match(r"^\s*[\[［]\d+[\]］]", b["text"]):
                tail.append(b)
            elif tail:
                break
        if len(tail) >= 3:
            cut = len(blocks) - len(tail)
            return blocks[:cut], list(reversed(tail))
        return blocks, []
    return blocks[:idx], blocks[idx + 1:]


_TYPE_CODE_RE = re.compile(
    r"\[\s*(J|M|C|D|R|S|P|N|G|Z|A|EB/OL|EB|DB/OL|DB|CP/DK|C/OL|M/OL|J/OL)\s*\]")


def parse_ref_string(s):
    """Best-effort parse of one formatted reference line (GB/T 7714 or APA-ish).

    Used when the case supplies 文末列表 as plain text instead of a library.
    Every parsed record is flagged parsed_from_text=True so downstream code can
    treat its fields as lower-confidence.
    """
    s = clean(s)
    s = re.sub(r"^\s*[\[［]\s*\d+\s*[\]］]\s*", "", s)
    s = re.sub(r"^\s*\d+[.)、]\s+", "", s)
    if not s:
        return None
    d = {"_parsed_from_text": True}
    tm = _TYPE_CODE_RE.search(s)
    doi = re.search(r"(?:DOI:\s*|doi\.org/|https?://doi\.org/)(10\.\d{4,9}/[^\s,;]+)", s, re.I)
    if doi:
        d["doi"] = doi.group(1).rstrip(".")
        s = s[:doi.start()].rstrip(" .;")

    if tm:
        code = tm.group(1)
        d["type"] = {"J": "journal", "M": "book", "C": "conference", "D": "thesis",
                     "R": "report", "S": "standard", "P": "patent", "N": "newspaper",
                     "EB/OL": "web", "EB": "web", "DB/OL": "web", "DB": "web",
                     "J/OL": "journal", "M/OL": "book", "C/OL": "conference",
                     "G": "other", "Z": "other", "A": "chapter"}.get(code, "other")
        head = s[:tm.start()].strip(" .")
        tail = s[tm.end():].strip(" .")
        parts = re.split(r"(?<=[.。])\s+", head, maxsplit=1)
        if len(parts) == 2:
            d["authors"] = parts[0].strip(" .")
            d["title"] = parts[1].strip(" .")
        else:
            d["title"] = head
        # tail: 刊名, 年, 卷(期): 页   |  地: 出版者, 年
        tm2 = re.search(r"(\d{4})", tail)
        if tm2:
            d["year"] = tm2.group(1)
            cont = tail[:tm2.start()].strip(" ,，.:")
            if cont:
                d["container"] = cont
            rest = tail[tm2.end():]
            vm = re.match(r"\s*[,，]\s*([\w\-]+)\s*(?:\(([\w\-]+)\))?\s*[::]?\s*([\w\-–]+)?",
                          rest)
            if vm:
                d["volume"] = vm.group(1) or ""
                d["issue"] = vm.group(2) or ""
                d["pages"] = (vm.group(3) or "").replace("–", "-")
            pm = re.search(r"(\d+)\s*[-–]\s*(\d+)", rest)
            if pm and not d.get("pages"):
                d["pages"] = f"{pm.group(1)}-{pm.group(2)}"
        return d

    # APA-ish: Author, A. A. (2020). Title. Journal, 12(3), 45-67.
    am = re.match(r"^(.*?)[（(](\d{4})[a-z]?[）)]\.?\s*(.*)$", s)
    if am:
        d["authors"] = am.group(1).strip(" .")
        d["year"] = am.group(2)
        rest = am.group(3)
        rm = re.match(r"^(.*?)[.。]\s*(.*)$", rest)
        if rm:
            d["title"] = rm.group(1).strip(" .")
            tail = rm.group(2)
        else:
            d["title"] = rest
            tail = ""
        jm = re.match(r"^(.*?),\s*(\d+)\s*(?:\((\d+)\))?\s*,\s*([\w\-–]+)", tail)
        if jm:
            d["container"] = jm.group(1).strip(" .")
            d["volume"] = jm.group(2)
            d["issue"] = jm.group(3) or ""
            d["pages"] = jm.group(4).replace("–", "-")
        elif tail:
            d["container"] = re.split(r"[.。]", tail)[0].strip()
        return d

    d["title"] = s
    return d


# --------------------------------------------------------------------------
# markers
# --------------------------------------------------------------------------

MARK_NUM = re.compile(r"[\[［]\s*(\d{1,3}(?:\s*[-–—,，、]\s*\d{1,3})*)\s*[\]］]")
MARK_LATEX = re.compile(r"\\(?:cite|citep|citet|upcite|parencite|textcite|supercite|autocite)"
                        r"\*?(?:\[[^\]]*\])*\{([^}]*)\}")
MARK_AY = re.compile(r"[（(]([A-Z][A-Za-z\u00c0-\u024f'\-]+(?:\s+(?:et\s+al\.?|and|&)\s*"
                     r"[A-Za-z\u00c0-\u024f'\-]*)?|[\u4e00-\u9fff]{2,4}(?:等)?)"
                     r"\s*[,，]\s*(\d{4}[a-z]?)[）)]")
MARK_FN = re.compile(r"\[\^([^\]]{1,40})\]")


def expand_nums(s):
    out = []
    for part in re.split(r"[,，、]", s):
        part = part.strip()
        m = re.match(r"^(\d+)\s*[-–—]\s*(\d+)$", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if 0 < a <= b <= a + 60:
                out.extend(range(a, b + 1))
                continue
        m = re.match(r"^(\d+)$", part)
        if m:
            out.append(int(m.group(1)))
    return out


def find_markers(text):
    """All citation markers in a text, as (kind, start, end, payload)."""
    out = []
    for m in MARK_LATEX.finditer(text):
        keys = [clean(k) for k in m.group(1).split(",") if clean(k)]
        out.append({"kind": "key", "start": m.start(), "end": m.end(), "payload": keys,
                    "raw": m.group(0)})
    taken = [(o["start"], o["end"]) for o in out]

    def overlaps(a, b):
        return any(not (b <= s or a >= e) for s, e in taken)

    for m in MARK_NUM.finditer(text):
        if overlaps(m.start(), m.end()):
            continue
        nums = expand_nums(m.group(1))
        if not nums:
            continue
        out.append({"kind": "num", "start": m.start(), "end": m.end(),
                    "payload": nums, "raw": m.group(0)})
        taken.append((m.start(), m.end()))
    for m in MARK_AY.finditer(text):
        if overlaps(m.start(), m.end()):
            continue
        out.append({"kind": "ay", "start": m.start(), "end": m.end(),
                    "payload": (m.group(1), m.group(2)), "raw": m.group(0)})
        taken.append((m.start(), m.end()))
    for m in MARK_FN.finditer(text):
        if overlaps(m.start(), m.end()):
            continue
        out.append({"kind": "fn", "start": m.start(), "end": m.end(),
                    "payload": m.group(1), "raw": m.group(0)})
        taken.append((m.start(), m.end()))
    out.sort(key=lambda x: x["start"])
    return out


def normalize_markers(text, num2key=None, key_set=None, ay_index=None, key_alias=None):
    """Replace every recognised marker with {{C:key}} placeholders.

    Returns (new_text, issues).  Markers that cannot be resolved are left
    untouched and reported, never silently dropped.
    """
    num2key = num2key or {}
    key_set = key_set or set()
    ay_index = ay_index or {}
    key_alias = key_alias or {}
    issues = []
    pieces, last = [], 0
    for mk in find_markers(text):
        pieces.append(text[last:mk["start"]])
        if mk["kind"] in ("num",):
            keys = []
            for n in mk["payload"]:
                k = num2key.get(n)
                if k:
                    keys.append(k)
                else:
                    issues.append({"type": "unresolved_marker", "raw": mk["raw"],
                                   "number": n, "action": "kept_verbatim"})
            if keys and len(keys) == len(mk["payload"]):
                pieces.append("{{C:" + ",".join(dict.fromkeys(keys)) + "}}")
            else:
                pieces.append(mk["raw"])
        elif mk["kind"] == "key":
            keys = [key_alias.get(k, k) for k in mk["payload"]
                    if k in key_set or k in key_alias]
            keys = [k for k in keys if k in key_set]
            missing = [k for k in mk["payload"] if k not in key_set and k not in key_alias]
            if missing:
                issues.append({"type": "unknown_citekey", "raw": mk["raw"], "keys": missing})
            if keys and len(keys) == len(mk["payload"]):
                pieces.append("{{C:" + ",".join(dict.fromkeys(keys)) + "}}")
            else:
                pieces.append(mk["raw"])
        elif mk["kind"] == "ay":
            name, yr = mk["payload"]
            k = ay_index.get((re.sub(r"\s*(et al\.?|等)", "", name).strip().lower(), yr[:4]))
            if k:
                pieces.append("{{C:%s}}" % k)
            else:
                issues.append({"type": "unmatched_author_year", "raw": mk["raw"]})
                pieces.append(mk["raw"])
        else:
            pieces.append(mk["raw"])
        last = mk["end"]
    pieces.append(text[last:])
    return "".join(pieces), issues


# --------------------------------------------------------------------------
# sentence / clause segmentation
# --------------------------------------------------------------------------

ABBR = set("e.g i.e et al vs Fig Eq No Vol pp cf etc resp approx ca".split())
END_CHARS = "。！？!?"
CLOSERS = "”’」』）)】]\"'》"


def split_sentences(text):
    """Return [(start, end, sentence_text)] with offsets into text."""
    out = []
    n = len(text)
    i = 0
    start = 0
    while i < n:
        ch = text[i]
        cut = False
        if ch in END_CHARS:
            cut = True
        elif ch == ";":
            # semicolons only end a sentence in dense enumerations
            cut = False
        elif ch == ".":
            nxt = text[i + 1] if i + 1 < n else ""
            prev = text[max(0, i - 14):i]
            prev_word = re.split(r"\s", prev.strip())[-1] if prev.strip() else ""
            if prev_word.lower().strip(".") in ABBR or re.search(r"(?:^|\s)[A-Z]\.$", prev):
                cut = False
            elif nxt.isdigit():
                cut = False
            elif nxt in ("", " ", "\n", "\t") or nxt in CLOSERS:
                cut = True
            else:
                cut = False
        if cut:
            j = i + 1
            while j < n and text[j] in CLOSERS:
                j += 1
            seg = text[start:j]
            if seg.strip():
                out.append((start, j, seg))
            start = j
            i = j
            continue
        i += 1
    if start < n and text[start:].strip():
        out.append((start, n, text[start:]))
    return out


CLAUSE_SPLIT = re.compile(r"(?<=[，,；;：:])\s*")


def split_clauses(sent_text):
    """Return [(start, end, clause_text)] relative to sent_text."""
    out, last = [], 0
    for m in CLAUSE_SPLIT.finditer(sent_text):
        if m.end() > last:
            seg = sent_text[last:m.end()]
            if seg.strip():
                out.append((last, m.end(), seg))
            last = m.end()
    if last < len(sent_text):
        seg = sent_text[last:]
        if seg.strip():
            out.append((last, len(sent_text), seg))
    return out or [(0, len(sent_text), sent_text)]


# --------------------------------------------------------------------------
# claim detection
# --------------------------------------------------------------------------

RE_DIGIT = re.compile(r"\d")
RE_PCT = re.compile(r"\d\s*(?:%|％|个?百分点|倍)")
RE_REPORT = re.compile(r"(?:研究|文献|学者|调查|统计|报告|数据|实验|试验|实证|分析|综述|学界)"
                       r"[^。；;]{0,6}?(?:表明|显示|发现|指出|认为|证明|证实|揭示|提出|强调|报道)")
RE_CONCL = re.compile(r"(?:表明|显示|说明|意味着|由此可见|结果表明|数据显示|据此|可见|反映出)")
RE_DEF = re.compile(r"(?:是指|定义为|被称为|统称为|概念|内涵|外延|本质是)")
RE_COMP = re.compile(r"(?:高于|低于|优于|劣于|大于|小于|超过|相当于|显著|明显|最高|最低|最强|最弱|增幅|降幅)")
RE_TREND = re.compile(r"(?:增长|下降|上升|提升|改善|恶化|波动|收敛|扩散|集中|分散|攀升|回落)")
RE_SELF = re.compile(r"(?:本文|本研究|本节|本章|本部分|如表|如图|见图|见表|下图|上图|附录|下文|上节|"
                     r"第[一二三四五六七八九十\d]+[章节]|式中|如下所示)")
RE_NORM = re.compile(r"(?:应当|应该|必须|建议|需要|可以|要求|禁止|原则上)")
RE_ATTR = re.compile(r"(?:已有|既有|现有|以往|过往|前人|相关|国外|国内|学术界)(?:的)?"
                     r"(?:研究|文献|学者|工作|成果|实践|报道)")
RE_GENERAL = re.compile(r"(?:普遍|通常|一般|多数|大多|多|主流|学界)(?:认为|采用|使用|关注|强调|将|把)")
RE_GAPWORD = re.compile(r"(?:不足|缺乏|忽视|尚未|较少|有待|局限|空白|薄弱)")


def claim_features(s):
    s = PH_RE.sub("", s)
    f = {
        "digits": bool(RE_DIGIT.search(s)),
        "pct": bool(RE_PCT.search(s)),
        "report": bool(RE_REPORT.search(s)),
        "concl": bool(RE_CONCL.search(s)),
        "defn": bool(RE_DEF.search(s)),
        "comp": bool(RE_COMP.search(s)),
        "trend": bool(RE_TREND.search(s)),
        "self": bool(RE_SELF.search(s)),
        "norm": bool(RE_NORM.search(s)),
        "attr": bool(RE_ATTR.search(s)),
        "general": bool(RE_GENERAL.search(s)),
        "gap": bool(RE_GAPWORD.search(s)),
        "len": len(strip_markup(s)),
    }
    score = 0.0
    if f["digits"]:
        score += 0.30
    if f["pct"]:
        score += 0.10
    if f["report"]:
        score += 0.28
    if f["concl"]:
        score += 0.16
    if f["defn"]:
        score += 0.20
    if f["comp"]:
        score += 0.10
    if f["trend"]:
        score += 0.08
    if f["attr"]:
        score += 0.20
    if f["general"]:
        score += 0.16
    if f["gap"]:
        score += 0.10
    if f["norm"]:
        score -= 0.10
    if f["self"]:
        score -= 0.40
    if f["len"] < 14:
        score -= 0.20
    if f["len"] > 120:
        score -= 0.05
    return max(0.0, min(1.0, score)), f


def need_level(score):
    if score >= 0.50:
        return "high"
    if score >= 0.30:
        return "medium"
    return "low"


# --------------------------------------------------------------------------
# candidate retrieval
# --------------------------------------------------------------------------

def build_index(lib):
    docs, texts = [], []
    for r in lib:
        t = (r.get("title", "") + " ") * 3 + " ".join(r.get("keywords") or []) + " " + \
            (r.get("abstract") or "")[:1500] + " " + r.get("container", "")
        docs.append(tokenize(t))
        texts.append(t.lower())
    return {"docs": docs, "texts": texts, "idf": idf_table(docs),
            "lex": load_lexicon()}


def _weighted_cos(q_toks, d_toks, idf):
    import math
    if not q_toks or not d_toks:
        return 0.0
    qv = {}
    for t in q_toks:
        qv[t] = qv.get(t, 0) + idf.get(t, 1.0)
    dv = {}
    for t in d_toks:
        dv[t] = dv.get(t, 0) + idf.get(t, 1.0)
    common = set(qv) & set(dv)
    if not common:
        return 0.0
    num = sum(qv[t] * dv[t] for t in common)
    den = math.sqrt(sum(v * v for v in qv.values())) * math.sqrt(sum(v * v for v in dv.values()))
    return num / den if den else 0.0


def rank_candidates(query, lib, index, topk=3):
    q = list(tokenize(query))
    if not q:
        return []
    ens, zhs = query_expansion(query, index.get("lex"))
    scored = []
    for i, r in enumerate(lib):
        if not r.get("title"):
            continue
        dt = index["docs"][i]
        if not dt:
            continue
        cos = _weighted_cos(q, dt, index["idf"])
        cov = coverage(q, dt)
        sc = 0.55 * cos + 0.45 * cov
        basis = []
        if cos > 0:
            basis.append(f"主题余弦{cos:.2f}")
        if cov > 0:
            basis.append(f"词覆盖{cov:.2f}")
        if (ens or zhs) and sc < 0.5:
            xl, xbasis = xling_score(ens, zhs, dt, index["texts"][i])
            if xl > sc:
                sc = xl
                basis = [xbasis]
        # explicit author / year mention in the sentence
        fam = (r.get("authors") or [{}])[0].get("family", "") if r.get("authors") else ""
        if fam and fam.lower() in query.lower():
            sc += 0.18
            basis.append("句中提及作者")
        if r.get("year") and str(r["year"]) in query:
            sc += 0.08
            basis.append("句中提及年份")
        if r.get("lang") == detect_lang(query):
            sc += 0.02
        scored.append((sc, r, "; ".join(basis) or "无词面重合"))
    scored.sort(key=lambda x: -x[0])
    return scored[:topk]


# --------------------------------------------------------------------------
# citation planning
# --------------------------------------------------------------------------

def _insert_at(text, pos, frag):
    return text[:pos] + frag + text[pos:]


def plan_and_insert(blocks, lib, index, cfg):
    """Insert {{C:key}} placeholders. Returns (blocks_out, plan, gaps)."""
    thr = cfg.get("min_score", 0.17)
    max_per = cfg.get("max_citations_per_sentence", 2)
    do_merge_span = cfg.get("merge_span", True)
    plan, gaps = [], []
    out = []

    for bi, b in enumerate(blocks):
        text = b["text"]
        if b["kind"] in ("heading", "table"):
            out.append(dict(b))
            continue
        if b["kind"] == "caption":
            if re.search(r"(来源|数据来源|资料来源|adapted from|source:)", text, re.I):
                nt = _handle_text(text, bi, b, lib, index, cfg, "caption", plan, gaps)
                out.append({**b, "text": nt})
            else:
                out.append(dict(b))
            continue
        nt = _handle_text(text, bi, b, lib, index, cfg, b["kind"], plan, gaps)

        # 多句一引: consecutive sentences citing the same single source collapse
        if do_merge_span:
            nt = _merge_span(nt, plan, bi)
        out.append({**b, "text": nt})
    return out, plan, gaps


def _handle_text(text, bi, block, lib, index, cfg, kind, plan, gaps):
    thr = cfg.get("min_score", 0.17)
    claim_min = cfg.get("claim_min", 0.28)
    max_per = cfg.get("max_citations_per_sentence", 2)
    sents = split_sentences(text)
    inserts = []  # (pos, frag)
    for si, (s0, s1, sraw) in enumerate(sents):
        s_text = sraw
        if not PH_RE.search(s_text) and not find_markers(s_text):
            score, feats = claim_features(s_text)
            if score >= claim_min:  # only genuine claims are considered
                cands = rank_candidates(strip_markup(s_text), lib, index, topk=4)
                cands = [c for c in cands if c[0] >= thr]
                if cands:
                    chosen = _select(cands, max_per)
                    # clause-level anchoring
                    anchor_pos = _anchor_offset(s_text, chosen, lib, index, thr)
                    frag = "{{C:" + ",".join(r["key"] for _, r, _ in chosen) + "}}"
                    inserts.append((s0 + anchor_pos, frag))
                    plan.append({
                        "block": bi, "block_kind": kind, "sentence_index": si,
                        "sentence_id": f"B{bi:02d}S{si:02d}",
                        "sentence": strip_markup(s_text),
                        "claim_score": round(score, 3),
                        "need": need_level(score),
                        "features": {k: v for k, v in feats.items() if v},
                        "anchor": "clause_end" if anchor_pos < len(s_text.rstrip("。！？.!?")) else "sentence_end",
                        "inserted": [{"key": r["key"], "title": r.get("title"),
                                      "score": round(sc, 3), "basis": b} for sc, r, b in chosen],
                        "status": "inserted",
                    })
                elif score >= max(0.35, claim_min):
                    gaps.append({
                        "sentence_id": f"B{bi:02d}S{si:02d}",
                        "sentence": strip_markup(s_text),
                        "claim_score": round(score, 3),
                        "reason": "库内无条目达到匹配阈值，未插入引用以免编造来源",
                        "suggested_action": "人工补检索或补充文献库",
                    })
        elif PH_RE.search(s_text):
            plan.append({
                "block": bi, "block_kind": kind, "sentence_index": si,
                "sentence_id": f"B{bi:02d}S{si:02d}",
                "sentence": strip_markup(PH_RE.sub("", s_text)),
                "status": "pre_existing", "need": "n/a",
            })
    if not inserts:
        return text
    new = text
    for pos, frag in sorted(inserts, key=lambda x: -x[0]):
        new = _insert_at(new, pos, frag)
    return new


def _select(cands, max_per):
    """One primary citation; add a second only when it is comparably strong and
    genuinely different (一句多引), never as decoration."""
    chosen = [cands[0]]
    if max_per >= 2 and len(cands) > 1:
        sc0, r0, _ = cands[0]
        sc1, r1, _ = cands[1]
        if sc1 >= max(0.30, sc0 * 0.90) and jaccard(tokenize(r0.get("title", "")),
                                                     tokenize(r1.get("title", ""))) < 0.6:
            chosen.append(cands[1])
    return chosen


FINAL_PUNCT = "。！？.!?；;"


def _anchor_offset(s_text, chosen, lib, index, thr):
    """Where inside the sentence the marker goes.

    Default: end of sentence (before final punctuation).  If the sentence has
    several clauses and one clause is the real claim while others are framing,
    the marker is moved to the end of that clause.
    """
    body = s_text.rstrip()
    end = len(body)
    while end > 0 and body[end - 1] in FINAL_PUNCT + "”’）)":
        end -= 1
    clauses = split_clauses(body[:end])
    if len(clauses) < 2:
        return end
    scores = []
    for c0, c1, ctext in clauses:
        sc, _ = claim_features(ctext)
        scores.append((sc, c0, c1))
    best = max(scores, key=lambda x: x[0])
    total = sum(x[0] for x in scores)
    if best[0] >= 0.45 and best[0] >= total * 0.55 and best[2] < end:
        # only move if the chosen source also matches that clause better
        others = [x for x in scores if x[1] != best[1]]
        return best[2] if best[0] - max([x[0] for x in others] or [0]) >= 0.12 else end
    return end


CONT_CUE = re.compile(r"^\s*(?:此外|同时|另外|并且|而且|并|还|也|进一步|其次|再者|其|该|这|上述|"
                      r"基于此|在此基础上|与之相关|类似地|相比之下|另一方面|由此|其中)")


def _merge_span(text, plan, bi):
    """多句一引: a run of sentences that all draw on the same single source is
    covered by one marker on the last sentence of the run.

    Guarded: the later sentences must read as a continuation of the same point
    (此外/同时/进一步…), or the run must be long enough (≥3) to be a sustained
    discussion of that one work.  Two unrelated claims that happen to map to the
    same source are NOT silently collapsed.
    """
    sents = split_sentences(text)
    if len(sents) < 2:
        return text
    info = []
    for s0, s1, sraw in sents:
        ms = list(PH_RE.finditer(sraw))
        keys = [tuple(k.strip() for k in m.group(1).split(",")) for m in ms]
        info.append({"s0": s0, "s1": s1, "keys": keys, "raw": sraw})
    spans, runs = [], []
    i = 0
    while i < len(info):
        keys = info[i]["keys"]
        if len(keys) == 1 and len(keys[0]) == 1:
            j = i + 1
            while j < len(info) and info[j]["keys"] == keys:
                j += 1
            if j - i >= 2:
                sustained = (j - i) >= 3
                continued = all(CONT_CUE.match(info[k]["raw"].lstrip("。；; 　"))
                                for k in range(i + 1, j))
                if sustained or continued:
                    for k in range(i, j - 1):
                        seg = text[info[k]["s0"]:info[k]["s1"]]
                        m = PH_RE.search(seg)
                        if m:
                            spans.append((info[k]["s0"] + m.start(), info[k]["s0"] + m.end()))
                    runs.append((i, j - 1, keys[0][0]))
                i = j
                continue
        i += 1
    if not spans:
        return text
    new = text
    for a, b in sorted(spans, reverse=True):
        new = new[:a] + new[b:]
    # keep the audit trail: earlier sentence's insertion is absorbed by the run
    for (start_idx, last_idx, key) in runs:
        for p in plan:
            if p.get("block") != bi or p.get("status") != "inserted":
                continue
            if p.get("sentence_index") in range(start_idx, last_idx):
                p["status"] = "merged_span"
                p["note"] = f"与后文同源句子合并为一次引用（保留 {key} 于段末句）"
    return new


# --------------------------------------------------------------------------
# numbering
# --------------------------------------------------------------------------

def assign_numbers(blocks):
    """Order of first appearance -> {key: number}."""
    order = {}
    for b in blocks:
        for m in PH_RE.finditer(b["text"]):
            for k in m.group(1).split(","):
                k = k.strip()
                if k and k not in order:
                    order[k] = len(order) + 1
    return order


def collapse_ranges(nums, dash="-"):
    nums = sorted(set(nums))
    if len(nums) < 3:
        return ", ".join(str(n) for n in nums)
    groups, cur = [], [nums[0]]
    for n in nums[1:]:
        if n == cur[-1] + 1:
            cur.append(n)
        else:
            groups.append(cur)
            cur = [n]
    groups.append(cur)
    parts = []
    for g in groups:
        if len(g) >= 3:
            parts.append(f"{g[0]}{dash}{g[-1]}")
        else:
            parts.extend(str(x) for x in g)
    return ",".join(parts)


def render_citations(blocks, order, style="gb7714", lib_by_key=None, system=None):
    """Substitute placeholders with final in-text forms."""
    lib_by_key = lib_by_key or {}
    st = system or ("numeric" if style in ("gb7714", "ieee") else "author-year")
    out = []
    for b in blocks:
        t = b["text"]

        def rep(m):
            keys = [k.strip() for k in m.group(1).split(",") if k.strip()]
            if st == "numeric":
                nums = [order.get(k, 0) for k in keys]
                nums = [n for n in nums if n]
                return "[" + collapse_ranges(nums) + "]" if nums else "[?]"
            from ck_core import intext_key
            parts, zh = [], False
            for k in keys:
                r = lib_by_key.get(k)
                if r:
                    p = intext_key(r)
                    if r.get("lang") == "zh":
                        zh = True
                    parts.append(p.strip("（）()"))
            if not parts:
                return "[?]"
            if len(parts) == 1:
                return f"（{parts[0]}）" if zh else f"({parts[0]})"
            inner = ("；" if zh else "; ").join(parts)
            return f"（{inner}）" if zh else f"({inner})"
        out.append({**b, "text": PH_RE.sub(rep, t)})
    return out


def audit_existing(blocks, lib, index, thr=0.18):
    """Score citations that were already in the manuscript.

    A pre-existing marker is not assumed correct: the sentence it sits on is
    matched against the cited record the same way new insertions are.  Low
    scores are reported for human review rather than silently rewritten.
    """
    out = []
    for bi, b in enumerate(blocks):
        if b["kind"] in ("heading", "table", "caption"):
            continue
        for s0, s1, sraw in split_sentences(b["text"]):
            ms = list(PH_RE.finditer(sraw))
            if len(strip_markup(PH_RE.sub("", sraw))) < 15:
                continue
            if not ms:
                continue
            keys = [k.strip() for m in ms for k in m.group(1).split(",") if k.strip()]
            body = PH_RE.sub(" ", sraw)
            sc, _ = claim_features(body)
            cands = rank_candidates(strip_markup(body), lib, index, topk=8)
            score_of = {c[1]["key"]: c[0] for c in cands}
            worst_key, worst = None, 9.0
            for k in keys:
                v = score_of.get(k, 0.0)
                if v < worst:
                    worst_key, worst = k, v
            out.append({
                "block": bi, "sentence": strip_markup(body).strip(),
                "keys": keys, "claim_score": round(sc, 3),
                "worst_key": worst_key, "worst_score": round(worst, 3),
                "existing_score": {k: round(score_of.get(k, 0.0), 3) for k in keys},
                "flag": worst < thr,
            })
    return out
