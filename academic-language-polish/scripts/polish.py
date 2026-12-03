#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""academic-polish: deterministic guard for academic language polishing.

Design rule: every check here is rule-based and reproducible, so that an agent
spends model calls on judgement (which sentence to rewrite, why) and never on
bookkeeping (did a number vanish, did a hedge disappear, did a term drift).

Subcommands
    ingest   read /input, locate the source text, infer target genre/language/constraints
    terms    build / verify the termbase (auto-detect variants, abbreviations, drift)
    rows     emit sentence-aligned rows for the change log (mechanical fields filled)
    check    run all guards against work/polished.md, exit 2 when a hard flag fires
    package  assemble /app/output: polished text, change log, termbase, result.json
    selftest run seeded fixtures, assert the guards catch what they claim to catch

Only the Python standard library is used. No network access.
"""

import argparse
import csv
import difflib
import io
import hashlib
from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
import zipfile
from xml.etree import ElementTree

VERSION = "1.0.0"

try:  # keep CJK output readable even on a GBK console
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# --------------------------------------------------------------------------
# constants
# --------------------------------------------------------------------------

CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
LATIN_WORD = re.compile(r"[A-Za-z][A-Za-z'\-]*")

UNITS = {
    "mg", "g", "kg", "t", "kt", "Mt", "ug", "ng", "pg",
    "mm", "cm", "m", "km", "um", "nm", "ha", "m2", "m3",
    "mL", "ml", "L", "l", "uL", "dL",
    "s", "ms", "us", "ns", "min", "h", "d", "wk", "yr",
    "K", "C", "F", "Pa", "kPa", "MPa", "GPa", "bar", "atm",
    "Hz", "kHz", "MHz", "GHz", "V", "kV", "mV", "A", "mA", "W", "kW", "MW", "GW",
    "J", "kJ", "MJ", "cal", "kcal", "eV", "mol", "mmol", "umol", "M", "mM", "uM", "N",
    "rpm", "bp", "kb", "Da", "kDa", "ppm", "ppb", "dB", "lx", "lm", "Sv", "Gy",
    "px", "dpi", "GB", "MB", "KB", "TB", "kB",
}
UNITS_ZH = ["亿元", "万元", "元", "亩", "平方公里", "平方千米", "平方米", "立方米", "千米", "公里",
            "米", "厘米", "毫米", "吨", "千克", "公斤", "克", "毫克", "小时", "分钟", "秒", "天",
            "摄氏度", "兆帕", "千帕", "千伏", "千瓦", "兆瓦", "焦", "摩尔", "个百分点", "倍",
            "例", "名", "人", "家", "个", "项", "种", "次", "篇", "台", "辆", "标箱", "万标箱"]

ABBR_STOP = {"AI", "OK", "NO", "FIG", "TAB", "EQ", "REF", "ET", "AL", "VS", "EG", "IE",
             "IT", "IS", "OF", "AND", "THE", "OR", "TO", "IN", "BY", "ON", "AT", "AS"}

# protected spans: never touched by polishing, contents must survive byte for byte
PROTECT_PATTERNS = [
    ("fence", re.compile(r"```[\s\S]*?```")),
    ("display_math", re.compile(r"\$\$[\s\S]{1,2000}?\$\$")),
    ("bracket_math", re.compile(r"\\\[[\s\S]{1,2000}?\\\]")),
    ("paren_math", re.compile(r"\\\([\s\S]{1,2000}?\\\)")),
    ("inline_math", re.compile(r"(?<![\\$])\$(?!\s)[^$\n]{1,300}?(?<!\s)\$(?![0-9])")),
    ("inline_code", re.compile(r"`[^`\n]{1,300}`")),
    ("latex_cmd", re.compile(r"\\[A-Za-z@]+\*?(?:\[[^\]\n]{0,80}\])?(?:\{(?:[^{}]|\{[^{}]{0,200}\}){0,400}\})*")),
    ("url", re.compile(r"https?://[^\s)>\]]+")),
    ("doi", re.compile(r"\b10\.\d{4,9}/[^\s,;)\]]+")),
    ("email", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b")),
    ("html", re.compile(r"</?[A-Za-z][A-Za-z0-9\-]*(?:\s[^<>]{0,200})?/?>")),
]

SENT_END_ZH = "。！？；!?;"
ABBR_DOT = re.compile(r"\b(?:et al|e\.g|i\.e|Fig|Figs|Eq|Eqs|vs|No|Nos|cf|approx|Ref|Refs|Dr|Prof|Mr|Ms|St|Inc|Ltd|etc|resp|Tab)\.$", re.I)

CITE_PATTERNS = [
    ("bracket", re.compile(r"\[\s*\d+(?:\s*[-–—,]\s*\d+)*\s*\]")),
    ("cite_cmd", re.compile(r"\\cite[a-zA-Z]*\*?\s*(?:\[[^\]]*\])?\s*\{[^{}]*\}")),
    ("author_year", re.compile(r"\([A-Z][A-Za-z\-']+(?:\s+(?:et al\.?|and\s+[A-Z][A-Za-z\-']+))?,?\s*\d{4}[a-z]?\)")),
    ("zh_author", re.compile(r"[（(][\u4e00-\u9fff]{2,6}(?:等)?[,，]\s*\d{4}[a-z]?[)）]")),
]

XREF_PATTERNS = [
    (" fig", re.compile(r"\b(?:Figures?|Figs?\.?)\s*\d+(?:\.\d+)*[a-z]?(?:\s*[-–]\s*\d+[a-z]?)?", re.I)),
    ("tab", re.compile(r"\bTables?\s*\d+(?:\.\d+)*[a-z]?(?:\s*[-–]\s*\d+)?")),
    ("eq", re.compile(r"\b(?:Equations?|Eqs?\.?)\s*\(?\d+(?:\.\d+)*\)?")),
    ("sec", re.compile(r"\bSections?\s*\d+(?:\.\d+)*")),
    ("zh_fig", re.compile(r"图\s*\d+(?:[-–.]\d+)?[a-z]?")),
    ("zh_tab", re.compile(r"表\s*\d+(?:[-–.]\d+)?[a-z]?")),
    ("zh_eq", re.compile(r"(?:公式|式)\s*\(?\d+(?:\.\d+)?\)?")),
    ("zh_sec", re.compile(r"第\s*\d+\s*[章节]")),
    ("zh_app", re.compile(r"附录\s*[A-Z0-9]")),
    ("appendix", re.compile(r"\bAppendix\s+[A-Z0-9]\b", re.I)),
]

NUM_RE = re.compile(
    r"(?<![A-Za-z0-9_.])(?:\d{1,3}(?:,\d{3}){1,}|\d+)(?:\.\d+)?"
    r"(?:\s*[%‰])?(?:\s*[×x]\s*10\s*\^?\s*[-−]?\d+)?(?:\s*±\s*\d+(?:\.\d+)?)?"
)

HEADING_RE = re.compile(r"^(?:#{1,6}\s+\S|\\section\*?\{|\\subsection\*?\{|\d+(?:\.\d+)*\s+\S{1,40}$)")


ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets")
_LEX = {}


def LEX():
    """Lexicon loaded once per process; check() touches it per sentence."""
    if not _LEX:
        data = load_json(os.path.join(ASSETS, "lexicon.json"), {})
        _LEX.update(data if isinstance(data, dict) else {})
    return _LEX


# --------------------------------------------------------------------------
# small io helpers
# --------------------------------------------------------------------------

def read_text(path):
    if not path or not os.path.exists(path):
        return ""
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "utf-16", "latin-1"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def write_text(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def write_json(path, obj):
    write_text(path, json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=False))


def load_json(path, default=None):
    try:
        with io.open(path, encoding="utf-8-sig") as fh:
            return json.load(fh)
    except Exception:
        return default


def cjk_ratio(text):
    if not text:
        return 0.0
    cjk = len(CJK.findall(text))
    letters = len(LATIN_WORD.findall(text))
    return cjk / float(max(1, cjk + letters))


def norm_space(text):
    return re.sub(r"[ \t\u00a0]+", " ", text).strip()


def squote(text, n=90):
    text = norm_space(text)
    return text if len(text) <= n else text[: n - 1] + "…"


# --------------------------------------------------------------------------
# protected spans
# --------------------------------------------------------------------------

def protect(text):
    spans = []

    def stash(m):
        spans.append(m.group(0))
        return "\ue000%d\ue001" % (len(spans) - 1)

    masked = text
    for _name, pat in PROTECT_PATTERNS:
        masked = pat.sub(stash, masked)
    return masked, spans


def unprotect(text, spans):
    def back(m):
        idx = int(m.group(1))
        return spans[idx] if 0 <= idx < len(spans) else m.group(0)

    return re.sub(r"\ue000(\d+)\ue001", back, text)


def compare_protected(orig_spans, pol_spans):
    """Return (status, detail). status in intact | reordered | changed | missing."""
    if len(orig_spans) != len(pol_spans):
        return "changed", "原文 %d 个受保护片段，改文 %d 个" % (len(orig_spans), len(pol_spans))
    if orig_spans == pol_spans:
        return "intact", ""
    if sorted(orig_spans) == sorted(pol_spans):
        return "reordered", "片段内容一致但顺序变化"
    diff = [(a, b) for a, b in zip(orig_spans, pol_spans) if a != b]
    return "changed", "首个差异：%s → %s" % (squote(diff[0][0], 50), squote(diff[0][1], 50))


# --------------------------------------------------------------------------
# sentence segmentation + alignment
# --------------------------------------------------------------------------

def split_paragraphs(text):
    parts = re.split(r"\n\s*\n", text.replace("\r\n", "\n"))
    return [p for p in (p.strip("\n") for p in parts) if p.strip()]


def split_sentences(para):
    """Mixed zh/en splitter. Semicolons count as boundaries (finer change-log rows)."""
    out, buf = [], []
    i, n = 0, len(para)
    while i < n:
        ch = para[i]
        buf.append(ch)
        if ch in SENT_END_ZH:
            out.append("".join(buf))
            buf = []
        elif ch == ".":
            nxt = para[i + 1] if i + 1 < n else ""
            tail = "".join(buf).strip()
            if (nxt == "" or nxt.isspace() or nxt in "”\"'") and not ABBR_DOT.search(tail):
                # avoid splitting decimals: 3.14 handled by lookahead below
                if i + 1 < n and para[i + 1] == " " and i + 2 < n and not (
                        para[i + 2].isupper() or para[i + 2] in "“\"'(["):
                    buf.append(" ")
                    i += 1
                else:
                    out.append("".join(buf))
                    buf = []
        i += 1
    if "".join(buf).strip():
        out.append("".join(buf))
    return [s.strip() for s in out if s.strip()]


def sent_records(text):
    """[(para_idx, sent_idx_in_para, section, sentence)]"""
    recs, section = [], ""
    for p_idx, para in enumerate(split_paragraphs(text)):
        first = para.strip().split("\n")[0].strip()
        if HEADING_RE.match(first) and len(first) <= 80:
            section = first.lstrip("# ").strip()
            body = "\n".join(para.strip().split("\n")[1:]).strip()
            if not body:
                continue
            para = body
        for s_idx, sent in enumerate(split_sentences(para)):
            recs.append((p_idx, s_idx, section, sent))
    return recs


def align_sentences(src, dst):
    """Align two sentence lists.

    Returns a list of {"i": [src idx], "j": [dst idx]}; either side may hold
    several sentences, because polishing routinely splits one sentence into two
    or merges two into one, and the change log should show that as one edit.
    """
    a = [re.sub(r"\s+", "", s).lower() for s in src]
    b = [re.sub(r"\s+", "", s).lower() for s in dst]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    pairs = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                pairs.append({"i": [i1 + k], "j": [j1 + k]})
        elif tag == "replace":
            la, lb = i2 - i1, j2 - j1
            for k in range(max(la, lb)):
                pairs.append({"i": [i1 + k] if k < la else [],
                              "j": [j1 + k] if k < lb else []})
        elif tag == "delete":
            for k in range(i1, i2):
                pairs.append({"i": [k], "j": []})
        elif tag == "insert":
            for k in range(j1, j2):
                pairs.append({"i": [], "j": [k]})

    # fold neighbouring fragments of one editorial move into a single row
    merged, k = [], 0
    while k < len(pairs):
        cur = pairs[k]
        while k + 1 < len(pairs):
            nxt = pairs[k + 1]
            if cur["j"] and nxt["i"] and not nxt["j"] and len(cur["i"]) == 1:
                break
            if cur["i"] and nxt["j"] and not nxt["i"]:
                cur = {"i": cur["i"], "j": cur["j"] + nxt["j"]}
                k += 1
                continue
            if cur["j"] and nxt["i"] and not nxt["j"]:
                cur = {"i": cur["i"] + nxt["i"], "j": cur["j"]}
                k += 1
                continue
            if not cur["i"] and nxt["i"] and not nxt["j"]:
                cur = {"i": nxt["i"], "j": cur["j"]}
                k += 1
                continue
            break
        merged.append(cur)
        k += 1
    return merged


# --------------------------------------------------------------------------
# invariant extraction
# --------------------------------------------------------------------------

def _unit_after(text, end):
    m = re.match(r"\s*([A-Za-z\u03bc\u00b5°µ]+)", text[end:])
    if m and m.group(1) in UNITS:
        return m.group(1)
    for u in UNITS_ZH:
        if text[end:].lstrip().startswith(u):
            return u
    return ""


SENTINEL = re.compile("\ue000\\d+\ue001")


def strip_sentinels(text):
    """Placeholder digits are bookkeeping, not data."""
    return SENTINEL.sub(" ", text)


def numbers(text):
    """Normalised numeric tokens with optional unit, as a multiset.

    Thousands separators (1,248 / 1 248 / 1\u202f248) collapse to one form so that a
    pure formatting change is not reported as a lost value; the digits themselves
    must still match.
    """
    text = strip_sentinels(text)
    text = re.sub(r"(?<=\d)[,\s\u00a0\u2009\u202f](?=\d{3}(?!\d))", "", text)
    out = []
    for m in NUM_RE.finditer(text):
        tok = m.group(0)
        tok = unicodedata.normalize("NFKC", tok).replace(" ", "")
        tok = tok.replace("×10^", "e").replace("x10^", "e").replace("−", "-")
        if re.match(r"^\d{1,3}(,\d{3})+", tok):
            tok = tok.replace(",", "")
        prefix = re.search(r"(<=|>=|[<>≤≥=])\s*$", text[:m.start()])
        sign = re.search(r"(?<![\w.])([+−-])$", text[:m.start()])
        if sign:
            tok = sign.group(1).replace("−", "-") + tok
            prefix = re.search(r"(<=|>=|[<>≤≥=])\s*$", text[:sign.start()])
        if prefix:
            tok = prefix.group(1).replace("<=", "≤").replace(">=", "≥") + tok
        unit = _unit_after(text, m.end())
        out.append(tok + ("|" + unit if unit else ""))
    return out


def find_all(patterns, text):
    text = strip_sentinels(text)
    out = []
    for name, pat in patterns:
        for m in pat.finditer(text):
            out.append(re.sub(r"\s+", "", m.group(0)))
    return out


def cites(text):
    return find_all(CITE_PATTERNS, text)


def xrefs(text):
    return find_all(XREF_PATTERNS, text)


def xref_keys(text):
    """Preserve reference kind, label, order within ranges, and panel suffix."""
    kinds = {"zh_fig": "fig", "zh_tab": "tab", "zh_eq": "eq",
             "zh_sec": "sec", "zh_app": "appendix"}
    keys = []
    text = strip_sentinels(unicodedata.normalize("NFKC", text))
    for name, pattern in XREF_PATTERNS:
        for match in pattern.finditer(text):
            label = re.search(r"\d[\d.a-z–-]*(?:\s*[-–]\s*\d[\d.a-z]*)?$|[A-Z]$",
                              match.group().rstrip("章节)）"), re.I)
            if label:
                category = kinds.get(name, name.strip())
                value = re.sub(r"\s+", "", label.group()).casefold().replace("–", "-")
                keys.append(f"{category}:{value}")
    return keys


def negation_count(text):
    lex = LEX()
    count = 0
    for item in lex.get("zh", {}).get("negation", []):
        count += text.count(item)
    for item in lex.get("en", {}).get("negation", []):
        count += len(re.findall(r"(?<![A-Za-z])" + re.escape(item) + r"(?![A-Za-z])", text, re.I))
    return count


def hedges(text, lang):
    lex = LEX()
    table = lex.get(lang, {}).get("hedge", [])
    found, taken = [], []
    lowered = text.lower()
    for item in sorted(table, key=lambda x: -len(x["term"])):
        term = item["term"].lower()
        start = 0
        while True:
            idx = lowered.find(term, start)
            if idx < 0:
                break
            end = idx + len(term)
            if any(a <= idx < b or a < end <= b for a, b in taken):
                start = idx + 1
                continue
            starts_at_word = not (lang == "en" and idx > 0 and lowered[idx - 1].isalpha())
            ends_at_word = not (lang == "en" and end < len(lowered) and lowered[end].isalpha())
            if starts_at_word and ends_at_word:
                found.append({"term": item["term"], "level": item["level"], "at": idx})
                taken.append((idx, end))
            start = idx + 1
    return sorted(found, key=lambda x: x["at"])


def max_hedge_level(items):
    return max([i["level"] for i in items], default=-1)


def modal_set(text):
    lex = LEX()
    zh = {w for w in lex.get("zh", {}).get("modal", []) if w in text}
    en = {w for w in lex.get("en", {}).get("modal", [])
          if re.search(r"(?<![A-Za-z])" + re.escape(w) + r"(?![A-Za-z])", text, re.I)}
    return zh | en


# --------------------------------------------------------------------------
# terminology
# --------------------------------------------------------------------------

def _singular(word):
    w = word.lower()
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith(("ses", "xes", "ches", "shes")) and len(w) > 4:
        return w[:-2]
    if w.endswith("s") and not w.endswith("ss") and len(w) > 3:
        return w[:-1]
    return w


ZH_FUNC = set("的了和与在是为对从其以而及等这那有很大小多少种个我你他她它着过地得之所可将会能需再又也很更最不无未把被让给还并且则即使但或如因由")


def zh_term_candidates(text, min_len=3, max_len=6, min_freq=2):
    """Repeated maximal CJK n-grams, function-word edges removed.

    Only a draft: the termbase a human would sign off is shorter and cleaner.
    """
    counts = {}
    for run in re.findall(r"[\u4e00-\u9fff]{2,}", text):
        for L in range(min_len, min(max_len, len(run)) + 1):
            for i in range(len(run) - L + 1):
                g = run[i:i + L]
                if g[0] in ZH_FUNC or g[-1] in ZH_FUNC:
                    continue
                counts[g] = counts.get(g, 0) + 1
    cands = {k: v for k, v in counts.items() if v >= min_freq}
    if len(cands) > 400:  # keep the scan bounded on long manuscripts
        cands = dict(sorted(cands.items(), key=lambda kv: -kv[1])[:400])
    keep = []
    for k, v in sorted(cands.items(), key=lambda kv: (-len(kv[0]), -kv[1])):
        if any(k in longer and cands[longer] >= v for longer in keep):
            continue
        keep.append(k)
    return sorted(((k, cands[k]) for k in keep), key=lambda kv: (-kv[1], -len(kv[0])))[:25]


def auto_terms(text, zh=True):
    """Heuristic candidate termbase: abbreviation definitions + spelling variants."""
    result = {"abbreviations": [], "variants": [], "hyphen_pairs": []}

    defs = {}
    for m in re.finditer(r"([A-Z][A-Za-z\-]+(?:\s+[A-Za-z\-]+){0,6})\s*[（(]\s*([A-Z]{2,10})\s*[)）]", text):
        exp, ab = m.group(1).strip(), m.group(2)
        if ab in ABBR_STOP or len(ab) < 2:
            continue
        defs.setdefault(ab, set()).add(exp)
    for m in re.finditer(r"([A-Z]{2,10})\s*[（(]\s*([\u4e00-\u9fff][\u4e00-\u9fffA-Za-z\- ]{1,38})\s*[)）]", text):
        ab, exp = m.group(1), m.group(2).strip()
        if ab in ABBR_STOP:
            continue
        defs.setdefault(ab, set()).add(exp)
    for ab, exps in defs.items():
        result["abbreviations"].append({
            "abbr": ab,
            "expansions": sorted(exps),
            "consistent": len(exps) == 1,
            "first_at": text.find(ab),
        })
    result["abbreviations"].sort(key=lambda x: x["first_at"])

    # English spelling variants: case / hyphen / plural
    groups = {}
    for m in re.finditer(r"[A-Za-z][A-Za-z\-]{2,}", text):
        w = m.group(0)
        key = _singular(w.replace("-", ""))
        groups.setdefault(key, {}).setdefault(w, 0)
        groups[key][w] += 1
    for key, forms in groups.items():
        if len(forms) >= 2 and sum(forms.values()) >= 3:
            result["variants"].append({
                "key": key,
                "forms": sorted(forms.items(), key=lambda kv: -kv[1]),
            })

    # hyphen vs space: "risk-propagation" vs "risk propagation"
    for m in re.finditer(r"\b([A-Za-z]{3,})-([A-Za-z]{3,})\b", text):
        a, b = m.group(1), m.group(2)
        spaced = len(re.findall(r"\b%s\s+%s\b" % (re.escape(a), re.escape(b)), text, re.I))
        hyphen = len(re.findall(r"\b%s-%s\b" % (re.escape(a), re.escape(b)), text, re.I))
        if spaced >= 1 and hyphen >= 1:
            entry = {"a": a, "b": b, "hyphen": hyphen, "spaced": spaced}
            if entry not in result["hyphen_pairs"]:
                result["hyphen_pairs"].append(entry)

    result["variants"].sort(key=lambda x: -sum(c for _, c in x["forms"]))
    result["zh_candidates"] = [{"term": t, "freq": c} for t, c in zh_term_candidates(text)] if zh else []
    return result


def load_termbase_draft(path):
    rows = []
    with io.open(path, encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            canon = (row.get("canonical") or "").strip()
            if canon:
                rows.append({"canonical": canon,
                             "variants": [v.strip() for v in re.split(r"[;；|]", row.get("variants") or "") if v.strip()],
                             "abbr": (row.get("abbr") or "").strip(),
                             "definition": (row.get("definition") or "").strip(),
                             "note": (row.get("note") or "").strip() or "未经人工确认"})
    return rows


def load_termbase(work):
    path = os.path.join(work, "termbase.csv")
    if not os.path.exists(path):
        return []
    rows = []
    with io.open(path, encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            canon = (row.get("canonical") or "").strip()
            if not canon:
                continue
            rows.append({
                "canonical": canon,
                "variants": [v.strip() for v in re.split(r"[;；|]", row.get("variants") or "") if v.strip()],
                "abbr": (row.get("abbr") or "").strip(),
                "definition": (row.get("definition") or "").strip(),
                "note": (row.get("note") or "").strip(),
            })
    return rows


def term_violations(text, termbase):
    """Occurrences of non-canonical variants, plus canonical forms missing from the text."""
    out, missing = [], []
    for row in termbase:
        canon = row["canonical"]
        if canon not in text and not any(v in text for v in row["variants"]):
            missing.append(canon)
        for v in row["variants"]:
            if v == canon:
                continue
            for m in re.finditer(re.escape(v), text):
                out.append({"term": canon, "used": v, "at": m.start(), "context": squote(text[max(0, m.start() - 30): m.start() + 40], 70)})
    return out, missing


# --------------------------------------------------------------------------
# style checks
# --------------------------------------------------------------------------

def style_flags(text, lang, genre):
    lex = LEX()
    flags = []

    def add(rule, sev, msg, evidence=""):
        flags.append({"rule": rule, "severity": sev, "message": msg, "evidence": squote(evidence, 80)})

    if lang == "zh":
        for s in split_sentences(text):
            plain = re.sub(r"\s+", "", s)
            if len(CJK.findall(plain)) > 80:
                add("R10", "soft", "中文长句 %d 字，建议按逻辑切分" % len(CJK.findall(plain)), s)
        for w in lex.get("zh", {}).get("colloquial", []):
            if w in text:
                add("R12", "soft", "口语/程度词「%s」（%d 处）" % (w, text.count(w)), w)
        # absolutes already covered by a hedge span (e.g. 一定 inside 在一定程度上) are not absolutes
        hspans = [(h["at"], h["at"] + len(h["term"])) for h in hedges(text, "zh")]
        for w in lex.get("zh", {}).get("absolute", []):
            c = sum(1 for m in re.finditer(re.escape(w), text)
                    if not any(a <= m.start() < b for a, b in hspans))
            if c:
                add("R12", "soft", "绝对化词「%s」%d 处，核对是否有证据支撑" % (w, c), w)
        for item in lex.get("zh_redundant", []):
            if item["pattern"] in text:
                add("R14", "soft", "冗余/名词化：%s → %s" % (item["pattern"], item["fix"]), item["pattern"])
        # mixed punctuation
        bad = re.findall(r"[\u4e00-\u9fff][,;:!?](?:\s|$)", text)
        if bad:
            add("R8", "soft", "中文语境使用半角标点 %d 处" % len(bad), bad[0])
        # full-width punctuation only counts as misplaced when Latin text continues after it;
        # a Chinese sentence may legitimately end right after a variable or acronym ("…指数 R。")
        bad2 = re.findall(r"[A-Za-z]{2,}[，。；：！？](?=\s*[A-Za-z]{2,})", text)
        if bad2:
            add("R8", "soft", "英文语境使用全角标点 %d 处" % len(bad2), bad2[0])
        if "%" in text and "％" in text:
            add("R8", "soft", "百分号全半角混用")
        heads = set(re.findall(r"图\s?\d+", text)) | set(re.findall(r"表\s?\d+", text))
        if any(" " in h for h in heads) and any(" " not in h for h in heads):
            add("R8", "soft", "图表编号「图 3 / 图3」写法不一致", sorted(heads)[0])
    else:
        for s in split_sentences(text):
            words = len(LATIN_WORD.findall(s))
            if words > 45:
                add("R10", "soft", "英文长句 %d 词，建议拆分" % words, s)
        low = text.lower()
        for item in lex.get("chinglish", []):
            if item["pattern"] in low:
                add("R11", "soft", "直译腔：%s → %s" % (item["pattern"], item["fix"]), item["pattern"])
        for w in lex.get("en", {}).get("colloquial", []):
            if re.search(r"(?<![A-Za-z])" + re.escape(w) + r"(?![A-Za-z])", low):
                add("R12", "soft", "非正式用词「%s」" % w, w)
        for w in lex.get("en", {}).get("nominalization", []):
            if w in low:
                add("R14", "soft", "名词化冗余：%s" % w, w)
        for w in lex.get("en", {}).get("absolute", []):
            c = len(re.findall(r"(?<![A-Za-z])" + re.escape(w) + r"(?![A-Za-z])", low))
            if c >= 2 and w in ("all", "every", "any", "only", "none", "no"):
                add("R12", "soft", "绝对量化词「%s」%d 处" % (w, c), w)
        if re.search(r"\s[,.;:](?=\s|$)", text):
            add("R8", "soft", "标点前多余空格")
        if re.search(r"[A-Za-z],\s?[A-Za-z]", text) and re.search(r"[A-Za-z]\s+and\s+", text):
            pass  # serial comma handled by editorial choice, not flagged
        if re.search(r"\s{2,}", text):
            add("R8", "soft", "连续空格")

    # connective density (both languages)
    total = max(1, len(re.sub(r"\s+", "", text)))
    hits = 0
    for w in lex.get(lang, {}).get("connective", []):
        if lang == "en":
            hits += len(re.findall(r"(?<![A-Za-z])" + re.escape(w) + r"(?![A-Za-z])", text, re.I))
        else:
            hits += text.count(w)
    if hits and hits / (total / 1000.0) > 12:
        add("R13", "soft", "衔接词密度偏高（%.1f/千字），可删冗余转折" % (hits / (total / 1000.0)))

    # first-person consistency
    fps = lex.get(lang, {}).get("first_person", [])
    used = [w for w in fps if (w in text if lang == "zh" else re.search(r"(?<![A-Za-z])" + re.escape(w) + r"(?![A-Za-z])", text, re.I))]
    if len(used) > 1:
        add("R9", "soft", "第一人称混用：%s" % "、".join(used))

    # genre-specific limits
    rules = lex.get("genre_rules", {}).get(genre or "", {})
    if "max_words" in rules:
        n = len(LATIN_WORD.findall(text))
        if n > rules["max_words"]:
            add("R16", "soft", "超出体裁词数上限：%d > %d" % (n, rules["max_words"]))
    if "max_chars" in rules:
        n = len(CJK.findall(text))
        if n > rules["max_chars"]:
            add("R16", "soft", "超出体裁字数上限：%d > %d" % (n, rules["max_chars"]))
    return flags


# --------------------------------------------------------------------------
# ingest
# --------------------------------------------------------------------------

TEXT_KEYS = ("source_text", "source", "manuscript", "draft", "original", "original_text",
             "input_text", "text", "content", "paper_text", "paragraph", "原文", "text_to_polish")
CONTRACT_KEYS = ("output_contract", "contract", "required_outputs", "deliverables", "outputs", "expected_output")


def walk_strings(obj, path=""):
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            for item in walk_strings(v, path + "/" + str(k)):
                yield item
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            for item in walk_strings(v, path + "/%d" % i):
                yield item


def find_key(obj, names, depth=0):
    if depth > 6:
        return None, None
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in names:
                return k, v
        for v in obj.values():
            k, found = find_key(v, names, depth + 1)
            if found is not None:
                return k, found
    elif isinstance(obj, list):
        for v in obj:
            k, found = find_key(v, names, depth + 1)
            if found is not None:
                return k, found
    return None, None


def detect_genre(blob):
    b = blob.lower()
    table = [
        ("journal_abstract", ["abstract", "摘要", "keywords", "关键词"]),
        ("grant_proposal", ["grant", "proposal", "基金", "申请书", "立项依据", "研究方案"]),
        ("response_to_reviewers", ["reviewer", "rebuttal", "审稿", "回复意见", "response to"]),
        ("thesis_chapter", ["thesis", "学位论文", "本章", "chapter", "第章"]),
        ("journal_section", ["introduction", "methods", "results", "discussion", "引言", "方法", "结果", "讨论"]),
    ]
    for name, keys in table:
        if any(k in b for k in keys):
            return name
    return "journal_section"


def detect_target_lang(blob, src_lang):
    b = blob.lower()
    if any(k in b for k in ["译成英文", "译为英文", "英文摘要", "translate into english", "english version", "in english"]):
        return "en"
    if any(k in b for k in ["译成中文", "译为中文", "中文摘要", "translate into chinese", "in chinese"]):
        return "zh"
    return src_lang


def manuscript_source(case, input_dir, task):
    root = Path(input_dir)
    suffixes = {".txt", ".md", ".markdown", ".tex"}
    suffixes.add(".docx")
    path_keys = ("manuscript_path", "source_path", "document_path", "draft_path", "source_file", "manuscript_file")
    def from_path(raw):
        path = root / raw
        if path.suffix.lower() in suffixes and path.is_file():
            if path.suffix.lower() == ".docx":
                try:
                    with zipfile.ZipFile(path) as archive:
                        body = ElementTree.fromstring(archive.read("word/document.xml"))
                    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
                    paragraphs = ("".join(t.text or "" for t in node.iter(ns + "t"))
                                  for node in body.iter(ns + "p"))
                    return "\n\n".join(p for p in paragraphs if p.strip()), str(path)
                except (OSError, KeyError, zipfile.BadZipFile, ElementTree.ParseError):
                    return "", str(path)
            return read_text(path), str(path)
        return "", str(path)

    # Never use contract descriptions, instructions, or example outputs as manuscript prose.
    scopes = [case] + [case[k] for k in ("input", "inputs", "materials", "data")
                       if isinstance(case.get(k), dict)]
    for scope in scopes:
        for key in (*path_keys, *TEXT_KEYS):
            value = scope.get(key)
            if isinstance(value, dict):
                for subkey in ("path", "local_path", "file", "filename", "text", "content"):
                    if isinstance(value.get(subkey), str):
                        if subkey in ("path", "local_path", "file", "filename"):
                            return from_path(value[subkey])
                        value = value[subkey]
                        break
            if not isinstance(value, str) or not value.strip():
                continue
            value = value.strip()
            if key in path_keys or ("\n" not in value and len(value) < 512 and Path(value).suffix.lower() in suffixes):
                return from_path(value)
            return value, key
    for descriptor in case.get("materials", []) if isinstance(case.get("materials"), list) else []:
        if not isinstance(descriptor, dict):
            continue
        role = str(descriptor.get("role") or descriptor.get("type") or "").casefold()
        if role not in {"manuscript", "draft", "source_text", "document", "primary"}:
            continue
        for name in ("path", "local_path", "file", "filename"):
            if isinstance(descriptor.get(name), str):
                text, key = from_path(descriptor[name])
                if text:
                    return text, key
    files = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in suffixes
                   and p.name.lower() not in {"task.md", "readme.md", "instructions.md"})
    if len(files) == 1:
        return from_path(files[0].resolve())
    labelled = re.search(r"(?im)^\s*(?:#{1,6}\s*)?(?:原文|待润色原文|source text|manuscript)\s*[：:]\s*\n?(.+?)(?=\n#{1,6}\s|\Z)", task, re.S)
    if labelled and not files and not labelled.group(1).lstrip().startswith(chr(96) * 3):
        return labelled.group(1).strip(), "task.md:manuscript"
    # Some cases carry a manuscript directly in a fenced text block in the brief.
    fences = re.findall(r"```(?:text|markdown|md|tex)?[ \t]*\n(.*?)```", task, re.S | re.I)
    return (fences[0], "task.md:fence") if len(fences) == 1 and not files else ("", "")


def contract_names(contract):
    if isinstance(contract, dict):
        if isinstance(contract.get("properties"), dict):
            return list(dict.fromkeys([*contract["properties"], *contract.get("required", [])]))
        for key in ("fields", "required_fields", "required"):
            if isinstance(contract.get(key), (dict, list)):
                return contract_names(contract[key])
        return list(contract)
    fields = []
    for item in contract if isinstance(contract, list) else []:
        if isinstance(item, str):
            fields.append(item)
        elif isinstance(item, dict):
            name = item.get("name") or item.get("key") or item.get("field")
            fields.extend([name] if isinstance(name, str) else item.keys())
    return list(dict.fromkeys(fields))


def contract_properties(contract):
    if isinstance(contract, dict):
        fields = contract.get("properties", contract.get("fields", contract))
    else:
        fields = contract
    if isinstance(fields, dict):
        return fields
    properties = {}
    for item in fields if isinstance(fields, list) else []:
        if isinstance(item, dict):
            name = item.get("name") or item.get("key") or item.get("field")
            if isinstance(name, str):
                properties[name] = item
            else:
                properties.update(item)
    return properties


def ingest(input_dir, work):
    os.makedirs(work, exist_ok=True)
    case_path = os.path.join(input_dir, "case.json")
    task_path = os.path.join(input_dir, "task.md")
    case = load_json(case_path, {}) or {}
    task_md = read_text(task_path).replace("\r\n", "\n").replace("\r", "\n")

    case_id = case.get("case_id", case.get("id", case.get("caseId", "unknown")))
    constraint_blob = json.dumps({k: v for k, v in case.items() if k not in ("source_text", "text", "content")},
                                 ensure_ascii=False)
    blob = task_md + "\n" + constraint_blob

    src, key_used = manuscript_source(case, input_dir, task_md)
    src = src.replace("\r\n", "\n").strip()
    _k, contract = find_key(case, set(CONTRACT_KEYS))
    contract_fields = contract_names(contract)

    src_lang = "zh" if cjk_ratio(src) > 0.15 else "en"
    target_lang = detect_target_lang(blob, src_lang)
    genre = detect_genre(blob + "\n" + src[:1200])
    if genre == "journal_abstract":
        genre = "journal_abstract_" + target_lang
    meta = {
        "case_id": case_id,
        "source_key": key_used,
        "source_lang": src_lang,
        "target_lang": target_lang,
        "genre": genre,
        "contract_fields": contract_fields,
        "contract": contract,
        "constraints": [ln.strip() for ln in blob.splitlines()
                        if re.search(r"(不改|保留|必须|不得|字以内|词以内|不超过|限制|max|must|keep|retain)", ln, re.I)][:25],
        "source_chars": len(src),
        "source_sentences": len(sent_records(src)),
        "input_files": sorted(os.listdir(input_dir)) if os.path.isdir(input_dir) else [],
        "extraction_warnings": [],
    }
    if not src:
        meta["extraction_warnings"].append("未能从输入中定位原文；请手工把原文写入 work/source.txt")
    if not contract_fields:
        meta["extraction_warnings"].append("未发现 output_contract，使用默认字段集")

    write_text(os.path.join(work, "source.txt"), src)
    write_text(os.path.join(work, "polished.md"), src)  # seed so package never fails
    write_json(os.path.join(work, "meta.json"), meta)
    write_json(os.path.join(work, "invariants.json"), {
        "numbers": numbers(src),
        "citations": cites(src),
        "xrefs": xrefs(src),
        "protected": protect(src)[1],
        "hedges": [h["term"] for h in hedges(src, src_lang)],
    })
    auto = auto_terms(src)
    write_json(os.path.join(work, "terms.auto.json"), auto)
    write_draft_termbase(work, auto)

    print("case_id      : %s" % case_id)
    print("source       : %s (%d chars, %d sentences)" % (key_used, len(src), meta["source_sentences"]))
    print("lang         : %s -> %s" % (src_lang, meta["target_lang"]))
    print("genre        : %s" % meta["genre"])
    print("contract     : %s" % (", ".join(contract_fields) if contract_fields else "(default set)"))
    print("numbers      : %d unique tokens" % len(set(numbers(src))))
    print("citations    : %d | xrefs: %d | protected: %d"
          % (len(cites(src)), len(xrefs(src)), len(protect(src)[1])))
    print("abbr/variants: %d / %d | hyphen pairs: %d"
          % (len(auto["abbreviations"]), len(auto["variants"]), len(auto["hyphen_pairs"])))
    for w in meta["extraction_warnings"]:
        print("WARN         : %s" % w)
    if auto.get("zh_candidates"):
        print("term hints   : %s" % ", ".join(c["term"] for c in auto["zh_candidates"][:6]))
    print("next         : 1) 写 work/termbase.csv（参考 work/termbase.draft.csv）"
          " 2) 分批润色写入 work/polished.md 3) 跑 check")
    return meta


# --------------------------------------------------------------------------
# rows + check
# --------------------------------------------------------------------------

def build_rows(work):
    src = read_text(os.path.join(work, "source.txt"))
    pol = read_text(os.path.join(work, "polished.md"))
    meta = load_json(os.path.join(work, "meta.json"), {})
    lang = meta.get("source_lang", "zh")
    out_lang = meta.get("target_lang") or lang
    srec, prec = sent_records(src), sent_records(pol)
    pairs = align_sentences([r[3] for r in srec], [r[3] for r in prec])
    rows, prev_sec = [], ""
    for n, pair in enumerate(pairs, 1):
        ii, jj = pair["i"], pair["j"]
        o = " ".join(srec[i][3] for i in ii)
        p = " ".join(prec[j][3] for j in jj)
        sec = srec[ii[0]][2] if ii else (prec[jj[0]][2] if jj else prev_sec)
        prev_sec = sec or prev_sec
        ratio = difflib.SequenceMatcher(None, o, p, autojunk=False).ratio() if o and p else 0.0
        rows.append({
            "id": n,
            "orig_index": ii[0] if ii else -1,
            "pol_index": jj[0] if jj else -1,
            "p": (srec[ii[0]][0] + 1) if ii else -1,
            "s": (srec[ii[0]][1] + 1) if ii else -1,
            "span": {"orig": len(ii), "pol": len(jj)},
            "section": sec,
            "orig": o,
            "pol": p,
            "similarity": round(ratio, 3),
            "types": [],
            "rules": [],
            "evidence": "",
            "reason": "",
            "meaning_impact": "无",
            "verdict": "改" if o and p and ratio < 1.0 else ("新增" if not o else ("删除" if not p else "未改")),
            "hedge_in": max_hedge_level(hedges(o, lang)),
            "hedge_out": max_hedge_level(hedges(p, out_lang)),
        })
    return rows


def check(work, max_flags=60, prev=None):
    src = read_text(os.path.join(work, "source.txt"))
    pol = read_text(os.path.join(work, "polished.md"))
    meta = load_json(os.path.join(work, "meta.json"), {})
    lang = meta.get("source_lang", "zh")
    out_lang = meta.get("target_lang") or lang
    genre = meta.get("genre", "journal_section")
    termbase = load_termbase(work)
    termbase_is_draft = False
    if not termbase and os.path.exists(os.path.join(work, "termbase.draft.csv")):
        termbase = load_termbase_draft(os.path.join(work, "termbase.draft.csv"))
        termbase_is_draft = True

    sm, sspans = protect(src)
    pm, pspans = protect(pol)
    pstatus, pdetail = compare_protected(sspans, pspans)

    n_src, n_pol = numbers(sm), numbers(pm)
    c_src, c_pol = cites(sm), cites(pm)

    def delta(a, b):
        from collections import Counter
        ca, cb = Counter(a), Counter(b)
        return sorted((ca - cb).elements()), sorted((cb - ca).elements())

    def to_keys(items):
        """In a translation the surface form legitimately changes (图3 -> Fig. 3,
        （张三，2020） -> (Zhang, 2020)); identity is then the number, not the spelling."""
        out = []
        for it in items:
            nums = re.findall(r"\d+", it)
            out.append("|".join(nums) if nums else re.sub(r"\s+", "", it).lower())
        return out

    translating = out_lang != lang
    miss_n, add_n = delta(n_src, n_pol)
    miss_c, add_c = delta(to_keys(c_src), to_keys(c_pol)) if translating else delta(c_src, c_pol)
    x_src, x_pol = xref_keys(sm), xref_keys(pm)
    miss_x, add_x = delta(x_src, x_pol)

    rows = build_rows(work)
    flags = []

    def flag(rule, sev, msg, o="", p="", row=None):
        flags.append({"rule": rule, "severity": sev, "message": msg,
                      "orig": squote(o), "pol": squote(p),
                      "row": row["id"] if row else None,
                      "section": row["section"] if row else ""})

    if pstatus in ("changed", "missing"):
        flag("R0", "hard", "受保护片段（公式/命令/代码/链接）被改动：" + pdetail)
    elif pstatus == "reordered":
        flag("R0", "soft", "受保护片段顺序变化：" + pdetail)
    # a number that only lived inside a lost citation is already reported by R2
    miss_n = [m for m in miss_n if not any(m.split("|")[0] in c for c in miss_c)] if miss_c else miss_n
    if miss_n:
        flag("R1", "hard", "数字或单位在改文中消失：%s" % ", ".join(miss_n[:8]))
    if add_n:
        flag("R1", "hard", "改文出现原文没有的数字：%s" % ", ".join(add_n[:8]))
    if miss_c:
        flag("R2", "hard", "引用编号消失：%s" % ", ".join(miss_c[:8]))
    if add_c:
        flag("R2", "hard", "改文出现原文没有的引用：%s" % ", ".join(add_c[:8]))
    if miss_x:
        flag("R3", "hard", "图表/公式/章节指向消失：%s" % ", ".join(miss_x[:8]))
    if add_x:
        flag("R3", "hard", "改文出现原文没有的图表指向：%s" % ", ".join(add_x[:8]))

    # per-sentence epistemic + polarity + term checks
    lex = LEX()
    strengthen_zh = set(lex.get("zh", {}).get("strengthen", []))
    strengthen_en = {w.lower() for w in lex.get("en", {}).get("strengthen", [])}

    def strengtheners(t, language):
        low = t.lower()
        zh = {w for w in strengthen_zh if w in t} if language == "zh" else set()
        en = {w for w in strengthen_en
              if re.search(r"(?<![A-Za-z])" + re.escape(w) + r"(?![A-Za-z])", low)} if language == "en" else set()
        return zh | en

    for row in rows:
        o, p = row["orig"], row["pol"]
        if o and not p:
            flag("R19", "hard", "整句被删除，若原文含限定、数据或结论须恢复" , o, "", row)
            row["types"].append("内容"); row["rules"].append("R19")
            continue
        if not o and p:
            flag("R20", "soft", "新增句：原文无对应句，核对是否引入材料外事实或数据", "", p, row)
            continue
        if not o or not p:
            continue
        if row["span"] == {"orig": 1, "pol": 1} and not (miss_n or add_n):
            before, after = delta(numbers(protect(o)[0]), numbers(protect(p)[0]))
            if before or after:
                flag("R1", "hard", "全文数值总数相同，但对应句的数值或单位发生变化", o, p, row)
                row["rules"].append("R1")
        ho, hp = hedges(o, lang), hedges(p, out_lang)
        lo, lp = max_hedge_level(ho), max_hedge_level(hp)
        if lo >= 0 and lp < 0:
            f = flag("R4", "hard", "限定词整体消失（原文 %s 级：%s）" %
                     (lo, "、".join(h["term"] for h in ho)), o, p, row) or flags[-1]
            f["missing_terms"] = [h["term"] for h in ho]
            row["types"].append("语气"); row["rules"].append("R4")
        elif lp >= 2 and lp > lo:
            flag("R4", "hard", "断言强度上升（%s 级 → %s 级：%s）" %
                 (lo, lp, "、".join(h["term"] for h in hp)), o, p, row)
            row["types"].append("语气"); row["rules"].append("R4")
        elif lp > lo and lo >= 0:
            flag("R4", "soft", "表述略有加强（%s 级 → %s 级）" % (lo, lp), o, p, row)
        elif lp < lo and lo >= 3:
            flag("R4", "hard", "断言被削弱（%s 级 → %s 级：%s）" %
                 (lo, lp, "、".join(h["term"] for h in hp) or "无"), o, p, row)
            row["types"].append("语气"); row["rules"].append("R4")
        elif lp < lo and lo == 2:
            flag("R4", "soft", "断言被削弱（2 级 → 1 级），确认是否为作者本意", o, p, row)

        new_str = strengtheners(p, out_lang) - strengtheners(o, lang)
        if new_str:
            sev = "hard" if (lo >= 0 or ho) else "soft"
            flag("R4", sev, "新增程度副词/强化词：%s" % "、".join(sorted(new_str)), o, p, row)
            row["types"].append("语气"); row["rules"].append("R4")

        no, np_ = negation_count(o), negation_count(p)
        if no != np_:
            flag("R5", "hard", "否定范围变化（%d → %d 个否定词）" % (no, np_), o, p, row)
            row["types"].append("语义"); row["rules"].append("R5")

        mo, mp = modal_set(o), modal_set(p)
        if mo and not mp:
            flag("R4", "soft", "情态词消失：%s" % "、".join(sorted(mo)), o, p, row)
        elif mp - mo and not mo:
            flag("R4", "soft", "新增情态词：%s" % "、".join(sorted(mp - mo)), o, p, row)

        l0_src = [h["term"] for h in ho if h["level"] == 0]
        l0_pol = [h["term"] for h in hp if h["level"] == 0]
        if l0_src and not l0_pol:
            f = flag("R4", "hard", "限定/局限表述被删除：%s" % "、".join(dict.fromkeys(l0_src)), o, p, row) or flags[-1]
            f["missing_terms"] = l0_src
            row["types"].append("语气"); row["rules"].append("R4")

        lo_len = len(re.sub(r"\s", "", o))
        lp_len = len(re.sub(r"\s", "", p))
        if lo_len >= 24 and lp_len < 0.6 * lo_len:
            flag("R18", "soft", "改文明显缩短（%d→%d 字），核对是否漏述" % (lo_len, lp_len), o, p, row)

        for t in termbase:
            for v in t["variants"]:
                if v != t["canonical"] and v in p and v not in o and t["canonical"] in (src + pol):
                    flag("R6", "hard", "术语回退：应用「%s」，改文用了「%s」" % (t["canonical"], v), o, p, row)
                    row["types"].append("术语"); row["rules"].append("R6")

    # terminology pass
    tviol, tmiss = term_violations(pm, termbase)
    for v in tviol[:12]:
        flag("R6", "hard", "术语「%s」在改文中写作「%s」：%s" % (v["term"], v["used"], v["context"]))
    if termbase and tmiss:
        flag("R6", "soft", "术语表中有 %d 个词未在改文出现（可能被替换或删除）：%s"
             % (len(tmiss), "、".join(tmiss[:6])))

    auto = auto_terms(pm, zh=False)
    for ab in auto["abbreviations"]:
        if not ab["consistent"]:
            flag("R7", "hard", "缩写 %s 有多个展开式：%s" % (ab["abbr"], " / ".join(ab["expansions"][:3])))
    for ab in auto["abbreviations"]:
        first = pm.find(ab["abbr"])
        if first > 0:
            window = pm[max(0, first - 60): first]
            if "（" not in window and "(" not in window:
                flag("R7", "soft", "缩写 %s 首次出现处似未给全称" % ab["abbr"], window, ab["abbr"])

    flags.extend(style_flags(pol, out_lang, genre))

    # target-language residue for zh->en
    if meta.get("target_lang") == "en" and meta.get("source_lang") == "zh":
        residual = CJK.findall(pm)
        if len(residual) >= 6:
            flag("R15", "hard", "译文残留中文 %d 字（未完成翻译或漏译）" % len(residual))
        elif residual:
            flag("R15", "soft", "残留 %d 个汉字，确认为专名而非漏译" % len(residual))

    if prev:
        prev_text = read_text(prev)
        pratio = difflib.SequenceMatcher(None, prev_text, pol, autojunk=False).ratio()
        if pratio < 0.97:
            flag("R17", "soft", "与上一轮润色差异 %.1f%%，重复润色可能漂移" % ((1 - pratio) * 100))

    # a limitation moved into the next sentence is not a lost limitation
    by_id = {r["id"]: r for r in rows}
    for f in flags:
        if f["rule"] != "R4" or f["severity"] != "hard" or not f.get("missing_terms") or not f.get("row"):
            continue
        moved = []
        for nid in (f["row"] - 1, f["row"] + 1):
            nb = by_id.get(nid)
            if not nb:
                continue
            for t in f["missing_terms"]:
                if t in nb["pol"] and t not in nb["orig"]:
                    moved.append(t)
        if moved:
            f["severity"] = "soft"
            f["message"] += "（限定移位至相邻句：%s，核对是否仍指向同一结论）" % "、".join(moved)

    # dispositions: a human/agent may adjudicate a flag instead of silently dropping it.
    # keep    -> stays in the report as "noted", no longer blocks
    # revert  -> stays hard, message reminds the editor to change the text back
    dispositions = load_json(os.path.join(work, "dispositions.json"), []) or []
    disp_index = {}
    for d in dispositions:
        if isinstance(d, dict) and d.get("row") is not None and d.get("rule"):
            disp_index[(int(d["row"]), str(d["rule"]))] = d
    noted = []
    for f in flags:
        d = disp_index.get((f.get("row"), f.get("rule")))
        if not d:
            continue
        reason = (d.get("reason") or "").strip()
        if d.get("decision") == "keep" and reason and f["rule"] not in {"R0", "R1", "R2", "R3", "R5"}:
            f["severity"] = "noted"
            f["disposition"] = reason
            noted.append({"row": f.get("row"), "rule": f.get("rule"), "reason": reason})
        elif d.get("decision") == "revert":
            f["message"] += "（已裁定回退，请按裁定修改原文对应句）"

    hard = [f for f in flags if f["severity"] == "hard"]
    soft = [f for f in flags if f["severity"] == "soft"]
    report = {
        "version": VERSION,
        "input_signature": verification_signature(work),
        "summary": {
            "pairs": len(rows),
            "edited": sum(1 for r in rows if r["verdict"] == "改"),
            "unchanged": sum(1 for r in rows if r["verdict"] == "未改"),
            "hard": len(hard),
            "soft": len(soft),
            "noted": len([f for f in flags if f["severity"] == "noted"]),
            "chars_in": len(src),
            "chars_out": len(pol),
        },
        "invariants": {
            "protected": pstatus,
            "numbers_in": len(n_src), "numbers_out": len(n_pol),
            "citations_in": len(c_src), "citations_out": len(c_pol),
            "xrefs_in": len(x_src), "xrefs_out": len(x_pol),
            "numbers_missing": miss_n, "numbers_added": add_n,
            "citations_missing": miss_c, "xrefs_missing": miss_x,
            "hedge_terms_in": len(hedges(sm, lang)), "hedge_terms_out": len(hedges(pm, out_lang)),
            "negations_in": negation_count(sm), "negations_out": negation_count(pm),
        },
        "sources": (source_map(sm, n_src)
                    + [{"value": c, "kind": "citation", "origin": "原文", "changed": False}
                       for c in sorted(set(c_src))][:40]),
        "flags": flags,
        "flags_total": len(flags),
        "adjudicated": noted,
    }
    write_json(os.path.join(work, "checks.json"), report)
    write_json(os.path.join(work, "rows.json"), rows)

    print("pairs %d | edited %d | unchanged %d | hard %d | soft %d | noted %d"
          % (len(rows), report["summary"]["edited"], report["summary"]["unchanged"],
             len(hard), len(soft), report["summary"]["noted"]))
    print("protected %s | numbers %d/%d | cites %d/%d | xrefs %d/%d | hedges %d/%d"
          % (pstatus, len(n_src), len(n_pol), len(c_src), len(c_pol), len(x_src), len(x_pol),
             len(hedges(sm, lang)), len(hedges(pm, out_lang))))
    if miss_n:
        print("MISSING NUMBERS:", ", ".join(miss_n[:10]))
    if miss_c:
        print("MISSING CITES  :", ", ".join(miss_c[:10]))
    for f in flags[:min(max_flags, 18)]:
        tag = {"hard": "HARD", "noted": "NOTE"}.get(f["severity"], "soft")
        print("[%s] %s %s" % (tag, f["rule"], f["message"]))
        if f.get("orig"):
            print("       - %s" % squote(f["orig"], 70))
        if f.get("pol"):
            print("       + %s" % squote(f["pol"], 70))
    if len(flags) > 18:
        print("... %d more flags in work/checks.json" % (len(flags) - 18))
    return 0 if not hard else 2


# --------------------------------------------------------------------------
# package
# --------------------------------------------------------------------------

DEFAULT_CONTRACT = ["case_id", "status", "target", "artifacts", "changes", "verification",
                    "uncertainty", "sources", "run"]


def tolerant_num(val):
    """'1000' also matches '1,000' / '1 000', so a formatting choice is not a missing fact."""
    digits = val
    if digits.isdigit() and len(digits) > 3:
        groups = []
        while len(digits) > 3:
            groups.insert(0, digits[-3:])
            digits = digits[:-3]
        groups.insert(0, digits)
        return r"[, \u00a0\u2009]?".join(groups)
    return re.escape(val)


def compress_ranges(ids):
    """[1,2,3,7,9,10] -> '1–3, 7, 9–10' so a long log stays readable."""
    ids = sorted(ids)
    out, start, prev = [], ids[0], ids[0]
    for i in ids[1:]:
        if i == prev + 1:
            prev = i
            continue
        out.append("%d" % start if start == prev else "%d–%d" % (start, prev))
        start = prev = i
    out.append("%d" % start if start == prev else "%d–%d" % (start, prev))
    return ", ".join(out)


def source_map(text, tokens, limits=120):
    """Map each numeric token to the sentence it came from, so a reviewer can check it.

    Numbers that only live inside a citation marker ([12], [4,5]) are citations,
    not data; heading numbers (## 1 引言) are structure, not data.
    """
    cite_spans = [(m.start(), m.end()) for m in re.finditer(r"\[\s*\d+(?:\s*[-–—,]\s*\d+)*\s*\]", text)]
    out = []
    for tok in sorted(set(tokens)):
        val = tok.split("|")[0]
        m = re.search(r"(?<![0-9A-Za-z])" + tolerant_num(val) + r"(?![0-9])", text)
        if not m:
            continue
        if any(a <= m.start() < b for a, b in cite_spans):
            continue
        line_start = text.rfind("\n", 0, m.start()) + 1
        line = text[line_start: text.find("\n", m.start()) if "\n" in text[m.start():] else len(text)]
        if re.match(r"^\s*#{1,6}\s*" + tolerant_num(val) + r"[\s.、]", line):
            continue
        ctx = text[max(0, m.start() - 18): m.end() + 18].replace("\n", " ")
        out.append({"value": tok, "origin": "原文", "context": squote(ctx, 50), "changed": False})
    return out[:limits]


def classify(o, p):
    """Coarse change type when no guard rule fired; the editor may refine it."""
    strip = lambda t: re.sub(r"[\W_]+", "", t, flags=re.UNICODE)
    if strip(o) == strip(p):
        return "标点"
    if abs(len(o) - len(p)) <= max(2, int(0.08 * len(o))):
        return "措辞"
    return "删减" if len(p) < len(o) else "增补"


def evidence_for(o, p, termbase, lang):
    """Explain a mechanical edit without a fired rule, so every row is auditable."""
    hits = [(len(v), v, tb["canonical"]) for tb in termbase for v in tb["variants"]
            if v and v in o and v not in p]
    if hits:
        hits.sort(reverse=True)
        return "术语表：%s→%s" % (hits[0][1], hits[0][2])
    lex = LEX()
    dropped = [w for w in lex.get(lang, {}).get("strengthen", []) if w in o and w not in p]
    if dropped:
        return "语气：删去强化词 %s" % "、".join(dropped[:2])
    if re.sub(r"\s", "", o) == re.sub(r"\s", "", p):
        return "排版：仅空格或全半角"
    return ""


def parse_uncertainties(work):
    path = os.path.join(work, "uncertainties.md")
    if not os.path.exists(path):
        return []
    out = []
    for line in read_text(path).splitlines():
        line = line.strip()
        m = re.match(r"^[-*]\s*\[?(待确认|不确定|冲突|缺失|uncertain|conflict|missing)?\]?\s*(.+)$", line, re.I)
        if m and len(m.group(2)) > 3:
            out.append({"kind": (m.group(1) or "待确认"), "item": m.group(2)})
    return out


def verification_signature(work):
    digest = hashlib.sha256()
    for name in ("source.txt", "polished.md", "meta.json", "termbase.csv", "termbase.draft.csv", "dispositions.json"):
        path = Path(work, name)
        digest.update(name.encode())
        if path.is_file():
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def package(work, out):
    os.makedirs(out, exist_ok=True)
    src = read_text(os.path.join(work, "source.txt"))
    pol = read_text(os.path.join(work, "polished.md"))
    meta = load_json(os.path.join(work, "meta.json"), {})
    checks = load_json(os.path.join(work, "checks.json"), {})
    previous_rows = load_json(os.path.join(work, "rows.json"), []) or []
    current = checks.get("input_signature") == verification_signature(work)
    if not current or not previous_rows:
        check(work)
        checks = load_json(os.path.join(work, "checks.json"), {})
    rows = load_json(os.path.join(work, "rows.json"), [])
    termbase = load_termbase(work)
    termbase_is_draft = False
    if not termbase and os.path.exists(os.path.join(work, "termbase.draft.csv")):
        termbase = load_termbase_draft(os.path.join(work, "termbase.draft.csv"))
        termbase_is_draft = True
    # reasons may be filled either in rows.json or in a compact {"id": "reason"} side file
    reasons = load_json(os.path.join(work, "reasons.json"), {}) or {}
    prior = {r["id"]: r for r in previous_rows}
    for r in rows:
        old = prior.get(r["id"], {})
        if previous_rows and (r["orig"], r["pol"]) != (old.get("orig"), old.get("pol")):
            reasons.pop(str(r["id"]), None)
        elif old.get("reason") and not r.get("reason"):
            r["reason"] = old["reason"]
        if not (r.get("reason") or "").strip():
            r["reason"] = str(reasons.get(str(r["id"]), "") or "").strip()
        if not r.get("evidence") and r.get("verdict") != "未改":
            r["evidence"] = evidence_for(r["orig"], r["pol"], termbase, meta.get("source_lang", "zh"))

    looks_tex = ("\\begin{" in src or "\\section{" in src or "\\documentclass" in src)
    ext = ".tex" if (str(meta.get("source_key", "")).endswith(".tex") or looks_tex) else ".md"
    pol_path = os.path.join(out, "polished_text" + ext)
    write_text(pol_path, pol)

    # change log
    md = ["# 逐句修改说明", "",
          "口径：逐句对齐原文与改文；类型按触发规则归类；「证据」列出触发该行的规则编号与命中片段；",
          "「含义影响」默认「无」，凡改动涉及强度、否定、数字、指向者必须在文末「人工确认项」复核。", "",
          "| # | 位置 | 原文 | 改文 | 类型 | 理由 | 证据 | 含义影响 |",
          "|---|---|---|---|---|---|---|---|"]
    json_rows = []
    compact = len(rows) > 300  # long manuscripts: table lists real edits only
    skipped = []
    for r in rows:
        if compact and r["verdict"] == "未改":
            skipped.append(r["id"])
            json_rows.append({k: r.get(k) for k in
                              ("id", "section", "p", "s", "orig", "pol", "types", "rules", "reason", "evidence", "meaning_impact", "verdict", "similarity")})
            continue
        if not r["types"] and r["verdict"] == "改":
            ev = r.get("evidence", "")
            if ev.startswith("术语表"):
                r["types"] = ["术语"]
            elif ev.startswith("排版"):
                r["types"] = ["标点"]
            elif ev.startswith("语气"):
                r["types"] = ["语气"]
            else:
                r["types"] = [classify(r["orig"], r["pol"])]
        if not r["types"] and r["verdict"] == "未改":
            r["types"] = ["未改动"]
            if not (r.get("reason") or "").strip():
                r["reason"] = "判断后保留：无硬错误，术语与限定强度均符合原文"
        types = "、".join(dict.fromkeys(r["types"])) or ("未改动" if r["verdict"] == "未改" else "句式")
        rules = "、".join(dict.fromkeys(r["rules"])) or (r.get("evidence") or "-")
        reason = (r.get("reason") or "").strip() or "（待补：一句话说明为何这样改，含改动依据）"
        loc = ("段%d·句%d" % (r["p"], r["s"])) if r.get("p", -1) > 0 else "新增"
        md.append("| %d | %s | %s | %s | %s | %s | %s | %s |" % (
            r["id"], loc,
            (r["orig"] or "—").replace("|", "\\|").replace("\n", " "),
            (r["pol"] or "—").replace("|", "\\|").replace("\n", " "),
            types, reason.replace("|", "\\|"), rules, r.get("meaning_impact", "无")))
        json_rows.append({k: r.get(k) for k in
                          ("id", "section", "p", "s", "orig", "pol", "types", "rules", "reason", "evidence", "meaning_impact", "verdict", "similarity")})
    if compact and skipped:
        md.append("")
        md.append("未改动句（判断后保留，共 %d 句）：%s" % (len(skipped), compress_ranges(skipped)))
    write_text(os.path.join(out, "change_log.md"), "\n".join(md) + "\n")
    write_json(os.path.join(out, "change_log.json"), json_rows)

    # termbase
    tb_path = os.path.join(out, "termbase.csv")
    with io.open(tb_path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["canonical", "variants", "abbr", "definition", "note"])
        for t in termbase:
            w.writerow([t["canonical"], ";".join(t["variants"]), t["abbr"], t["definition"], t["note"]])

    unc = parse_uncertainties(work)
    hard = checks.get("summary", {}).get("hard", 0)
    soft = checks.get("summary", {}).get("soft", 0)
    edited = [r for r in rows if r.get("verdict") != "未改"]
    no_reason = [r for r in edited if not (r.get("reason") or "").strip()]
    status = "success" if hard == 0 and pol.strip() != src.strip() else ("partial" if pol.strip() else "failed")
    if not src.strip():
        status = "failed"
        unc.append({"kind":"缺失", "item":"未取得可识别的原稿"})
    if termbase_is_draft and termbase:
        unc.append({"kind": "待确认", "item": "术语表为脚本自动候选（%d 条），未经人工确认" % len(termbase)})
    if src.strip() and pol.strip() and no_reason:
        status = "partial"
        unc.append({"kind": "待确认", "item": "%d 处修改缺理由（change_log 行号 %s）"
                    % (len(no_reason), ",".join(str(r["id"]) for r in no_reason[:8]))})

    result = {
        "case_id": meta.get("case_id", "unknown"),
        "status": status,
        "target": {
            "genre": meta.get("genre"),
            "source_lang": meta.get("source_lang"),
            "target_lang": meta.get("target_lang"),
            "audience": "学术同行（期刊/学位论文/基金评审）",
        },
        "artifacts": {
            "polished_text": os.path.basename(pol_path),
            "change_log_md": "change_log.md",
            "change_log_json": "change_log.json",
            "termbase": "termbase.csv",
            "uncertainty": "uncertainties.md",
        },
        "changes": {
            "total": len(rows),
            "edited": sum(1 for r in rows if r["verdict"] == "改"),
            "unchanged": sum(1 for r in rows if r["verdict"] == "未改"),
            "by_rule": {},
            "log": "change_log.md",
        },
        "verification": {
            "hard_flags": hard,
            "soft_flags": soft,
            "guard_version": VERSION,
            "invariants": checks.get("invariants", {}),
            "report": "verification.json",
            "adjudicated": checks.get("adjudicated", []),
            "termbase_verified": not termbase_is_draft,
            "termbase_terms": len(termbase),
        },
        "uncertainty": unc,
        "sources": checks.get("sources", []),
        "run": {"tool": "academic-polish", "version": VERSION, "steps": ["ingest", "terms", "rows", "check", "package"]},
    }
    result["changes"]["by_type"] = {}
    for r in rows:
        for rule in r["rules"]:
            result["changes"]["by_rule"][rule] = result["changes"]["by_rule"].get(rule, 0) + 1
        for t in r.get("types", []):
            if t != "未改动":
                result["changes"]["by_type"][t] = result["changes"]["by_type"].get(t, 0) + 1

    # honour a discovered output contract: map names we can actually fill, leave the rest null
    aliases = {
        "polished": os.path.basename(pol_path), "polished_text": os.path.basename(pol_path),
        "revised": os.path.basename(pol_path), "revised_text": os.path.basename(pol_path),
        "final_text": os.path.basename(pol_path), "output_text": os.path.basename(pol_path),
        "change_log": "change_log.md", "changelog": "change_log.md", "modifications": "change_log.md",
        "diff": "change_log.json", "edits": "change_log.json",
        "termbase": "termbase.csv", "terminology": "termbase.csv", "glossary": "termbase.csv",
        "uncertainty": unc, "uncertainties": unc, "open_questions": unc,
        "status": status, "case_id": meta.get("case_id", "unknown"),
        "sources": checks.get("sources", []), "verification": result["verification"],
        "target": result["target"], "artifacts": result["artifacts"],
    }
    properties = contract_properties(meta.get("contract"))
    extras = load_json(os.path.join(work, "fields.json"), {})
    if not isinstance(extras, dict):
        extras = {}
    text_fields = {"polished", "polished_text", "revised", "revised_text", "final_text", "output_text"}
    log_fields = {"change_log", "changelog", "modifications", "diff", "edits", "changes"}
    for key in meta.get("contract_fields", []):
        field = properties.get(key)
        kind = field.get("type") if isinstance(field, dict) else field
        description = str(field.get("description") or field.get("format") or "") if isinstance(field, dict) else str(field or "")
        is_path = re.search(r"\b(path|filename|file|uri)\b|路径|文件名", description, re.I)
        if key in text_fields and kind == "string" and not is_path:
            result[key] = pol
        elif key in log_fields and kind in ("array", "list"):
            result[key] = json_rows
        elif key in result:
            continue
        elif key in aliases:
            result[key] = aliases[key]
        elif key in extras and extras[key] is not None:
            result[key] = extras[key]
        else:
            result[key] = None
            if result["status"] == "success":
                result["status"] = "partial"
            unc.append({"kind": "缺失", "item": "合同字段 %s 无对应数据源，置空待补" % key})

    write_text(os.path.join(out, "uncertainties.md"),
               "# 待人工确认项\n\n" + "\n".join("- [%s] %s" % (u["kind"], u["item"]) for u in unc) + "\n")
    if os.path.exists(os.path.join(work, "checks.json")):
        shutil.copyfile(os.path.join(work, "checks.json"), os.path.join(out, "verification.json"))
        result["verification"]["report"] = "verification.json"
    write_json(os.path.join(out, "result.json"), result)

    # optional preview: real PDF when a TeX toolchain exists, otherwise skip honestly
    preview = ""
    if shutil.which("pandoc") and shutil.which("xelatex"):
        try:
            subprocess.run(["pandoc", pol_path, "-o", os.path.join(out, "preview.pdf")],
                           check=True, timeout=90, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            preview = "preview.pdf"
        except Exception as exc:
            print("preview skipped: %s" % exc)
    write_text(os.path.join(out, "run.log"),
               "academic-polish %s\ncase=%s\ngenre=%s\nlang=%s->%s\nchars=%d->%d\nhard=%d soft=%d\npreview=%s\n"
               % (VERSION, meta.get("case_id"), meta.get("genre"), meta.get("source_lang"),
                  meta.get("target_lang"), len(src), len(pol), hard, soft, preview or "none"))

    print("wrote %s" % out)
    for f in sorted(os.listdir(out)):
        print("  %-18s %6d bytes" % (f, os.path.getsize(os.path.join(out, f))))
    print("status=%s hard=%d soft=%d" % (result["status"], hard, soft))
    return 0


# --------------------------------------------------------------------------
# terms command
# --------------------------------------------------------------------------

def write_draft_termbase(work, auto=None):
    src = read_text(os.path.join(work, "source.txt"))
    auto = auto or auto_terms(src)
    path = os.path.join(work, "termbase.draft.csv")
    with io.open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["canonical", "variants", "abbr", "definition", "note"])
        for ab in auto.get("abbreviations", []):
            exp = ab["expansions"][0] if ab["expansions"] else ab["abbr"]
            w.writerow([exp, "", ab["abbr"], exp, "自动候选：缩写，需确认"])
        for g in auto.get("variants", [])[:20]:
            forms = [f for f, _ in g["forms"]]
            if len(forms) >= 2:
                w.writerow([forms[0], ";".join(forms[1:]), "", "", "自动候选：拼写变体，需确认"])
        for c in auto.get("zh_candidates", [])[:15]:
            w.writerow([c["term"], "", "", "", "自动候选：中文术语（出现 %d 次），需确认" % c["freq"]])
    return path


def terms_cmd(work, write_csv=False):
    src = read_text(os.path.join(work, "source.txt"))
    auto = auto_terms(src)
    write_json(os.path.join(work, "terms.auto.json"), auto)
    write_draft_termbase(work, auto)
    print("abbreviations:")
    for ab in auto["abbreviations"][:20]:
        print("  %-8s %s%s" % (ab["abbr"], " / ".join(ab["expansions"])[:80],
                               "" if ab["consistent"] else "   <-- 多个展开式，需统一"))
    print("spelling variants (candidate term groups):")
    for g in auto["variants"][:12]:
        print("  %-24s %s" % (g["key"], ", ".join("%s×%d" % (f, c) for f, c in g["forms"][:5])))
    print("hyphen/space pairs:")
    for h in auto["hyphen_pairs"][:12]:
        print("  %s-%s (%d)  vs  %s %s (%d)" % (h["a"], h["b"], h["hyphen"], h["a"], h["b"], h["spaced"]))
    print("zh term candidates (draft only):")
    for c in auto.get("zh_candidates", [])[:15]:
        print("  %-14s ×%d" % (c["term"], c["freq"]))
    if write_csv:
        path = write_draft_termbase(work, auto)
        print("draft written: %s (review, then save as termbase.csv)" % path)
    return 0


# --------------------------------------------------------------------------
# selftest
# --------------------------------------------------------------------------

SELFTEST_ORIG = (
    "近年来，随着人工智能技术的快速发展，深度学习在医学影像诊断中得到了广泛应用。"
    "研究表明，基于卷积神经网络的模型可能提高病灶检出的准确性。"
    "本研究在3家医院收集了1,248例影像数据，采用5折交叉验证，模型AUC达到0.91（95%CI 0.88-0.94）。"
    "结果提示，该方法在一定程度上优于传统方法，但仍需在更大样本中验证。"
    "如图2所示，不同设备的检出率存在差异，差异具有统计学意义（P<0.05）。"
)
SELFTEST_BAD = (
    "深度学习在医学影像诊断中得到了广泛应用。"
    "研究证明，基于卷积神经网络的模型提高了病灶检出的准确性。"
    "本研究在3家医院收集了1248例影像数据，采用5折交叉验证，模型AUC达到0.91。"
    "结果表明，该方法显著优于传统方法。"
    "如图2所示，不同设备的检出率存在差异。"
)


def selftest():
    tmp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_selftest")
    if os.path.isdir(tmp):
        shutil.rmtree(tmp)
    os.makedirs(tmp)
    write_text(os.path.join(tmp, "source.txt"), SELFTEST_ORIG)
    write_text(os.path.join(tmp, "polished.md"), SELFTEST_BAD)
    write_json(os.path.join(tmp, "meta.json"), {"case_id": "selftest", "source_lang": "zh",
                                                "target_lang": "zh", "genre": "journal_abstract_zh",
                                                "contract_fields": []})
    with io.open(os.path.join(tmp, "termbase.csv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["canonical", "variants", "abbr", "definition", "note"])
        w.writerow(["卷积神经网络", "CNN;卷积网", "CNN", "convolutional neural network", ""])
    code = check(tmp, max_flags=200)
    rep = load_json(os.path.join(tmp, "checks.json"), {})
    rules = {f["rule"] for f in rep.get("flags", [])}
    expect = {"R1", "R4"}  # numbers lost, hedges stripped
    ok = expect.issubset(rules) and code == 2
    print("\nselftest: rules fired = %s" % ",".join(sorted(rules)))
    print("selftest: %s" % ("PASS" if ok else "FAIL (expected R1 and R4 with exit 2)"))
    shutil.rmtree(tmp, ignore_errors=True)
    return 0 if ok else 1


# --------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(prog="polish.py", description="academic-polish guard")
    ap.add_argument("--version", action="version", version=VERSION)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("ingest")
    p.add_argument("--input", default="/input")
    p.add_argument("--work", default="/app/work")

    p = sub.add_parser("terms")
    p.add_argument("--work", default="/app/work")
    p.add_argument("--draft", action="store_true")

    p = sub.add_parser("rows")
    p.add_argument("--work", default="/app/work")

    p = sub.add_parser("check")
    p.add_argument("--work", default="/app/work")
    p.add_argument("--max-flags", type=int, default=60)
    p.add_argument("--prev", default=None)

    p = sub.add_parser("package")
    p.add_argument("--work", default="/app/work")
    p.add_argument("--out", default="/app/output")

    sub.add_parser("selftest")

    args = ap.parse_args(argv)
    if args.cmd == "ingest":
        ingest(args.input, args.work)
        return 0
    if args.cmd == "terms":
        return terms_cmd(args.work, args.draft)
    if args.cmd == "rows":
        rows = build_rows(args.work)
        write_json(os.path.join(args.work, "rows.json"), rows)
        print("rows: %d (edited %d)" % (len(rows), sum(1 for r in rows if r["verdict"] == "改")))
        return 0
    if args.cmd == "check":
        return check(args.work, args.max_flags, args.prev)
    if args.cmd == "package":
        return package(args.work, args.out)
    if args.cmd == "selftest":
        return selftest()
    return 1


def _guard(argv=None):
    try:
        return main(argv)
    except SystemExit:
        raise
    except Exception as exc:  # a crash must not leave the run with zero artifacts
        import traceback
        traceback.print_exc()
        out = "/app/output"
        if "--out" in (argv or sys.argv):
            try:
                out = (argv or sys.argv)[(argv or sys.argv).index("--out") + 1]
            except Exception:
                pass
        try:
            os.makedirs(out, exist_ok=True)
            write_json(os.path.join(out, "result.json"), {
                "case_id": "unknown",
                "status": "failed",
                "error": "%s: %s" % (type(exc).__name__, exc),
                "artifacts": {},
                "uncertainty": [{"kind": "方法", "item": "脚本异常终止，产物不完整，需人工重跑"}],
                "run": {"tool": "academic-polish", "version": VERSION, "steps": ["crashed"]},
            })
            print("fallback result.json written to %s" % out)
        except Exception:
            pass
        return 3


if __name__ == "__main__":
    sys.exit(_guard())
