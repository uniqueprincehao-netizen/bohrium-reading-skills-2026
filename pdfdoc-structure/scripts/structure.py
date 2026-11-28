"""Document structure: title block, section hierarchy, captions, references.

Everything here is evidence-driven: a block becomes a heading only if some
pinned signal (font size ratio, weight, numbering pattern, or a closed list of
canonical section names) fires.  No heading is invented to make the outline
look tidy.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from layout import Block

# ---------------------------------------------------------------- numbering

NUM_PATTERNS = [
    (3, re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{1,2})(?:\.(\d{1,2}))?\s+(\S.{0,110})$")),
    (2, re.compile(r"^(\d{1,2})\.(\d{1,2})\.?\s+([A-Z\u4e00-\u9fff].{0,110})$")),
    (1, re.compile(r"^(\d{1,2})\.?\s+([A-Z\u4e00-\u9fff].{0,110})$")),
    (1, re.compile(r"^([IVX]{1,5})\.\s+([A-Z].{0,110})$")),
    (1, re.compile(r"^([A-H])\.\s+([A-Z].{0,110})$")),
    (2, re.compile(r"^([A-H])\.(\d{1,2})\s+([A-Z].{0,110})$")),
]

CANON_L1 = {
    "abstract", "introduction", "related work", "background", "method", "methods",
    "methodology", "approach", "experiments", "experimental setup", "results",
    "discussion", "conclusion", "conclusions", "conclusion and future work",
    "future work", "references", "bibliography", "acknowledgments",
    "acknowledgements", "acknowledgment", "appendix", "appendices",
    "limitations", "evaluation", "analysis", "summary", "preliminaries",
    "摘要", "引言", "结论", "参考文献", "致谢", "方法", "实验", "结果", "讨论",
}

CANON_L2 = {
    "pre-training data", "fine-tuning", "training procedure", "model architecture",
    "dataset", "datasets", "metrics", "baselines", "implementation details",
}


def strip_lead_num(text: str):
    """Split '2.1 Method Name' -> ('2.1', 'Method Name', 2).  None if no number."""
    t = text.strip()
    for level, pat in NUM_PATTERNS:
        m = pat.match(t)
        if not m:
            continue
        groups = m.groups()
        number = ".".join(g for g in groups[:-1] if g)
        title = groups[-1].strip()
        if len(title.split()) > 22:  # a numbered sentence, not a heading
            continue
        if title[:1].islower():
            continue
        depth = min(level, number.count(".") + 1)
        return number, title, depth
    return None


def is_heading_candidate(b: Block, body_size: float, body_left: float) -> bool:
    if b.kind not in ("paragraph",):
        return False
    txt = b.text.strip()
    if not txt or len(txt) > 160:
        return False
    if txt.endswith((".", "。", ",", ";", ":")) and len(txt.split()) > 4:
        return False
    if len(b.lines) > 3:
        return False
    low = txt.lower().rstrip(" .:")
    if low in CANON_L1 or low in CANON_L2:
        return True
    if strip_lead_num(txt):
        return True
    big = body_size > 0 and b.size >= body_size * 1.10
    bold = b.bold_ratio >= 0.6
    short = len(txt.split()) <= 14
    if big and short:
        return True
    if bold and short and b.x0 <= body_left + 12:
        return True
    return False


def classify_headings(blocks: list[Block], body_size: float, body_left: float):
    """Mark heading blocks and give each a level + normalised number."""
    for b in blocks:
        if b.kind == "reference":
            continue
        if not is_heading_candidate(b, body_size, body_left):
            continue
        txt = b.text.strip()
        num = strip_lead_num(txt)
        low = txt.lower().rstrip(" .:")
        if num:
            number, title, level = num
            b.kind = "heading"
            b._number, b._title, b._level = number, title, level
        elif low in CANON_L1:
            b.kind = "heading"
            b._number, b._title, b._level = "", txt.rstrip(" .:"), 1
        elif low in CANON_L2:
            b.kind = "heading"
            b._number, b._title, b._level = "", txt.rstrip(" .:"), 2
        elif b.size >= body_size * 1.18:
            b.kind = "heading"
            b._number, b._title, b._level = "", txt.rstrip(" .:"), 1
        else:
            b.kind = "heading"
            b._number, b._title, b._level = "", txt.rstrip(" .:"), 2

    # A level inferred from numbering can overshoot (e.g. "3.1" when no "3." was
    # seen as a heading); clamp so the tree never skips a level.
    seen_levels: list[int] = []
    for b in blocks:
        if b.kind != "heading":
            continue
        lvl = getattr(b, "_level", 1)
        if seen_levels:
            lvl = min(lvl, max(seen_levels) + 1)
        seen_levels.append(lvl)
        b._level = lvl


def build_outline(blocks: list[Block]) -> list[dict]:
    """Sections with title, number, level, page, bbox and block span."""
    out = []
    heads = [b for b in blocks if b.kind == "heading"]
    for i, h in enumerate(heads):
        start = blocks.index(h)
        end = len(blocks)
        for b2 in blocks[start + 1:]:
            if b2.kind == "heading":
                end = blocks.index(b2)
                break
        out.append(
            {
                "order": h.order,
                "level": getattr(h, "_level", 1),
                "number": getattr(h, "_number", ""),
                "title": getattr(h, "_title", h.text.strip()),
                "page": h.page,
                "bbox": [round(v, 2) for v in h.bbox],
                "block_range": [h.order, blocks[end - 1].order if end - 1 >= start else h.order],
                "raw_text": h.text.strip(),
            }
        )
    return out


# ---------------------------------------------------------------- captions

CAP_RE = re.compile(
    r"^(fig(?:ure)?\.?|table|tab\.?|scheme|algorithm|listing|chart)\s*"
    r"([0-9]{1,3}|[IVX]{1,5}|[A-Z])"
    r"\s*[.:|\u2014-]?\s*(.*)$",
    re.I,
)


def parse_caption(text: str):
    """('figure'|'table'|..., number, caption body) or None."""
    m = CAP_RE.match(text.strip())
    if not m:
        return None
    kw = m.group(1).lower().rstrip(".")
    kind = {
        "fig": "figure", "figure": "figure", "table": "table", "tab": "table",
        "scheme": "scheme", "algorithm": "algorithm", "listing": "listing",
        "chart": "chart",
    }.get(kw)
    if not kind:
        return None
    number = m.group(2)
    body = m.group(3).strip()
    # "Table 1 shows ..." is a sentence in the body, not a caption
    if body[:1].islower() and len(body.split()) > 6:
        return None
    return kind, number, body


def attach_captions(blocks: list[Block], page_height_of):
    """Mark caption blocks and bind each to the nearest figure/table block."""
    caps = []
    for b in blocks:
        if b.kind not in ("paragraph",):
            continue
        pc = parse_caption(b.text)
        if not pc:
            continue
        kind, num, body = pc
        b.kind = "caption"
        b._cap_kind, b._cap_num, b._cap_body = kind, num, body
        caps.append(b)

    targets = [b for b in blocks if b.kind in ("table", "figure", "formula")]
    for c in caps:
        best, best_d = None, 1e9
        for t in targets:
            if t.page != c.page and abs(t.page - c.page) > 1:
                continue
            d = abs(t.y0 - c.y1) if t.y0 >= c.y0 else abs(c.y0 - t.y1)
            d += 400 * abs(t.page - c.page)
            if d < best_d:
                best, best_d = t, d
        c._cap_target = best.order if best is not None else None


# ---------------------------------------------------------------- references

def mark_references(blocks: list[Block]):
    """Everything after a References/Bibliography heading becomes reference."""
    start = None
    for b in blocks:
        if b.kind == "heading":
            t = b.text.strip().lower().rstrip(" .:")
            if t in ("references", "bibliography", "参考文献", "literature cited"):
                start = b.order
                break
    if start is None:
        return
    for b in blocks:
        if b.order <= start:
            continue
        # a heading ends the list: appendices come after the bibliography and
        # must not inherit its type
        if b.kind == "heading":
            break
        if b.kind in ("paragraph", "caption"):
            b.kind = "reference"


def split_reference_entries(blocks: list[Block]) -> list[dict]:
    """Group reference blocks into entries keyed by [n] / n. / author-year."""
    entries = []
    for b in blocks:
        if b.kind != "reference":
            continue
        txt = b.text.strip()
        if not txt:
            continue
        m = re.match(r"^\[(\d{1,3})\]|^(\d{1,3})\.\s", txt)
        entries.append(
            {
                "page": b.page,
                "bbox": [round(v, 2) for v in b.bbox],
                "order": b.order,
                "label": (m.group(1) or m.group(2)) if m else None,
                "text": txt,
            }
        )
    return entries


# ---------------------------------------------------------------- title block

def detect_title_block(blocks: list[Block], page1_blocks: list[Block], body_size: float):
    """Largest-font block(s) on page 1 above the abstract = title.

    The reference point is the page's own maximum font size, not a multiple of
    the body size: a paper set at 10pt body / 14.3pt title fails a 1.35x test
    and would lose its title entirely.  Adjacent same-size blocks are merged,
    because a wrapped title arrives as two blocks.
    """
    cands = [b for b in page1_blocks if b.kind == "paragraph" and b.lines]
    if not cands:
        return None, []
    top_size = max(c.size for c in cands)
    if top_size <= body_size * 1.02:
        # no typographic title (e.g. a scan): fall back to the first block only
        first = cands[0]
        first.kind = "title"
        return first.text.strip(), [first]

    title_blocks = [c for c in cands if c.size >= top_size * 0.97]
    title_blocks.sort(key=lambda b: b.y0)
    keep = [title_blocks[0]]
    for b in title_blocks[1:]:
        if b.y0 - keep[-1].y1 > max(2.2 * top_size, 26):
            break
        keep.append(b)
    title = " ".join(b.text.strip() for b in keep)
    for b in keep:
        b.kind = "title"
    return title, keep


AFFIL_RE = re.compile(
    r"(@|\buniversit|\binstitut|\bdepartment|\bschool\b|\blab\b|\binc\.|\bcollege\b|"
    r"\bcorrespond|\bemail\b|\bgoogle\b|\bmicrosoft\b|\bfacebook\b|大学|学院|研究所)",
    re.I,
)


EMAIL_RE = re.compile(r"[{\w.+-]+@[\w.-]+|@[\w.-]+\.\w+")
NAME_YEAR_RE = re.compile(r"^(?:[A-Z][\w.'-]+(?:\s+[A-Z][\w.'-]*){0,2})(?:\s*(?:,|and|&)\s*[A-Z][\w.'-]+.*)?$")


def looks_like_names(txt: str) -> bool:
    """A positive test for an author line, not a negative test for affiliation.

    Counting capitals rather than looking for the word "University" keeps
    "Jacob Devlin ... Google AI Language" as an author line while still
    rejecting "Google AI Language, Mountain View, CA" (which is all one case but
    carries a comma-separated address and digits).
    """
    if "@" in txt or re.search(r"\d{3,}", txt):
        return False
    toks = [t for t in re.split(r"\s+", txt.strip()) if t]
    if not (2 <= len(toks) <= 40):
        return False
    cap = sum(1 for t in toks if t[:1].isupper())
    return cap / len(toks) >= 0.5


def split_author_lines(b: Block):
    """Separate a title-page block into (author names, affiliation lines).

    Typesetters commonly emit names, lab and email as one text block with six
    lines (BERT does exactly this).  Splitting on the line is the only way to get
    an author list that stops where the affiliation starts, while the block
    itself keeps its full text for fidelity.
    """
    names, affil = [], []
    for l in b.lines:
        t = l.text.strip()
        if not t:
            continue
        if "@" in t or AFFIL_RE.search(t) or re.match(r"^\d", t) or len(t) > 120:
            affil.append(t)
        else:
            names.append(t)
    return " ".join(names), " ".join(affil)


def detect_authors(page1_blocks: list[Block], title_blocks: list[Block]):
    """Author line = first name-like block under the title; affiliation kept apart.

    Returns (authors, affiliation, blocks).
    """
    if not title_blocks:
        return None, None, []
    y_after = max(b.y1 for b in title_blocks)
    following = sorted(
        [b for b in page1_blocks if b.y0 >= y_after - 1 and b.kind == "paragraph"],
        key=lambda b: b.y0,
    )
    names, affil = [], []
    for b in following[:6]:
        if b.y0 - y_after > 150:
            break
        txt = b.text.strip()
        if not txt:
            continue
        if re.match(r"^(abstract|摘要)\b", txt, re.I):
            break
        if len(txt) > 400:
            break
        if not names:
            n, a = split_author_lines(b)
            if n and looks_like_names(n):
                names.append(b)
                b.kind = "author"
                if a:
                    affil.append(b)
                    b._affil_text = a
            continue
        # after the names, everything up to the abstract is affiliation
        affil.append(b)
        b.kind = "affiliation"
    authors = " | ".join(
        split_author_lines(b)[0] or b.text.strip() for b in names
    ) if names else None
    affil_txt = []
    for b in affil:
        affil_txt.append(getattr(b, "_affil_text", None) or b.text.strip())
    affiliation = " | ".join(a for a in affil_txt if a) if affil_txt else None
    return authors, affiliation, names + affil
