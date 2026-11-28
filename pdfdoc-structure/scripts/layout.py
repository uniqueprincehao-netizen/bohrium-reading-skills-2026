"""Layout analysis: page model, column detection, reading order, running heads.

Design notes
------------
The unit of work is a *text block* as reported by the PDF content stream, not a
line. Blocks are re-assembled into an ordered sequence by:

1. detecting the vertical gutter(s) of the page from a character-ink projection
   profile (not from block bboxes, which smear across the gutter for spanning
   elements such as titles and wide tables);
2. splitting page flow into horizontal *bands* delimited by full-width blocks;
3. ordering bands top-to-bottom, and inside a band columns left-to-right and
   then y-top-to-bottom.

That is what fixes the classic two-column failure where the right column of
page N gets glued onto the left column's last paragraph.
"""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from typing import Iterable


# --------------------------------------------------------------------------
# data model
# --------------------------------------------------------------------------


@dataclass
class Line:
    bbox: tuple[float, float, float, float]
    text: str
    size: float
    bold: bool
    italic: bool
    font: str
    chars: list = field(default_factory=list)  # raw char tuples, filled lazily

    @property
    def y0(self):
        return self.bbox[1]

    @property
    def y1(self):
        return self.bbox[3]

    @property
    def x0(self):
        return self.bbox[0]

    @property
    def x1(self):
        return self.bbox[2]


@dataclass
class Block:
    page: int  # 1-based
    bbox: tuple[float, float, float, float]
    lines: list[Line] = field(default_factory=list)
    kind: str = "paragraph"  # paragraph|heading|caption|table|figure|formula|reference|header|footer|list|abstract
    column: int = 0
    band: int = 0
    order: int = -1
    continued_from: int | None = None  # block order that continues into this one
    block_index_on_page: int = -1
    extracted_by: str = "text_layer"

    # ---- derived text views ----
    @property
    def text(self) -> str:
        return join_lines([l.text for l in self.lines])

    @property
    def raw_text(self) -> str:
        return "\n".join(l.text for l in self.lines)

    @property
    def x0(self):
        return self.bbox[0]

    @property
    def y0(self):
        return self.bbox[1]

    @property
    def x1(self):
        return self.bbox[2]

    @property
    def y1(self):
        return self.bbox[3]

    @property
    def width(self):
        return self.bbox[2] - self.bbox[0]

    @property
    def height(self):
        return self.bbox[3] - self.bbox[1]

    @property
    def size(self) -> float:
        """Dominant (most common) font size, weighted by character count."""
        if not self.lines:
            return 0.0
        sizes = []
        for l in self.lines:
            sizes.extend([l.size] * max(1, len(l.text)))
        return statistics.median(sizes)

    @property
    def bold_ratio(self) -> float:
        tot = sum(len(l.text) for l in self.lines) or 1
        b = sum(len(l.text) for l in self.lines if l.bold)
        return b / tot

    def as_dict(self) -> dict:
        return {
            "page": self.page,
            "bbox": [round(v, 2) for v in self.bbox],
            "kind": self.kind,
            "column": self.column,
            "order": self.order,
            "extracted_by": self.extracted_by,
        }


# --------------------------------------------------------------------------
# text normalisation
# --------------------------------------------------------------------------

_HYPHEN_TAIL = re.compile(r"[\u2010-\u2015-]$")
_SPACE_RUN = re.compile(r"[ \t\u00a0\u2000-\u200a\u202f\u205f]{2,}")


def join_lines(lines: Iterable[str], dehyphenate: bool = True) -> str:
    """Join physical lines into one logical string.

    Justified PDF text carries long runs of spaces (one per inter-word gap
    stretch); collapse them so the output is the sentence a reader sees, while
    keeping single spaces.  A trailing hyphen followed by a lowercase word on
    the next line is a line-break hyphen and is removed.
    """
    out = ""
    for i, raw in enumerate(lines):
        ln = _SPACE_RUN.sub(" ", raw).strip()
        if not ln:
            continue
        if not out:
            out = ln
            continue
        if dehyphenate and _HYPHEN_TAIL.search(out) and ln[:1].islower():
            # Two different breaks look identical here:
            #   "representa-" + "tion"  -> the hyphen is the break artefact, drop it
            #   "left-to-"   + "right"  -> the hyphen belongs to a compound, keep it
            # A fragment that already carries an inner hyphen is a compound.
            lastword = out.rsplit(" ", 1)[-1]
            if "-" in lastword[:-1]:
                out = out + ln
            else:
                out = _HYPHEN_TAIL.sub("", out) + ln
        elif out.endswith("-") and ln[:1].isdigit():
            out = out + ln  # page-range / compound split at hyphen
        else:
            out = out + " " + ln
    return out


# --------------------------------------------------------------------------
# ink projection / gutter detection
# --------------------------------------------------------------------------


def _ink_profile(chars, y_lo, y_hi, x_lo, x_hi, bin_w=1.5):
    """Character-count ink profile along x, restricted to a vertical range."""
    n = max(1, int((x_hi - x_lo) / bin_w) + 1)
    prof = [0] * n
    for c in chars:
        x0, y0, x1, y1 = c[0], c[1], c[2], c[3]
        cy = (y0 + y1) / 2
        if cy < y_lo or cy > y_hi:
            continue
        i = int(((x0 + x1) / 2 - x_lo) / bin_w)
        if 0 <= i < n:
            prof[i] += 1
    return prof, bin_w


def find_gutters(chars, body_box, min_gap_pt=6.0, y_range=None):
    """Return [x_center...] of vertical whitespace corridors that split columns.

    A gutter must be a run of near-empty bins at least `min_gap_pt` wide whose
    centre lies in the middle half of the text area, and must be crossed by
    blocks on both sides (checked by the caller).
    """
    if not chars:
        return []
    x_lo, _, x_hi, _ = body_box
    if y_range:
        y_lo, y_hi = y_range
    else:
        y_lo, y_hi = body_box[1], body_box[3]
    prof, bin_w = _ink_profile(chars, y_lo, y_hi, x_lo, x_hi)
    if not prof:
        return []
    peak = max(prof) or 1
    thresh = max(1, peak * 0.02)
    page_w = x_hi - x_lo
    gutters = []
    run_start = None
    for i, v in enumerate(prof + [peak]):
        empty = v <= thresh
        if empty and run_start is None:
            run_start = i
        elif not empty and run_start is not None:
            width = (i - run_start) * bin_w
            centre = x_lo + (run_start + i) / 2 * bin_w
            if width >= min_gap_pt and x_lo + 0.22 * page_w < centre < x_hi - 0.22 * page_w:
                gutters.append((centre, width))
            run_start = None
    # keep the widest, drop neighbours closer than 20pt (same corridor measured twice)
    gutters.sort(key=lambda g: -g[1])
    kept = []
    for c, w in gutters:
        if all(abs(c - kc) > 20 for kc, _ in kept):
            kept.append((c, w))
    # A real gutter is straddled by text at the same height on almost every row.
    # A corridor that appears only because short lines end at different x is not.
    kept = [(c, w) for (c, w) in kept if _straddle_ratio(chars, c, y_lo, y_hi) >= 0.5]
    return sorted(c for c, _ in kept)


def _straddle_ratio(chars, gx, y_lo, y_hi, tol=3.0):
    """Share of text rows that have glyphs on both sides of `gx`."""
    if not chars:
        return 0.0
    rows: dict[int, list[int]] = {}
    for c in chars:
        cy = (c[1] + c[3]) / 2
        if cy < y_lo or cy > y_hi:
            continue
        key = int(cy / tol)
        rows.setdefault(key, []).append(int((c[0] + c[2]) / 2))
    if not rows:
        return 0.0
    both = sum(1 for xs in rows.values() if any(x < gx for x in xs) and any(x > gx for x in xs))
    return both / len(rows)


def find_gutters_banded(chars, body_box, min_gap_pt=6.0, min_votes=2):
    """Gutter detection that survives a full-width element at the top of a page.

    A page whose first third is a spanning figure has ink in the gutter for that
    part of the page, so a whole-page projection finds no corridor.  Instead the
    page is scanned in overlapping vertical windows and each candidate corridor
    votes; corridors seen in at least `min_votes` windows are kept.
    """
    if not chars:
        return []
    y0, y1 = body_box[1], body_box[3]
    h = y1 - y0
    if h <= 0:
        return []
    windows = [(y0, y1)]
    if h > 260:
        for frac0 in (0.0, 0.2, 0.4, 0.5, 0.6):
            windows.append((y0 + frac0 * h, y1))

    votes: dict[float, int] = {}
    for yr in windows:
        for c in find_gutters(chars, body_box, min_gap_pt, y_range=yr):
            key = round(c / 4) * 4
            votes[key] = votes.get(key, 0) + 1
    best = max(votes.values()) if votes else 0
    need = max(1, min(min_votes, best))
    kept = sorted(c for c, v in votes.items() if v >= need)
    # collapse neighbours
    out = []
    for c in kept:
        if not out or c - out[-1] > 24:
            out.append(c)
    return out


def column_bounds(gutters, body_box):
    """Turn gutter centres into [(x0,x1), ...] column x-ranges."""
    x_lo, _, x_hi, _ = body_box
    edges = [x_lo] + list(gutters) + [x_hi]
    return [(edges[i], edges[i + 1]) for i in range(len(edges) - 1)]


def assign_column(block: Block, cols, body_box) -> int:
    """Column index of a block; -1 means 'spans the gutter' (full width)."""
    if len(cols) == 1:
        return 0
    x_lo, x_hi = body_box[0], body_box[2]
    body_w = x_hi - x_lo
    # A block that starts left of the first gutter and ends right of the last one
    # is a spanning element (title, wide table) regardless of its exact edges.
    if block.x0 < cols[0][1] - 6 and block.x1 > cols[-1][0] + 6:
        return -1
    # otherwise pick the column with the largest horizontal overlap
    best, best_ov = 0, -1.0
    for i, (c0, c1) in enumerate(cols):
        ov = max(0.0, min(block.x1, c1) - max(block.x0, c0))
        if ov > best_ov:
            best, best_ov = i, ov
    # a block narrower than half the body but sitting mostly outside every
    # column (marginal note) is still attributed to its nearest column
    return best


# --------------------------------------------------------------------------
# running heads / feet
# --------------------------------------------------------------------------


def _norm_running(text: str) -> str:
    t = re.sub(r"\d+", "#", text.strip())
    t = re.sub(r"\s+", " ", t)
    return t.lower()


def detect_running_heads(pages_blocks, page_heights, top_frac=0.105, bot_frac=0.90):
    """Find page furniture (running heads, feet, page numbers) to exclude.

    A marginal block is *not* automatically furniture: a section heading that
    happens to start a column at the top of a page lives in the same band, and
    treating it as a header silently deletes "References" from the outline.  So
    the test is repetition (>=40% of pages, digit-normalised) or "is a bare page
    number".  Everything else stays in the body, where it can still be audited.
    """
    n = len(pages_blocks)
    counts: dict[str, int] = {}
    for blocks in pages_blocks:
        seen = set()
        for b in blocks:
            if not 3 <= len(b.text.strip()) <= 90:
                continue
            seen.add(_norm_running(b.text))
        for t in seen:
            counts[t] = counts.get(t, 0) + 1
    need = max(2, int(round(n * 0.4)))
    repeated = {t for t, c in counts.items() if c >= need} if n >= 2 else set()

    heads, feet = set(), set()
    for pi, blocks in enumerate(pages_blocks):
        h = page_heights[pi]
        for b in blocks:
            t = _norm_running(b.text)
            bare_page_no = bool(re.fullmatch(r"#+|[-–— ]*#+[-–— ]*|page #+", t))
            if b.y1 < h * top_frac or b.y0 > h * bot_frac:
                if t in repeated or bare_page_no:
                    if b.y0 > h * bot_frac:
                        b.kind = "footer"
                        feet.add(t)
                    else:
                        b.kind = "header"
                        heads.add(t)
    return heads, feet


# --------------------------------------------------------------------------
# reading order
# --------------------------------------------------------------------------


def order_page(blocks: list[Block], cols, body_box):
    """Assign band / column / order for one page's body blocks.

    Bands are delimited by full-width blocks: everything above the first
    spanning element forms band 0, the spanning element itself is its own
    single-item band, and so on.  This keeps a wide table between two
    two-column regions in the right place.
    """
    span = [b for b in blocks if b.column == -1]
    span.sort(key=lambda b: b.y0)
    for b in span:
        b.band = -2  # own band, handled below

    cursors = []  # (y_top, y_bottom, band_index) of spanning separators
    band = 0
    for b in blocks:
        if b.column == -1:
            continue
        # count separators fully above this block
        band = sum(1 for s in span if s.y1 <= b.y0 + 2)
        b.band = band * 2 + 1  # odd bands = columnar regions
    for i, s in enumerate(span):
        s.band = i * 2 + 2  # even bands = spanning element

    blocks_sorted = sorted(
        blocks,
        key=lambda b: (
            b.band,
            b.column if b.column >= 0 else 0,
            round(b.y0, 1),
            round(b.x0, 1),
        ),
    )
    return blocks_sorted


def link_page_continuations(ordered: list[Block]):
    """Join a paragraph that runs off the bottom of page N into page N+1.

    Only body paragraphs qualify; the heuristic is that the earlier block does
    not end with terminal punctuation and its column is the last one used on
    that page (or the text ends with a trailing hyphen).
    """
    for i in range(len(ordered) - 1):
        a, b = ordered[i], ordered[i + 1]
        if a.kind != "paragraph" or b.kind != "paragraph":
            continue
        if b.page != a.page + 1:
            continue
        ta, tb = a.text.rstrip(), b.text.lstrip()
        if not ta or not tb:
            continue
        soft_end = not re.search(r"[.!?:;\"'\u201d\u2019)\]%]$", ta)
        if soft_end and (tb[0].islower() or ta.endswith("-")):
            b.continued_from = a.order


# --------------------------------------------------------------------------
# footnotes
# --------------------------------------------------------------------------

_FN_MARK = re.compile(r"^(\d{1,3}|[*\u2020\u2021\u00a7\u00b6])(?=[^\d\s])")


def detect_footnotes(blocks, body_size, page_heights=(), fig_boxes=()):
    """Mark footnotes: smaller type at the foot of a page/column.

    Three conditions, all needed:
      * the block is set smaller than the body (<=0.93em);
      * it sits in the lower part of the page (below 72% of the height and below
        the last full-size line of that page);
      * it is not part of the reference list and not an axis label of a figure.

    Without the positional test, a page that is entirely typeset in 8pt (a
    reference list) is relabelled "footnote" wholesale; without the size test,
    the last paragraph before the page number is.
    """
    by_page: dict[int, list] = {}
    for b in blocks:
        if b.kind not in ("paragraph",):
            continue
        by_page.setdefault(b.page, []).append(b)

    for pno, blist in by_page.items():
        page_h = page_heights[pno - 1] if page_heights and pno - 1 < len(page_heights) else 842
        # per-page body size: a paper can mix 10pt abstract pages with 10.9pt
        # body pages, and a document-wide median then marks whole pages small
        sizes = []
        for b in blist:
            sizes.extend([b.size] * max(1, len(b.text)))
        page_body = statistics.median(sizes) if sizes else body_size
        main = [b for b in blist if b.size >= page_body * 0.95]
        main_bottom = max((b.y1 for b in main), default=0)
        figs = [f for f in fig_boxes if f[0] == pno]
        for b in blist:
            if b.size > page_body * 0.93:
                continue
            if b.y0 < max(main_bottom - 4, page_h * 0.72):
                continue
            near_fig = any(
                abs(b.y0 - f[2]) < 40 or abs(b.y1 - f[1]) < 40 or
                (f[1] - 4 <= b.y0 and b.y1 <= f[2] + 4)
                for f in figs
            )
            if near_fig:
                b.kind = "figure_label"
                continue
            b.kind = "footnote"
            m = _FN_MARK.match(b.text.strip())
            if m:
                b._fn_marker = m.group(1)


# --------------------------------------------------------------------------
# fragment stitching
# --------------------------------------------------------------------------


def merge_adjacent_fragments(blocks, gap_factor=0.95, v_overlap=0.6):
    """Stitch text fragments that belong to one visual line.

    A single printed word can arrive as several text objects: the italic ``x``,
    the superscript ``2`` and the upright ``+ 1`` are placed separately by the
    typesetter, so the extractor returns three blocks.  Left alone, that turns one
    equation into three headings.  Two fragments are joined when they overlap
    vertically and are separated horizontally by less than about one em - the
    gap a normal word space occupies.
    """
    if len(blocks) < 2:
        return blocks
    n = len(blocks)
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    order = sorted(range(n), key=lambda i: (blocks[i].page, round(blocks[i].y0, 1)))
    for ii, i in enumerate(order):
        a = blocks[i]
        if a.kind in ("header", "footer"):
            continue
        for j in order[ii + 1:]:
            b = blocks[j]
            if b.page != a.page:
                break
            if b.kind in ("header", "footer"):
                continue
            if b.y0 > a.y1:
                break
            ov = min(a.y1, b.y1) - max(a.y0, b.y0)
            small_h = max(1.0, min(a.height, b.height))
            if ov / small_h < v_overlap:
                continue
            gap = max(a.x0, b.x0) - min(a.x1, b.x1)
            em = max(a.size or 10, b.size or 10)
            if gap > gap_factor * em:
                continue
            if gap < -0.9 * em:  # one sits on top of the other
                continue
            union(i, j)

    groups: dict[int, list[int]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)

    out = []
    for root, idxs in groups.items():
        if len(idxs) == 1:
            out.append(blocks[idxs[0]])
            continue
        members = sorted((blocks[i] for i in idxs), key=lambda b: (round(b.y0, 1), b.x0))
        base = members[0]
        lines = []
        for m in members:
            lines.extend(m.lines)
        lines.sort(key=lambda l: (round(l.y0, 1), l.x0))
        base.lines = lines
        base.bbox = (
            min(m.x0 for m in members), min(m.y0 for m in members),
            max(m.x1 for m in members), max(m.y1 for m in members),
        )
        base._merged_fragments = len(members)
        out.append(base)
    out.sort(key=lambda b: (b.page, b.y0, b.x0))
    return out


def validate_columns(chars, cols, min_share=0.06):
    """Drop gutters that would carve the page into implausible columns.

    A page with a sparse paragraph leaves several empty vertical corridors, and
    taking all of them yields a five-column page.  A real column holds a real
    share of the page's characters; anything below `min_share` is noise and is
    merged into its neighbour.
    """
    if len(cols) <= 1:
        return cols
    counts = [0] * len(cols)
    total = 0
    for c in chars:
        cx = (c[0] + c[2]) / 2
        for i, (c0, c1) in enumerate(cols):
            if c0 <= cx < c1:
                counts[i] += 1
                total += 1
                break
    if total == 0:
        return cols
    while len(cols) > 1:
        shares = [c / total for c in counts]
        if min(shares) >= min_share:
            break
        k = shares.index(min(shares))
        # merge the starving column into its wider neighbour
        left = k - 1 if k > 0 else None
        right = k + 1 if k + 1 < len(cols) else None
        if left is None:
            j = right
        elif right is None:
            j = left
        else:
            j = left if counts[left] >= counts[right] else right
        lo, hi = min(k, j), max(k, j)
        merged = (cols[lo][0], cols[hi][1])
        cols = cols[:lo] + [merged] + cols[hi + 1:]
        counts = counts[:lo] + [counts[lo] + counts[hi]] + counts[hi + 1:]
    return cols


def columns_from_blocks(blocks, body_box, min_len=40, min_width_frac=0.22,
                        max_width_frac=0.52, tol_frac=0.03):
    """Infer columns from where *paragraphs* start, not from ink.

    Ink projection alone is fooled by any wide table: its cell gaps look like
    corridors, and each of them votes for a column edge.  Paragraph left edges
    cluster at exactly one x per column, so clustering them is stable; short
    blocks (table cells, labels, page numbers) are excluded because their left
    edges say nothing about the column grid.
    """
    body_w = body_box[2] - body_box[0]
    if body_w <= 0:
        return [(body_box[0], body_box[2])]
    # Only blocks whose measure is a column width can vote.  A block that is
    # wider than half the body is an indented full-width element (figure
    # caption, long display line) and its left edge is not a column edge.
    seq = [
        b for b in blocks
        if b.kind == "paragraph"
        and len(b.text) >= min_len
        and body_w * min_width_frac <= b.width <= body_w * max_width_frac
    ]
    if len(seq) < 3:
        return [(body_box[0], body_box[2])]
    xs = sorted(b.x0 for b in seq)
    clusters, cur = [], [xs[0]]
    tol = body_w * tol_frac
    for x in xs[1:]:
        if x - cur[-1] <= tol:
            cur.append(x)
        else:
            clusters.append(cur)
            cur = [x]
    clusters.append(cur)
    need = max(1, round(len(seq) * 0.12))
    starts = sorted(sum(c) / len(c) for c in clusters if len(c) >= need)
    if len(starts) > 4:  # implausible for a research paper; keep the strongest
        counts = sorted(((sum(1 for b in seq if abs(b.x0 - st) <= tol), st) for st in starts),
                        reverse=True)[:4]
        starts = sorted(st for _, st in counts)
    if len(starts) <= 1:
        return [(body_box[0], body_box[2])]
    # The boundary sits between the *right edge* of one column's text and the
    # next column's start, not midway between the two starts: a two-column page
    # has a gutter, not a symmetric split.
    rights = []
    for i, st in enumerate(starts):
        nxt = starts[i + 1] if i + 1 < len(starts) else None
        # a block that reaches into the next column is a spanning element (wide
        # table, title); its right edge says nothing about this column's measure
        members = [
            b.x1 for b in seq
            if abs(b.x0 - st) <= tol and (nxt is None or b.x1 <= nxt - 5)
        ]
        rights.append(_pct(members, 92) if members else st)

    edges = [body_box[0]]
    for i in range(len(starts) - 1):
        edges.append((rights[i] + starts[i + 1]) / 2)
    edges.append(body_box[2])
    return [(edges[i], edges[i + 1]) for i in range(len(edges) - 1)]


def _pct(vals, q):
    if not vals:
        return 0.0
    s = sorted(vals)
    i = min(len(s) - 1, max(0, int(round(q / 100 * (len(s) - 1)))))
    return s[i]
