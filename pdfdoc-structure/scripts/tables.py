"""Table reconstruction.

Two paths, both keeping cell geometry so a reader can audit any cell:

* ``vector``   - the page draws rules; ``page.find_tables`` gives the grid.
                 Cell *text* is NOT taken from ``extract()``: inside a cell the
                 PDF content stream is not in reading order (a math-mode
                 ``93.2`` is emitted as ``93`` + a dropped-period span), so text
                 is rebuilt from characters sorted by (baseline, x).
* ``borderless`` - booktabs / no-rule tables.  Rows come from y-clustering of
                 characters, columns from whitespace corridors that are
                 consistent across rows.

Merge rules: ``rowspan``/``colspan`` are recovered from the cell bbox spanning
several grid slots, never guessed from empty strings.  Tables continuing across
a page break are merged when the column count matches and the caption or the
page position says "continued".
"""

from __future__ import annotations

import re
import statistics

import pymupdf

pymupdf_Rect = pymupdf.Rect

from layout import Block, join_lines

CELL_GAP = 2.2  # pt; horizontal gap that separates two cells inside a line


def _chars_in(page, rect, exclude=()):
    """Character tuples (x0,y0,x1,y1,origin_y,origin_x,char,size,font) in rect."""
    if not isinstance(rect, pymupdf.Rect):
        rect = pymupdf.Rect(*rect)
    out = []
    raw = page.get_text("rawdict", clip=rect)
    for b in raw.get("blocks", []):
        for l in b.get("lines", []):
            for s in l["spans"]:
                for c in s["chars"]:
                    x0, y0, x1, y1 = c["bbox"]
                    ox, oy = c["origin"]
                    # clip= filters on glyph bbox overlap; a glyph half outside the
                    # cell still arrives.  Keep only glyphs whose origin is inside,
                    # or a neighbouring line leaks into the cell.
                    if not (rect.x0 - 0.6 <= ox <= rect.x1 + 0.6 and
                            rect.y0 - 0.6 <= oy <= rect.y1 + 0.6):
                        continue
                    if any(e[0] <= ox <= e[2] and e[1] <= oy <= e[3] for e in exclude):
                        continue
                    out.append((x0, y0, x1, y1, oy, ox, c["c"], s["size"], s["font"]))
    out.sort(key=lambda t: (round(t[4], 1), t[5]))
    return out


def cell_text(page, rect, exclude=()):
    """Rebuild a cell's text from character geometry.

    Rows are recovered by clustering on the glyph baseline (not bbox top, which
    differs for superscripts).  A hinted baseline within 0.45em joins the row.
    """
    chars = _chars_in(page, rect, exclude)
    if not chars:
        return "", []
    chars.sort(key=lambda t: (t[4], t[5]))
    rows, cur = [], [chars[0]]
    for c in chars[1:]:
        prev = cur[-1]
        tol = max(1.6, 0.45 * max(c[7], prev[7]))
        if abs(c[4] - prev[4]) <= tol:
            cur.append(c)
        else:
            rows.append(cur)
            cur = [c]
    rows.append(cur)

    lines, spans = [], []
    for row in rows:
        row.sort(key=lambda t: t[5])
        parts, buf, last_x1 = [], "", None
        for c in row:
            if last_x1 is not None and c[0] - last_x1 > CELL_GAP:
                if buf:
                    parts.append(buf)
                buf = ""
            buf += c[6]
            last_x1 = c[2]
        if buf:
            parts.append(buf)
        lines.append(" ".join(p for p in parts if p))
    text = join_lines(lines)
    return text, chars


def _span_map(cells):
    """From rows[i].cells (None = covered) derive (rowspan, colspan) per cell."""
    # slot grid: rows x cols; each slot holds the bbox of the owning cell
    bboxes = {}
    for r, row in enumerate(cells):
        for c, box in enumerate(row):
            if box is not None:
                bboxes[(r, c)] = tuple(round(v, 1) for v in box)
    spans = {}
    for (r, c), box in bboxes.items():
        # colspan: how many distinct columns does this bbox cover?
        widest = 0
        for cc in range(len(cells[0])):
            for rr in range(len(cells)):
                b = bboxes.get((rr, cc))
                if b == box:
                    widest = max(widest, cc)
        cols_covered = [cc for cc in range(len(cells[0])) if any(
            bboxes.get((rr, cc)) == box for rr in range(len(cells)))]
        rows_covered = [rr for rr in range(len(cells)) if any(
            bboxes.get((rr, cc)) == box for cc in range(len(cells[0])))]
        spans[(r, c)] = (
            max(1, (max(rows_covered) - min(rows_covered) + 1)) if rows_covered else 1,
            max(1, len(cols_covered)),
        )
    return spans


def extract_vector_tables(doc, page, block: Block | None = None, clip=None):
    """Tables whose grid is drawn with rules.  Returns list of table dicts.

    `clip` is essential on a two-column page: two side-by-side tables are a
    single connected rule network to a page-level detector, and it will happily
    return one 5-column table where the page shows two 2-column and 3-column
    tables.  Clipping to the column keeps them apart.
    """
    try:
        if clip is not None:
            found = page.find_tables(strategy="lines", clip=clip)
        else:
            found = page.find_tables(strategy="lines")
    except Exception:
        return []
    tables = []
    for ti, t in enumerate(found.tables):
        if t.row_count < 2 or t.col_count < 2:
            continue
        if block is not None and not _overlaps(t.bbox, block.bbox, 0.3):
            continue
        rows = [list(r.cells) for r in t.rows]
        spans = _span_map(rows)
        cells = []
        grid = []
        for r, row in enumerate(rows):
            line = []
            for c, box in enumerate(row):
                if box is None:
                    line.append("")
                    continue
                rs, cs = spans.get((r, c), (1, 1))
                txt, _ = cell_text(page, box)
                cells.append(
                    {
                        "r": r,
                        "c": c,
                        "row_span": rs,
                        "col_span": cs,
                        "text": txt,
                        "bbox": [round(v, 2) for v in box],
                    }
                )
                line.append(txt)
                if cs > 1:
                    line.extend([""] * (cs - 1))
            grid.append(line[: t.col_count])

        n_rows, n_cols = t.row_count, t.col_count
        # confidence: penalise ragged grids and cells with no text at all
        filled = sum(1 for row in grid for v in row if v.strip())
        conf = 0.55 + 0.45 * min(1.0, filled / max(1, n_rows * n_cols))
        tables.append(
            {
                "page": page.number + 1,
                "pages": [page.number + 1],
                "bbox": [round(v, 2) for v in t.bbox],
                "n_rows": n_rows,
                "n_cols": n_cols,
                "cells": cells,
                "grid": grid,
                "header": grid[0] if grid else [],
                "caption": None,
                "extracted_by": "vector_rules+char_geometry",
                "confidence": round(conf, 3),
                "warnings": [],
            }
        )
    return tables


# ------------------------------------------------------------- borderless


def _cluster(values, tol):
    groups, cur = [], [values[0]]
    for v in values[1:]:
        if v - cur[-1] <= tol:
            cur.append(v)
        else:
            groups.append(cur)
            cur = [v]
    groups.append(cur)
    return groups


def extract_borderless(page, rect, min_rows=3):
    """Reconstruct a rule-less table inside `rect` using token alignment."""
    chars = _chars_in(page, rect)
    if len(chars) < 40:
        return None
    chars.sort(key=lambda t: (t[4], t[5]))
    rows, cur = [], [chars[0]]
    for c in chars[1:]:
        if abs(c[4] - cur[-1][4]) <= max(1.6, 0.4 * c[7]):
            cur.append(c)
        else:
            rows.append(cur)
            cur = [c]
    rows.append(cur)
    rows = [r for r in rows if len(r) >= 2]
    if len(rows) < min_rows:
        return None

    # tokens per row, split on horizontal gaps
    row_tokens = []
    for row in rows:
        row.sort(key=lambda t: t[5])
        toks, buf, last = [], [], None
        for c in row:
            if last is not None and c[0] - last > CELL_GAP:
                if buf:
                    toks.append(buf)
                buf = []
            buf.append(c)
            last = c[2]
        if buf:
            toks.append(buf)
        row_tokens.append(toks)

    widths = [len(t) for t in row_tokens]
    modal = statistics.mode(widths) if widths else 0
    if modal < 2:
        return None
    keep = [i for i, w in enumerate(widths) if w == modal]
    if len(keep) < min_rows:
        return None

    # column centres from the modal rows, clustered
    centres = sorted(
        (sum(ch[5] for ch in row_tokens[i][k]) / len(row_tokens[i][k]))
        for i in keep
        for k in range(modal)
    )
    col_centres = [statistics.mean(g) for g in _cluster(centres, 14.0)]
    if len(col_centres) < 2:
        return None

    def nearest_col(cx):
        return min(range(len(col_centres)), key=lambda i: abs(col_centres[i] - cx))

    grid = [["" for _ in col_centres] for _ in row_tokens]
    for ri, toks in enumerate(row_tokens):
        for tok in toks:
            cx = sum(ch[5] for ch in tok) / len(tok)
            ci = nearest_col(cx)
            txt = "".join(ch[6] for ch in sorted(tok, key=lambda t: t[5]))
            grid[ri][ci] = (grid[ri][ci] + " " + txt).strip()

    filled = sum(1 for row in grid for v in row if v.strip())
    density = filled / (len(grid) * len(col_centres))
    if density < 0.45:
        return None
    return {
        "page": page.number + 1,
        "pages": [page.number + 1],
        "bbox": [round(v, 2) for v in rect],
        "n_rows": len(grid),
        "n_cols": len(col_centres),
        "cells": [
            {
                "r": r,
                "c": c,
                "row_span": 1,
                "col_span": 1,
                "text": grid[r][c],
                "bbox": None,
            }
            for r in range(len(grid))
            for c in range(len(col_centres))
        ],
        "grid": grid,
        "header": grid[0] if grid else [],
        "extracted_by": "borderless_token_alignment",
        "confidence": round(0.35 + 0.3 * density, 3),
        "warnings": [
            "cell boundaries inferred from token alignment (no usable vertical "
            "rules); row/column ownership is not guaranteed - verify against the page image"
        ],
    }


# ----------------------------------------------------------------- merges


def trim_empty_edges(t):
    """Trim empty margins and rebase the retained cells to the trimmed grid."""
    if not t["grid"]:
        return t
    width = max(map(len, t["grid"]))
    grid = [list(row) + [""] * (width - len(row)) for row in t["grid"]]
    occupied = [(r, c) for r, row in enumerate(grid) for c, value in enumerate(row)
                if (value or "").strip()]
    if not occupied:
        return t
    rows, cols = zip(*occupied)
    top, bottom, left, right = min(rows), max(rows) + 1, min(cols), max(cols) + 1
    if (top, bottom, left, right) == (0, len(grid), 0, width):
        return t
    cells = []
    for cell in t["cells"]:
        r, c = cell["r"], cell["c"]
        if top <= r < bottom and left <= c < right:
            cells.append({**cell, "r": r - top, "c": c - left,
                          "row_span": min(cell.get("row_span", 1), bottom - r),
                          "col_span": min(cell.get("col_span", 1), right - c)})
    grid = [row[left:right] for row in grid[top:bottom]]
    t.update(grid=grid, cells=cells, n_rows=len(grid), n_cols=right - left, header=grid[0])
    t["warnings"].append("Empty table margins trimmed; cell indices remapped to the grid")
    return t


def merge_continued_tables(tables):
    """Keep a per-page locator for each part of a continued table."""
    out = []
    for table in sorted(tables, key=lambda t: (t["page"], t["bbox"][1])):
        page = table["page"]
        table["cells"] = [dict(cell, page=page) for cell in table["cells"]]
        table["page_regions"] = [{"page": page, "bbox": list(table["bbox"])}]
        prev = out[-1] if out else None
        if prev is None or page != prev["pages"][-1] + 1 or table["n_cols"] != prev["n_cols"]:
            out.append(table)
            continue
        before, after = prev.get("caption") or {}, table.get("caption") or {}
        n0, n1 = before.get("number"), after.get("number")
        normalize = lambda row: tuple(" ".join((value or "").casefold().split()) for value in row)
        same_header = normalize(prev["header"]) == normalize(table["header"]) and any(table["header"])
        caption = after.get("text") or ""
        explicit = table.get("continued") or re.search(r"\bcontinued\b|续表|接上表", caption, re.I)
        if (n0 is not None and n1 is not None and str(n0) != str(n1)) or not (
                explicit or (prev.get("open_bottom") and same_header and not caption)):
            out.append(table)
            continue
        drop_header = int(same_header and not any(c["r"] == 0 and c.get("row_span", 1) > 1
                                                  for c in table["cells"]))
        offset = prev["n_rows"]
        prev["grid"].extend(table["grid"][drop_header:])
        prev["cells"].extend(dict(c, r=c["r"] + offset - drop_header)
                             for c in table["cells"] if c["r"] >= drop_header)
        prev["n_rows"] = len(prev["grid"])
        prev["pages"].append(page)
        prev["page_regions"].extend(table["page_regions"])
        prev["open_bottom"] = bool(table.get("open_bottom"))
        prev["continued"] = True
        note = " (repeated header omitted)" if drop_header else ""
        prev["warnings"].append(f"Continuation from physical page {page}{note}")
    return out


def _union(a, b):
    return [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]


def _overlaps(a, b, frac=0.5):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return small > 0 and inter / small >= frac


def table_to_markdown(grid, max_col_width=60):
    if not grid:
        return ""
    ncol = max(len(r) for r in grid)
    rows = [r + [""] * (ncol - len(r)) for r in grid]
    rows = [[(c or "").replace("|", "\\|").strip() for c in r] for r in rows]
    out = ["| " + " | ".join(rows[0]) + " |", "|" + "|".join(["---"] * ncol) + "|"]
    for r in rows[1:]:
        out.append("| " + " | ".join(r) + " |")
    return "\n".join(out)


# --------------------------------------------------- rule-driven table regions


def rules_in(page, rect):
    """Horizontal / vertical rule segments fully inside a rectangle."""
    hs, vs = [], []
    try:
        drawings = page.get_drawings()
    except Exception:
        return hs, vs
    for d in drawings:
        for it in d.get("items", []):
            if it[0] == "l":
                p1, p2 = it[1], it[2]
                x0, y0, x1, y1 = p1.x, p1.y, p2.x, p2.y
            elif it[0] == "re":
                r = it[1]
                x0, y0, x1, y1 = r.x0, r.y0, r.x1, r.y1
                if abs(x1 - x0) < 3:
                    x1 = x0
                elif abs(y1 - y0) < 3:
                    y1 = y0
            else:
                continue
            lo_x, hi_x = min(x0, x1), max(x0, x1)
            lo_y, hi_y = min(y0, y1), max(y0, y1)
            if not (rect.x0 - 2 <= lo_x and hi_x <= rect.x1 + 2):
                continue
            if not (rect.y0 - 2 <= lo_y and hi_y <= rect.y1 + 2):
                continue
            if abs(y1 - y0) < 1.5 and abs(x1 - x0) > 20:
                hs.append((lo_x, hi_x, (y0 + y1) / 2))
            elif abs(x1 - x0) < 1.5 and abs(y1 - y0) > 6:
                vs.append(((lo_y + hi_y) / 2, (x0 + x1) / 2))
    return hs, vs


def _rule_runs(hs, y_tol=2.5, x_gap=6.0):
    """Collapse h-segments into continuous rule lines: (y, x0, x1).

    Segments sharing a y but separated by a real horizontal gap are two
    different tables printed side by side; joining them invents a table that
    spans the column gutter.
    """
    if not hs:
        return []
    hs = sorted(hs, key=lambda h: (h[2], h[0]))
    ys = sorted(set(round(h[2], 1) for h in hs))
    runs = []
    for gy in _cluster(ys, y_tol):
        members = [h for h in hs if gy[0] - y_tol <= round(h[2], 1) <= gy[-1] + y_tol]
        members.sort(key=lambda h: h[0])
        cur = list(members[0][:2])
        for m in members[1:]:
            if m[0] - cur[1] <= x_gap:
                cur[1] = max(cur[1], m[1])
            else:
                runs.append((sum(gy) / len(gy), cur[0], cur[1]))
                cur = list(m[:2])
        runs.append((sum(gy) / len(gy), cur[0], cur[1]))
    runs.sort(key=lambda r: (r[0], r[1]))
    return runs


def table_regions(page, rect, max_gap=230.0):
    """Group continuous rules into candidate table regions (top rule..bottom rule)."""
    hs, vs = rules_in(page, rect)
    if len(hs) < 2:
        return []
    runs = _rule_runs(hs)
    groups, cur = [], [runs[0]]
    for r in runs[1:]:
        prev = cur[-1]
        ov = max(0.0, min(prev[2], r[2]) - max(prev[1], r[1]))
        small = max(1.0, min(prev[2] - prev[1], r[2] - r[1]))
        if r[0] - prev[0] <= max_gap and ov / small >= 0.55:
            cur.append(r)
        else:
            groups.append(cur)
            cur = [r]
    groups.append(cur)

    regions = []
    for g in groups:
        if len(g) < 2:
            continue
        x0 = min(c[1] for c in g)
        x1 = max(c[2] for c in g)
        y0, y1 = g[0][0], g[-1][0]
        n_v = sum(1 for v in vs if y0 - 3 <= v[0] <= y1 + 3 and x0 - 3 <= v[1] <= x1 + 3)
        regions.append({"rect": (x0, y0, x1, y1), "n_h_rules": len(g), "n_v_rules": n_v})
    return regions


def _split_at_gutters(rect, gutters):
    """Cut a region that spans the column gutter into per-column regions.

    Two tables printed side by side share their rules' y positions, so the rule
    grouping returns one wide region containing both.  Reading it as one grid
    produces a table that exists nowhere on the page.
    """
    if not gutters:
        return [rect]
    x0, y0, x1, y1 = rect
    cuts = [g for g in sorted(gutters) if x0 + 8 < g < x1 - 8]
    if not cuts:
        return [rect]
    edges = [x0] + cuts + [x1]
    return [(edges[i], y0, edges[i + 1], y1) for i in range(len(edges) - 1)]


def _grid_from_found(page, t, rect):
    """Convert a MuPDF table (coordinates relative to the crop) to our model."""
    rows = [list(r.cells) for r in t.rows]
    spans = _span_map(rows)
    cells, grid = [], []
    for r, row in enumerate(rows):
        line = []
        for c, box in enumerate(row):
            if box is None:
                line.append("")
                continue
            rs, cs = spans.get((r, c), (1, 1))
            real = (box[0] + rect.x0, box[1] + rect.y0, box[2] + rect.x0, box[3] + rect.y0)
            txt, _ = cell_text(page, real)
            cells.append({"r": r, "c": c, "row_span": rs, "col_span": cs,
                          "text": txt, "bbox": [round(v, 2) for v in real]})
            line.append(txt)
            if cs > 1:
                line.extend([""] * (cs - 1))
        grid.append(line[: t.col_count])
    filled = sum(1 for row in grid for v in row if v.strip())
    conf = 0.55 + 0.45 * min(1.0, filled / max(1, t.row_count * t.col_count))
    return {
        "page": page.number + 1, "pages": [page.number + 1],
        "bbox": None, "n_rows": t.row_count, "n_cols": t.col_count,
        "cells": cells, "grid": grid, "header": grid[0] if grid else [],
        "caption": None,
        "extracted_by": "vector_rules+char_geometry",
        "confidence": round(conf, 3), "warnings": [],
    }


def extract_table_region(doc, page, region, gutters=()):
    """Best grid for one rule-bounded region (list of table dicts, may be empty)."""
    out = []
    for rect_t in [region["rect"]]:  # regions already respect the gutter
        rect = pymupdf.Rect(rect_t[0] - 1, rect_t[1] - 1, rect_t[2] + 1, rect_t[3] + 1)
        got = []
        if region["n_v_rules"] >= 2:
            try:
                tmp = pymupdf.open()
                crop = tmp.new_page(width=rect.width, height=rect.height)
                crop.show_pdf_page(crop.rect, doc, page.number, clip=rect)
                for t in crop.find_tables(strategy="lines").tables:
                    if t.row_count < 2 or t.col_count < 2:
                        continue
                    g = _grid_from_found(page, t, rect)
                    g["bbox"] = [round(rect.x0 + t.bbox[0], 2), round(rect.y0 + t.bbox[1], 2),
                                 round(rect.x0 + t.bbox[2], 2), round(rect.y0 + t.bbox[3], 2)]
                    got.append(g)
                tmp.close()
            except Exception:
                got = []
        if not got:
            # inset by 1.5pt: the region is bounded by its rules, and text
            # immediately above the top rule has glyph origins on the rule line
            inset = pymupdf.Rect(rect.x0 + 1.5, rect.y0 + 1.5, rect.x1 - 1.5, rect.y1 - 1.5)
            b = extract_borderless(page, inset)
            if b:
                got = [b]
        for g in got:
            g["page"] = page.number + 1
            g["pages"] = [page.number + 1]
            if not g.get("bbox"):
                g["bbox"] = [round(v, 2) for v in rect_t]
            out.append(g)
    return out


def _found_tables_on_crop(doc, page, rect):
    """find_tables on a cropped copy of one region (keeps neighbours out)."""
    out = []
    try:
        tmp = pymupdf.open()
        crop = tmp.new_page(width=rect.width, height=rect.height)
        crop.show_pdf_page(crop.rect, doc, page.number, clip=rect)
        for t in crop.find_tables(strategy="lines").tables:
            if t.row_count < 2 or t.col_count < 2:
                continue
            g = _grid_from_found(page, t, rect)
            g["bbox"] = [round(rect.x0 + t.bbox[0], 2), round(rect.y0 + t.bbox[1], 2),
                         round(rect.x0 + t.bbox[2], 2), round(rect.y0 + t.bbox[3], 2)]
            out.append(g)
        tmp.close()
    except Exception:
        return []
    return out


def _rule_crosses_gutter(page, bbox, gutters, margin=6.0):
    """True when a single continuous rule passes over the gutter inside bbox.

    This is the difference between a wide table (its top rule runs from the left
    margin to the right margin) and two tables printed side by side (their rules
    stop at the gutter, even though a page-level detector chains them together).
    """
    if not gutters:
        return True
    hs, _ = rules_in(page, pymupdf.Rect(-1e4, -1e4, 1e4, 1e4))
    for (y, x0, x1) in _rule_runs(hs):
        if not (bbox[1] - 4 <= y <= bbox[3] + 4):
            continue
        for g in gutters:
            if x0 < g - margin and x1 > g + margin:
                return True
    return False


def _baseline_count(page, bbox):
    """How many text lines physically sit inside a region."""
    chars = _chars_in(page, pymupdf.Rect(*bbox))
    if not chars:
        return 0
    ys = sorted(c[4] for c in chars)
    n, prev = 1, ys[0]
    for y in ys[1:]:
        if y - prev > 2.5:
            n += 1
        prev = y
    return n


def _row_fidelity(page, t):
    """1.0 when the grid has about as many rows as the region has text lines."""
    if not t.get("bbox"):
        return 0.0
    lines = _baseline_count(page, t["bbox"])
    if not lines:
        return 0.0
    ratio = t["n_rows"] / lines
    fill = sum(1 for row in t["grid"] for v in row if v.strip()) / max(1, t["n_rows"] * t["n_cols"])
    return round(max(0.0, 1.0 - abs(ratio - 1.0)) * 0.65 + fill * 0.35, 3)


def _pick_better_grid(page, t):
    """Prefer the token-aligned reading when the rule grid has merged rows.

    Booktabs tables carry only top/mid/bottom rules, so a grid detector sees
    three bands and can collapse six data rows into one cell holding six
    numbers.  Row fidelity catches exactly that case and only that case.
    """
    if t["n_cols"] < 2 or not t.get("bbox"):
        return t
    # Only distrust the grid when its own cells prove rows were merged: a cell
    # holding three or more numbers cannot be one value in one column.
    merged = 0
    for row in t["grid"]:
        empties = sum(1 for v in row if not (v or "").strip())
        for v in row:
            nums = len(re.findall(r"\d+(?:\.\d+)?", v or ""))
            words = len((v or "").split())
            if nums >= 3:
                merged += 1
            elif words >= 4 and empties >= 2:
                merged += 1  # a header row collapsed into its first cell
    if merged < 1:
        return t
    alt = extract_borderless(page, pymupdf.Rect(*t["bbox"]))
    if not alt:
        return t
    a, b = _row_fidelity(page, t), _row_fidelity(page, alt)
    if b > a + 0.15:
        alt["warnings"].append(
            f"the rule grid gave {t['n_rows']} row(s) x {t['n_cols']} col(s) but its cells "
            f"hold merged content; token alignment ({alt['n_rows']}x{alt['n_cols']}) is used "
            "instead - verify against the page image"
        )
        alt["confidence"] = round(min(0.85, alt["confidence"]), 3)
        return alt
    if t["n_cols"] <= 2:
        t["warnings"].append(
            "only two column groups were separated by the rules; a multi-level "
            "header may hide further columns - check the page image"
        )
    return t


def extract_page_tables(doc, page, body_rect, cols=None, gutters=()):
    """All tables on a page.

    The page-level grid detector is excellent for a table that owns the full text
    width, and wrong the moment two tables sit side by side.  So a page-level
    result is kept when no gutter is involved, or when a continuous rule really
    does cross that gutter; otherwise per-column crops supply the tables.
    """
    body_rect = body_rect if isinstance(body_rect, pymupdf.Rect) else pymupdf.Rect(*body_rect)
    out = []
    for t in _found_tables_on_crop(doc, page, body_rect):
        if gutters and any(t["bbox"][0] < g - 6 and t["bbox"][2] > g + 6 for g in gutters):
            if not _rule_crosses_gutter(page, t["bbox"], gutters):
                continue  # phantom merge of two side-by-side tables
        out.append(t)
    for (c0, c1) in cols or []:
        crect = pymupdf.Rect(c0 - 3, body_rect.y0, c1 + 3, body_rect.y1)
        for t in _found_tables_on_crop(doc, page, crect):
            if not any(_overlaps(t["bbox"], u["bbox"], 0.85) for u in out):
                out.append(t)

    # Always add the rule-bounded reading too: the grid engine needs a
    # consistent set of rules, and a table missing one bottom rule is invisible
    # to it while the rule grouping still sees the top and bottom.
    for region in table_regions(page, body_rect):
        for t in extract_table_region(doc, page, region, gutters):
            if not any(_overlaps(t["bbox"], u["bbox"], 0.85) for u in out):
                out.append(t)

    out = [trim_empty_edges(_pick_better_grid(page, t)) for t in out]
    out.sort(key=lambda t: (t["bbox"][1], t["bbox"][0]))
    return out


def looks_like_prose(t, words_per_cell=14, frac=0.45):
    """Reject a "table" whose cells hold sentences: that is a text block.

    Boxed text - a highlighted note, a theorem environment - has the geometry of
    a table and none of the structure; emitting it as a table corrupts both the
    table count and the body text.
    """
    cells = [v.strip() for row in t.get("grid", []) for v in row if v and v.strip()]
    if len(cells) < 4:
        return False
    wordy = sum(1 for c in cells if len(c.split()) > words_per_cell)
    return wordy / len(cells) >= frac
