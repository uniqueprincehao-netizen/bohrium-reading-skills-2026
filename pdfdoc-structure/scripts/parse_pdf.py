#!/usr/bin/env python3
"""pdfdoc - structure-preserving PDF text extraction for research papers.

    python3 scripts/parse_pdf.py INPUT.pdf --out OUTDIR [--case case.json]

Writes OUTDIR/result.json (the contract), document.md (reading-order text with
section anchors), blocks.jsonl, tables/ and pages/ (audit renders).

Every emitted item carries page (1-based) + bbox (PDF points, origin top-left),
which is what makes a claim checkable against the page image.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    import pymupdf  # PyMuPDF >= 1.24
except ImportError:  # pragma: no cover
    try:
        import fitz as pymupdf  # legacy name
    except ImportError:
        sys.stderr.write(
            "FATAL: PyMuPDF is required (pip install pymupdf). "
            "No fallback extractor is bundled.\n"
        )
        raise SystemExit(3)

try:  # keep MuPDF's own diagnostics out of the run log
    pymupdf.TOOLS.mupdf_display_errors(False)
except Exception:
    pass

import layout
import structure
import figures
import tables as tblmod
import mathfid as mathmod
import emit

SCHEMA = "pdfdoc-structure/1.0"
MIN_TEXT_CHARS = 25  # below this a page is treated as having no text layer


# --------------------------------------------------------------------- pages


def _block_chars(doc, b):
    """Character records of one block, read straight from the page."""
    out = []
    try:
        raw = doc[b.page - 1].get_text("rawdict", clip=pymupdf.Rect(b.bbox))
    except Exception:
        return out
    for blk in raw.get("blocks", []):
        for l in blk.get("lines", []):
            for s in l.get("spans", []):
                for c in s.get("chars", []):
                    ox, oy = c["origin"]
                    if not (b.x0 - 1 <= ox <= b.x1 + 1 and b.y0 - 3 <= oy <= b.y1 + 3):
                        continue
                    out.append({"c": c["c"], "origin": c["origin"], "size": s["size"],
                                "font": s["font"], "bbox": c["bbox"]})
    return out


def _ns(s):
    """Non-whitespace character count; the unit used for coverage accounting."""
    return len(re.sub(r"\s+", "", s))


def _pct(vals, q):
    if not vals:
        return 0.0
    s = sorted(vals)
    i = min(len(s) - 1, max(0, int(round((q / 100) * (len(s) - 1)))))
    return s[i]


def _join_spans(spans):
    """Concatenate a line's spans, restoring the spaces that live in the gaps.

    Typesetting engines position each run explicitly and often emit no space
    glyph between them ("Jacob Devlin" + "Ming-Wei Chang" are two runs).  A gap
    wider than ~0.22em is a word space; anything smaller is kerning.
    """
    out = ""
    prev = None
    for s in spans:
        t = s.get("text", "")
        if not t:
            continue
        if prev is not None and out and not out.endswith(" ") and not t.startswith(" "):
            gap = s["bbox"][0] - prev["bbox"][2]
            if gap > 0.22 * max(1.0, s.get("size", 10)):
                out += " "
        out += t
        prev = s
    return out


def page_blocks(page, pno):
    """Text blocks of one page as layout.Block objects."""
    blocks = []
    try:
        d = page.get_text("dict")
    except Exception as exc:  # malformed content stream
        emit.soft_warn(f"page {pno}: get_text failed ({exc})")
        return blocks, 0

    for bi, b in enumerate(d.get("blocks", [])):
        if b.get("type") != 0:
            continue
        lines = []
        for l in b.get("lines", []):
            spans = l.get("spans", [])
            text = _join_spans(spans)
            if not text.strip():
                continue
            size = max((s.get("size", 0) for s in spans), default=0)
            flags = spans[0].get("flags", 0) if spans else 0
            font = spans[0].get("font", "") if spans else ""
            lines.append(
                layout.Line(
                    bbox=tuple(l["bbox"]),
                    text=text,
                    size=round(size, 1),
                    bold=bool(flags & 16) or "bold" in font.lower() or "black" in font.lower(),
                    italic=bool(flags & 2) or "italic" in font.lower() or "oblique" in font.lower(),
                    font=font,
                )
            )
        if not lines:
            continue
        blk = layout.Block(page=pno, bbox=tuple(b["bbox"]), lines=lines)
        blk.block_index_on_page = bi
        blocks.append(blk)
    return blocks, len("".join(l.text for b in blocks for l in b.lines))


def page_text_chars(page):
    try:
        return len(page.get_text("text").strip())
    except Exception:
        return 0


def ocr_page(page, pno, dpi=300):
    """Render + OCR.  Returns (blocks, engine, note)."""
    import ocr

    pix = page.get_pixmap(dpi=dpi)
    img_bytes = pix.tobytes("png")
    blocks, engine, note = ocr.recognise(img_bytes, page.rect.width, page.rect.height, pno)
    for b in blocks:
        b.extracted_by = engine
    return blocks, engine, note


# --------------------------------------------------------------- main parse


def parse(path, outdir, case=None, want_pages=False, page_limit=None):
    t_start = time.time()
    doc = pymupdf.open(path)
    sha = hashlib.sha256(open(path, "rb").read()).hexdigest()
    n_pages = doc.page_count if page_limit is None else min(page_limit, doc.page_count)

    warnings, cannot = [], []

    if doc.is_encrypted and not doc.authenticate(""):
        return _refuse(
            outdir, path, sha, case,
            "PDF is encrypted and no empty-password access is available; "
            "text extraction cannot be performed without a password.",
        )

    # ---- pass 1: raw blocks per page
    pages_raw, page_sizes, text_chars, ocr_used = [], [], [], []
    for i in range(n_pages):
        page = doc[i]
        page_sizes.append(page.rect.height)
        chars = page_text_chars(page)
        text_chars.append(chars)
        if not chars or (chars < MIN_TEXT_CHARS and page.get_images()):
            original_blocks, _ = page_blocks(page, i + 1)
            try:
                blocks, engine, note = ocr_page(page, i + 1)
                ocr_used.append({"page": i + 1, "engine": engine, "note": note})
                if not blocks:
                    cannot.append(
                        {
                            "item": f"page {i+1} text",
                            "reason": "no text layer and no OCR engine available",
                            "page": i + 1,
                        }
                    )
            except Exception as exc:
                blocks = []
                ocr_used.append({"page": i + 1, "engine": None, "note": str(exc)})
                cannot.append(
                    {
                        "item": f"page {i+1} text",
                        "reason": f"no text layer; OCR unavailable ({exc})",
                        "page": i + 1,
                    }
                )
            if not blocks and original_blocks:
                blocks = original_blocks
                if cannot and cannot[-1].get("page") == i + 1:
                    cannot[-1]["reason"] = "sparse text layer retained; image content needs review"
        else:
            blocks, _ = page_blocks(page, i + 1)
        pages_raw.append(layout.merge_adjacent_fragments(blocks))

    # ---- pass 2: running heads need every page
    heads, feet = layout.detect_running_heads(pages_raw, page_sizes)
    for blocks in pages_raw:
        for b in blocks:
            if b.kind in ("header", "footer"):
                continue

    # ---- body box per document (from non-marginal blocks)
    body_blocks_all = [
        b for blocks in pages_raw for b in blocks if b.kind not in ("header", "footer") and b.lines
    ]
    if not body_blocks_all:
        return _refuse(
            outdir, path, sha, case,
            "no text layer on any page and no OCR engine produced text; "
            "the pages are images - run with an OCR backend installed, or read "
            "the rendered page images under pages/",
            status="cannot_determine", doc=doc, n_pages=n_pages,
        )
    # Percentiles, not medians: in a two-column page half the blocks end at the
    # gutter, so a median x1 would put the right column outside the text area
    # and the gutter would never be looked for.
    body_left = _pct([b.x0 for b in body_blocks_all], 5)
    body_right = _pct([b.x1 for b in body_blocks_all], 95)
    body_size = statistics.median([l.size for b in body_blocks_all for l in b.lines if l.text.strip()])

    # ---- pass 3: per page columns, tables, formulas, ordering
    all_blocks, all_tables, all_figures, all_equations = [], [], [], []
    col_reports = []
    art_label_chars = 0
    table_absorbed_chars = 0
    order = 0
    for i in range(n_pages):
        page = doc[i]
        blocks = [b for b in pages_raw[i] if b.lines or b.kind == "figure"]
        page_h = page.rect.height

        try:
            chars = [
                (c["bbox"][0], c["bbox"][1], c["bbox"][2], c["bbox"][3])
                for b in page.get_text("rawdict").get("blocks", [])
                for l in b.get("lines", [])
                for s in l.get("spans", [])
                for c in s.get("chars", [])
            ]
        except Exception:
            chars = []

        body_top = min((b.y0 for b in blocks if b.kind not in ("header", "footer")), default=0)
        body_bot = max((b.y1 for b in blocks if b.kind not in ("header", "footer")), default=page_h)
        body_box = (min(body_left, body_right) - 2, body_top, max(body_left, body_right) + 2, body_bot)

        # Columns come from paragraph left edges (stable); ink projection is only
        # used as a second opinion when no paragraph evidence exists.
        cols = layout.columns_from_blocks(
            [b for b in blocks if b.kind not in ("header", "footer")], body_box
        )
        if len(cols) == 1 and chars:
            cand = layout.find_gutters_banded(chars, body_box)
            if len(cand) == 1 and layout._straddle_ratio(chars, cand[0], body_top, body_bot) >= 0.75:
                cols = layout.column_bounds(cand, body_box)
        cols = layout.validate_columns(chars, cols) if chars else cols
        gutters = [cols[i][1] for i in range(len(cols) - 1)]
        col_reports.append({"page": i + 1, "n_columns": len(cols), "gutters": [round(g, 1) for g in gutters]})

        # Figures first: a diagram made of boxes looks exactly like a ruled table
        # to a grid detector, so the art regions are established before tables and
        # anything inside one is never reported as a table.
        text_rects = [b.bbox for b in blocks if b.lines and b.kind not in ("header", "footer")]
        rule_rects = [r["rect"] for r in tblmod.table_regions(page, page.rect)]
        fig_regions = figures.cluster_art(
            page,
            join_gap=9.0,
            text_blocks=text_rects,
            table_rects=rule_rects,
        )

        vtabs = tblmod.extract_page_tables(
            doc, page, page.rect, cols=cols, gutters=gutters,
        )
        vtabs = [
            t for t in vtabs
            if not any(tblmod._overlaps(t["bbox"], fr["bbox"], 0.45) for fr in fig_regions)
        ]
        vtabs = [t for t in vtabs if not tblmod.looks_like_prose(t)]
        for t in vtabs:
            tb = layout.Block(page=i + 1, bbox=tuple(t["bbox"]), lines=[])
            tb.kind = "table"
            tb.extracted_by = t["extracted_by"]
            tb._table = t
            blocks.append(tb)

        for fr in fig_regions:
            fb = layout.Block(page=i + 1, bbox=tuple(fr["bbox"]), lines=[])
            fb.kind = "figure"
            fb.extracted_by = f"art_cluster({fr['fragments']} fragments)"
            fb.column = layout.assign_column(fb, cols, body_box)
            blocks.append(fb)

        for b in blocks:
            b.column = layout.assign_column(b, cols, body_box)

        ordered = layout.order_page(blocks, cols, body_box)

        # Drop text blocks that a table grid or a figure region already covers,
        # and remember *which* one covered them: table cell text is re-emitted
        # from the grid, art labels are not re-emitted at all, and only the
        # second kind counts as "text surrendered to artwork".
        keep = []
        for b in ordered:
            if b.kind in ("table", "figure"):
                keep.append(b)
                continue
            eaten_by = None
            for t in vtabs:
                if tblmod._overlaps(b.bbox, t["bbox"], 0.75):
                    eaten_by = "table"
                    break
            if eaten_by is None:
                for fr in fig_regions:
                    ix = max(0.0, min(b.x1, fr["bbox"][2]) - max(b.x0, fr["bbox"][0]))
                    iy = max(0.0, min(b.y1, fr["bbox"][3]) - max(b.y0, fr["bbox"][1]))
                    if b.width * b.height > 0 and (ix * iy) / (b.width * b.height) > 0.8:
                        eaten_by = "figure"
                        break
            if eaten_by == "table":
                table_absorbed_chars += _ns(b.text)
            elif eaten_by == "figure":
                art_label_chars += _ns(b.text)
            else:
                keep.append(b)
        ordered = keep

        all_blocks.extend(ordered)

    # ---- pass 4: document-level structure
    for i, b in enumerate(all_blocks):
        b.order = i

    for b in all_blocks:
        if b.kind == "figure":
            all_figures.append(
                {
                    "page": b.page,
                    "bbox": [round(v, 2) for v in b.bbox],
                    "order": b.order,
                    "kind": "art_region",
                    "extracted_by": b.extracted_by,
                    "caption": None,
                    "caption_page": None,
                }
            )

    p1 = [b for b in all_blocks if b.page == 1]
    title, title_blocks = structure.detect_title_block(all_blocks, p1, body_size)
    authors, affiliation, author_blocks = structure.detect_authors(p1, title_blocks)

    for b in all_blocks:
        if b.kind in ("header", "footer", "title", "author", "affiliation"):
            continue
        if not b.lines or len(b.text) > 320:
            continue
        chars = _block_chars(doc, b)
        ll, runs, meta = mathmod.reconstruct_line(chars) if chars else ("", [], {})
        d = mathmod.detect_display_equation(b, doc[0].rect.width, text=ll or b.text)
        if d:
            b.kind = "formula"
            b._eq = d
            b._latex_like = ll
            b._runs = runs
            b._meta = meta

    structure.attach_captions(all_blocks, lambda p: doc[p - 1].rect.height)
    structure.classify_headings(all_blocks, body_size, body_left)
    structure.mark_references(all_blocks)
    layout.detect_footnotes(
        all_blocks, body_size, page_sizes,
        fig_boxes=[(f["page"], f["bbox"][1], f["bbox"][3]) for f in all_figures],
    )
    layout.link_page_continuations([b for b in all_blocks if b.kind not in ("header", "footer")])

    # captions bind to the table/figure block they describe
    table_blocks = [b for b in all_blocks if b.kind == "table"]
    for b in all_blocks:
        if b.kind == "caption" and getattr(b, "_cap_kind", "") == "table":
            target = _nearest(table_blocks, b)
            if target is not None:
                target._table["caption"] = {
                    "text": b.text.strip(),
                    "page": b.page,
                    "bbox": [round(v, 2) for v in b.bbox],
                    "number": getattr(b, "_cap_num", None),
                }

    for b in all_blocks:
        if b.kind == "table":
            all_tables.append(b._table)
    all_tables = tblmod.merge_continued_tables(all_tables)

    # figure captions
    for b in all_blocks:
        if b.kind == "caption" and getattr(b, "_cap_kind", "") == "figure":
            tgt = getattr(b, "_cap_target", None)
            for f in all_figures:
                if f["page"] == b.page and tgt is not None:
                    fb = next((x for x in all_blocks if x.order == tgt), None)
                    if fb is not None and fb.kind == "figure":
                        f["caption"] = b.text.strip()
                        f["caption_page"] = b.page

    # equations
    for b in all_blocks:
        if b.kind == "formula":
            chars = []
            try:
                page = doc[b.page - 1]
                raw = page.get_text("rawdict", clip=pymupdf.Rect(b.bbox))
                for blk in raw.get("blocks", []):
                    for l in blk.get("lines", []):
                        for s in l["spans"]:
                            for c in s["chars"]:
                                chars.append(
                                    {
                                        "c": c["c"],
                                        "origin": c["origin"],
                                        "size": s["size"],
                                        "font": s["font"],
                                        "bbox": c["bbox"],
                                    }
                                )
            except Exception:
                pass
            ll, runs, meta = mathmod.reconstruct_line(chars)
            num = b._eq.get("equation_number")
            if num and ll.rstrip().endswith(f"({num})"):
                # the tag is a label, not part of the expression
                ll = ll.rstrip()[: -len(f"({num})")].rstrip()
            all_equations.append(
                {
                    "page": b.page,
                    "bbox": [round(v, 2) for v in b.bbox],
                    "order": b.order,
                    "raw_text": b.text.strip(),
                    "latex_like": ll,
                    "latex_validated": False,
                    "equation_number": num,
                    "scripts": [r for r in runs if r["script"] != 0],
                    "greek": meta["greek"],
                    "symbols": meta["symbols"],
                    "extracted_by": "text_layer+baseline_scripts",
                    "confidence": 0.4 if meta["lossy"] else 0.85,
                }
            )
            b._latex_like = ll

    # ---- coverage / self-check
    # Every character of the text layer is accounted for in one of four buckets,
    # so "提得全" is a number the reader can audit rather than a claim.
    # Count non-whitespace characters only: joining blocks and cells inevitably
    # changes spaces, and a whitespace difference is not lost content.  What this
    # ratio must catch is a *glyph* that never made it into any block.
    raw_total = sum(_ns(doc[i].get_text("text")) if text_chars[i] else 0 for i in range(n_pages))
    hf_chars = sum(_ns(b.text) for b in all_blocks if b.kind in ("header", "footer"))
    kept = sum(_ns(b.text) for b in all_blocks if b.kind not in ("header", "footer"))
    table_chars = sum(_ns("".join("".join(r) for r in t["grid"])) for t in all_tables)
    kept += table_chars
    art_ns = art_label_chars
    denom = max(1, raw_total - hf_chars - art_ns)
    ratio = min(1.0, kept / denom) if raw_total else 1.0
    unaccounted = max(0, raw_total - hf_chars - art_ns - kept)

    order_violations = _order_sanity(all_blocks)

    # ---- warnings that matter for trust
    if ratio < 0.97:
        warnings.append(
            {
                "code": "coverage_below_threshold",
                "message": f"kept {kept} of {denom} body characters ({ratio:.3f}); "
                f"{unaccounted} characters are in no emitted block - inspect them "
                f"before trusting a quote from this document",
                "severity": "medium",
                "pages": [],
            }
        )
    if any(v > 1 for v in [r["n_columns"] for r in col_reports]):
        pass
    if any(r["page"] in [u["page"] for u in ocr_used] for r in col_reports):
        warnings.append(
            {
                "code": "ocr_pages",
                "message": "some pages had no text layer and were OCR'd; their "
                "character accuracy is bounded by the OCR engine and is not "
                "identical to the original glyphs",
                "severity": "high",
                "pages": [u["page"] for u in ocr_used],
            }
        )

    # ---- assemble result
    outline = structure.build_outline(all_blocks)
    refs = structure.split_reference_entries(all_blocks)

    blocks_out = []
    for b in all_blocks:
        if b.kind == "figure" and not b.lines:
            continue
        item = {
            "id": f"p{b.page}-b{b.block_index_on_page}",
            "order": b.order,
            "page": b.page,
            "bbox": [round(v, 2) for v in b.bbox],
            "kind": b.kind,
            "column": b.column,
            "text": b.text,
            "raw_lines": b.raw_text.split("\n"),
            "extracted_by": b.extracted_by,
        }
        if b.continued_from is not None:
            item["continued_from"] = b.continued_from
        if b.kind == "paragraph" or b.kind == "heading" or b.kind == "reference":
            spec = mathmod.summarise_specials(b.text)
            if spec["greek_chars"] or spec["math_operators"]:
                item["specials"] = spec
        if hasattr(b, "_latex_like"):
            item["latex_like"] = b._latex_like
        blocks_out.append(item)

    status, reasons = _status(warnings, cannot, ratio, n_pages)

    result = {
        "schema": SCHEMA,
        "case_id": (case or {}).get("case_id") or os.path.splitext(os.path.basename(path))[0],
        "input": {
            "path": os.path.basename(path),
            "sha256": sha,
            "bytes": os.path.getsize(path),
            "pages": doc.page_count,
            "pages_parsed": n_pages,
            "pdf_producer": (doc.metadata or {}).get("producer"),
            "encrypted": bool(doc.is_encrypted),
        },
        "status": status,
        "status_reasons": reasons,
        "document": {
            "title": title,
            "authors": authors,
            "affiliation": affiliation,
            "body_font_size": round(body_size, 1),
            "typical_columns": statistics.mode([r["n_columns"] for r in col_reports]),
            "page_columns": col_reports,
            "language_guess": _lang_guess(" ".join(b.text for b in all_blocks[:40])),
        },
        "outline": outline,
        "blocks": blocks_out,
        "tables": all_tables,
        "figures": all_figures,
        "equations": all_equations,
        "references": refs,
        "running_heads": {
            "headers": sorted(heads)[:40],
            "footers": sorted(feet)[:40],
            "removed_blocks": sum(1 for b in all_blocks if b.kind in ("header", "footer")),
        },
        "coverage": {
            "raw_text_chars": raw_total,
            "running_head_chars": hf_chars,
            "art_label_chars": art_label_chars,
            "table_absorbed_chars": table_absorbed_chars,
            "table_chars": table_chars,
            "emitted_chars": kept,
            "unaccounted_chars": unaccounted,
            "ratio": round(ratio, 4) if raw_total else None,
            "order_violations": order_violations[:20],
        },
        "warnings": warnings,
        "cannot_determine": cannot,
        "provenance": {
            "engine": f"PyMuPDF {pymupdf.__doc__.split(':')[0].strip() if pymupdf.__doc__ else '?'}",
            "method": "text layer -> block model -> gutter/band reading order -> "
                      "char-geometry table cells -> baseline script recovery",
            "anchor": "page (1-based), bbox in PDF points with origin at top-left",
            "ocr_pages": ocr_used,
        },
        "runtime": {"seconds": round(time.time() - t_start, 2), "argv": sys.argv[1:]},
    }

    os.makedirs(outdir, exist_ok=True)
    emit.write_all(outdir, result, doc, want_pages=want_pages or bool(cannot) or bool(ocr_used))
    return result


def _nearest(cands, blk):
    best, bd = None, 1e9
    for c in cands:
        if c.page != blk.page:
            continue
        d = abs(c.y0 - blk.y1) if c.y1 <= blk.y0 else abs(blk.y0 - c.y1)
        if d < bd:
            best, bd = c, d
    return best


def _order_sanity(blocks):
    """Reading order must move down the page within one column."""
    bad = []
    prev = {}
    for b in blocks:
        if b.kind in ("header", "footer"):
            continue
        key = (b.page, b.column)
        if key in prev and b.y0 < prev[key].y0 - 2:
            bad.append(
                {
                    "page": b.page,
                    "column": b.column,
                    "prev_order": prev[key].order,
                    "order": b.order,
                    "y_prev": round(prev[key].y0, 1),
                    "y_now": round(b.y0, 1),
                }
            )
        prev[key] = b
    return bad


def _lang_guess(sample):
    cjk = len(re.findall(r"[\u4e00-\u9fff]", sample))
    if cjk > len(sample) * 0.1:
        return "zh"
    return "en"


def _status(warnings, cannot, ratio, n_pages):
    reasons = []
    if cannot:
        reasons.append(f"{len(cannot)} page(s) had no recoverable text")
    if ratio < 0.9:
        reasons.append(f"text coverage {ratio:.2f} below 0.90")
    if any(w["severity"] == "high" for w in warnings):
        reasons.append("high-severity warning present (see warnings)")
    if not reasons:
        if any(w.get("code") in {"coverage_below_threshold", "ocr_pages"} for w in warnings):
            return "partial", ["review low coverage or OCR accuracy at the indicated locations"]
        return "success", ["text layer parsed; every block carries page+bbox"]
    if ratio < 0.5 and cannot:
        return "cannot_determine", reasons
    return "partial", reasons


def _refuse(outdir, path, sha, case, reason, status="refused", doc=None, n_pages=0):
    os.makedirs(outdir, exist_ok=True)
    res = {
        "schema": SCHEMA,
        "case_id": (case or {}).get("case_id") or os.path.splitext(os.path.basename(path))[0],
        "input": {
            "path": os.path.basename(path), "sha256": sha,
            "bytes": os.path.getsize(path),
            "pages": n_pages or (doc.page_count if doc else 0),
            "pages_parsed": 0,
            "pdf_producer": ((doc.metadata or {}).get("producer") if doc else None),
        },
        "status": status,
        "status_reasons": [reason],
        "document": {}, "outline": [], "blocks": [], "tables": [], "figures": [],
        "equations": [], "references": [],
        "running_heads": {"headers": [], "footers": [], "removed_blocks": 0},
        "coverage": {},
        "warnings": [],
        "cannot_determine": [{"item": "document", "reason": reason}],
        "provenance": {"engine": "PyMuPDF", "anchor": "n/a"},
    }
    with open(os.path.join(outdir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    if doc is not None:
        # a page image is the only thing that can rescue a human review here
        pdir = os.path.join(outdir, "pages")
        os.makedirs(pdir, exist_ok=True)
        for i in range(doc.page_count):
            try:
                doc[i].get_pixmap(dpi=110).save(os.path.join(pdir, f"page_{i+1:03d}.png"))
            except Exception:
                break
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pdf")
    ap.add_argument("--out", default="out")
    ap.add_argument("--case", default=None, help="case.json with case_id / question")
    ap.add_argument("--pages", action="store_true", help="render page PNGs for audit")
    ap.add_argument("--limit-pages", type=int, default=None)
    args = ap.parse_args(argv)

    case = None
    if args.case and os.path.exists(args.case):
        with open(args.case, encoding="utf-8") as f:
            case = json.load(f)

    emit.reset_log()
    res = parse(args.pdf, args.out, case=case, want_pages=args.pages, page_limit=args.limit_pages)
    print(f"[pdfdoc] status={res['status']} blocks={len(res['blocks'])} "
          f"tables={len(res['tables'])} figures={len(res['figures'])} "
          f"equations={len(res['equations'])} coverage={res['coverage'].get('ratio')}")
    for r in res["status_reasons"]:
        print(f"[pdfdoc] reason: {r}")
    return 0 if res["status"] in ("success", "partial") else 1


if __name__ == "__main__":
    raise SystemExit(main())
