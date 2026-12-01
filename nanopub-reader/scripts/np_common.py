"""np_common: shared primitives for the nanopub-reader skill.

Deterministic, stdlib-only. Every helper here is reused by extract/bind/
validate/export so that "what counts as a match" is defined in exactly one
place. If you change matching semantics, bump METHOD_VERSION.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import re
import unicodedata
from datetime import datetime, timezone

TOOL_NAME = "nanopub-reader"
TOOL_VERSION = "1.3.0"
METHOD_VERSION = "atomic-decomposition-v3"
SCHEMA_VERSION = "np-reader/result/1.0"

# ---------------------------------------------------------------- text utils

_LIGATURES = {
    "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi",
    "\ufb04": "ffl", "\ufb05": "st", "\ufb06": "st",
}
_QUOTES = {
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'",
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u201f": '"',
    "\u00ab": '"', "\u00bb": '"', "\u2032": "'", "\u2033": '"',
}
_DASHES = {"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-",
           "\u2014": "-", "\u2015": "-", "\u2212": "-", "\u00ad": ""}
_SPACES = {"\u00a0": " ", "\u2007": " ", "\u2009": " ", "\u200a": " ",
           "\u202f": " ", "\u200b": "", "\u2060": ""}


def normalize_text(text: str) -> str:
    """NFKC + typographic folding. Offsets of the result are the canonical
    offsets recorded in doc.json, so this must stay stable."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text)
    for src, dst in _LIGATURES.items():
        text = text.replace(src, dst)
    for src, dst in _QUOTES.items():
        text = text.replace(src, dst)
    for src, dst in _DASHES.items():
        text = text.replace(src, dst)
    for src, dst in _SPACES.items():
        text = text.replace(src, dst)
    # collapse runs of blank space but keep single newlines meaningful
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text


def squeeze(text: str):
    """Return (alnum_only_lowercased, index_map) where index_map[i] is the
    offset in the source text of squeezed character i. Used to explain partial
    matches without accepting them as evidence."""
    chars = []
    idx = []
    for i, ch in enumerate(text):
        if ch.isalnum():
            lower = ch.lower()
            chars.append(lower)
            idx.extend([i] * len(lower))
    return "".join(chars), idx


def find_quote(page_text: str, quote: str) -> dict:
    """Locate `quote` inside `page_text` tolerantly.

    Returns {found, start, end, match, coverage}. `coverage` is the fraction of
    the quote's tokens that survive in the matched slice (word-boundary guard
    against accidental inside-word matches).
    """
    q = normalize_text(quote).strip()
    if not q:
        return {"found": False, "match": "empty", "coverage": 0.0}
    # Preserve punctuation and signs while tolerating whitespace and wrap hyphens.
    # For Latin words and numbers, require token boundaries.
    latin_token = r"[A-Za-z0-9_]"
    left = rf"(?<!{latin_token})" if re.match(latin_token, q[0]) else ""
    right = rf"(?!{latin_token})" if re.match(latin_token, q[-1]) else ""
    if q[0].isdigit():
        left += r"(?<![+\-.<>≤≥])"
    if q[-1].isdigit():
        right += r"(?!\.\d)"
    pieces = []
    for word in q.split():
        pieces.append("".join(
            (r"(?:-\s*\n\s*)?" if i and re.match("[A-Za-z]", word[i - 1])
             and re.match("[A-Za-z]", letter) else "") + re.escape(letter)
            for i, letter in enumerate(word)))
    pattern = r"\s+".join(pieces)
    pattern = re.compile(left + pattern + right)
    match = pattern.search(page_text)
    if match:
        if pattern.search(page_text, match.start() + 1):
            return {"found": False, "match": "ambiguous", "coverage": 0.0}
        return {"found": True, "start": match.start(), "end": match.end(),
                "match": "exact" if match.group() == q else "squeezed", "coverage": 1.0}
    sq_q, _ = squeeze(q)
    if len(sq_q) < 8:
        return {"found": False, "match": "too_short", "coverage": 0.0}
    sq_page, idx = squeeze(page_text)
    best = _best_partial(sq_page, sq_q, idx)
    if best:
        return best
    return {"found": False, "match": "none", "coverage": 0.0}


def _best_partial(sq_page: str, sq_q: str, idx: list) -> dict | None:
    """Longest prefix of the quote that occurs verbatim; report coverage.
    This is how a *wrong* quote is diagnosed instead of silently accepted."""
    lo, hi = max(12, len(sq_q) // 3), len(sq_q)
    while hi - lo > 6:
        mid = (lo + hi) // 2
        if sq_q[:mid] in sq_page:
            lo = mid
        else:
            hi = mid
    if lo < 12:
        return None
    pos = sq_page.find(sq_q[:lo])
    if pos < 0:
        return None
    return {"found": False, "match": "partial", "partial_len": lo,
            "coverage": round(lo / len(sq_q), 3),
            "start": idx[pos], "end": idx[pos + lo - 1] + 1}


ABBREV = {
    "al", "e.g", "i.e", "vs", "fig", "figs", "eq", "eqs", "no", "nos", "cf",
    "approx", "ca", "resp", "ref", "refs", "sec", "tab", "etc", "dr", "prof",
    "st", "inc", "ltd", "vol", "pp", "ed", "eds", "min", "max", "avg", "sd",
}


def split_sentences(text: str, base: int = 0) -> list[dict]:
    """Conservative sentence splitter. Never splits after a known abbreviation,
    an initial, a decimal point, or inside a bracketed citation."""
    out = []
    start = 0
    depth = 0
    n = len(text)
    for i, ch in enumerate(text):
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        elif ch in ".!?" and depth == 0:
            if ch == "." and i > 0 and text[i - 1].isdigit() and i + 1 < n and text[i + 1].isdigit():
                continue
            j = i + 1
            while j < n and text[j] in "\"'":
                j += 1
            if j < n and not (text[j].isspace() or text[j] in "\n"):
                continue
            k = j
            while k < n and text[k].isspace():
                k += 1
            if k >= n:
                continue
            nxt = text[k]
            if not (nxt.isupper() or nxt.isdigit() or nxt in "\"'(["):
                continue
            # abbreviation guard
            back = text[max(0, i - 12):i].lower()
            tail = re.split(r"[\s(]", back)[-1] if back else ""
            if tail.replace(".", "") in ABBREV or re.fullmatch(r"[a-z]", tail or ""):
                continue
            seg = text[start:i + 1].strip()
            if seg:
                s0 = base + start + (len(text[start:i + 1]) - len(text[start:i + 1].lstrip()))
                out.append({"text": seg, "char_start": s0,
                            "char_end": base + i + 1})
            start = j
    tail = text[start:].strip()
    if tail:
        pad = len(text[start:]) - len(text[start:].lstrip())
        out.append({"text": tail, "char_start": base + start + pad,
                    "char_end": base + n})
    return out


_PUNCT = re.compile(r"[^\w%]+", re.UNICODE)


def canon_key(text: str) -> str:
    """Semantic dedupe key: lowercase alnum skeleton, order preserved."""
    return _PUNCT.sub(" ", (text or "").lower()).strip()


def tokens(text: str) -> list[str]:
    return [t for t in _PUNCT.sub(" ", (text or "").lower()).split() if t]


STOP = set("""a an the of in on at to for by with from as is are was were be been
being that this these those it its their our we they which who whom and or but
than then thus therefore however whereas while can could may might must should
would will not no more most less least very also such between among within
using used use based via per both each other same s""".split())


def content_tokens(text: str) -> list[str]:
    spaced = re.sub(r"([\u3400-\u9fff])", r" \1 ", text or "")
    return [t for t in tokens(spaced) if t not in STOP and (len(t) > 1 or "\u3400" <= t <= "\u9fff")]


_NUM = re.compile(r"(?<![\w.])([<>~=]?\s*)(\d+(?:\.\d+)?)\s*([a-zA-Z%µμ/^][\w%µμ/^\-\.]*)?")


def quantities(text: str) -> list[dict]:
    """Extract numeric quantities with optional comparator and unit.
    Deliberately conservative: no unit inference, no unit conversion."""
    out = []
    for m in _NUM.finditer(text or ""):
        comp, val, unit = m.group(1).strip(), m.group(2), (m.group(3) or "")
        unit = unit.strip(" .,;:")
        if unit.lower() in {"st", "nd", "rd", "th"}:
            continue
        out.append({"value": float(val) if "." in val else int(val),
                    "raw": val, "comparator": comp or "=", "unit": unit})
    return out


NUM_WORDS = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90, "hundred": 100, "thousand": 1000,
    "million": 1000000, "billion": 1000000000,
}


def spelled_numbers(text: str) -> set:
    """Integers written as words. 'one' is excluded on purpose: it is far more
    often a pronoun than a quantity."""
    return {v for w, v in NUM_WORDS.items()
            if re.search(rf"\b{w}\b", text or "", re.I)}


def stem(t: str) -> str:
    """Deliberately dumb plural folding: enough for 'nanopublication(s)',
    'triple(s)', 'graph(s)'. Never used to decide meaning, only to match."""
    if len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
        return t[:-1]
    return t


def has_token(anchor: str, tokset: set) -> bool:
    a = stem(anchor)
    return any(stem(t) == a for t in tokset)


def token_set(text: str) -> set:
    """Token set tolerant to line-break hyphenation ('cre-ative' -> creative)."""
    toks = set(tokens(text)) | set(content_tokens(text))
    toks |= set(tokens(re.sub(r"(\w)-\s*(\w)", r"\1\2", text or "")))
    return toks


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_json(path: str):
    with open(path, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def save_json(path: str, obj) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as stage:
        pending = os.path.join(stage, "output.json")
        with open(pending, "w", encoding="utf8") as fh:
            json.dump(obj, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(pending, path)


def dump_jsonl(path: str, rows) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def load_lexicon(path: str) -> dict:
    """Minimal YAML subset loader (vocab files are written in a flat, simple
    style on purpose so this skill never requires PyYAML). Falls back to
    PyYAML when the file uses richer syntax."""
    try:
        import yaml  # type: ignore
        with open(path, "r", encoding="utf-8") as fh:
            return yaml.safe_load(fh) or {}
    except Exception:
        return _flat_yaml(path)


def _flat_yaml(path: str) -> dict:
    root: dict = {}
    stack = [(-1, root)]
    with open(path, "r", encoding="utf-8") as fh:
        for raw in fh:
            line = raw.rstrip("\n")
            if not line.strip() or line.strip().startswith("#"):
                continue
            indent = len(line) - len(line.lstrip())
            key, _, val = line.strip().partition(":")
            while stack and indent <= stack[-1][0]:
                stack.pop()
            parent = stack[-1][1]
            val = val.strip()
            if not val:
                node: dict = {}
                parent[key.strip()] = node
                stack.append((indent, node))
            elif val.startswith("[") and val.endswith("]"):
                parent[key.strip()] = [v.strip().strip("\"'")
                                       for v in val[1:-1].split(",") if v.strip()]
            else:
                parent[key.strip()] = val.strip("\"'")
    return root
