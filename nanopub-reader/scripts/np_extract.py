"""np_extract: PDF -> doc.json with stable, reversible locators.

Design rule: the locator is *computed here*, never typed by a reader or a model.
Everything downstream slices text by (page, char_start, char_end), so a claim
can always be re-opened at exactly the characters that support it.

Backends, in order: pymupdf -> pdfminer.six -> pdftotext -> pypdf.
If no backend yields text (scanned PDF), we emit text_layer.present=false and
exit code 3, which the caller must surface as `partial`, never as success.
"""

from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import np_common as C

SECTION_KEYS = [
    ("abstract", ["abstract", "summary"]),
    ("introduction", ["introduction", "background"]),
    ("related_work", ["related work", "related works", "previous work",
                      "state of the art", "literature review"]),
    ("methods", ["materials and methods", "methods", "method", "methodology",
                 "experimental setup", "experimental", "data and methods",
                 "data", "dataset", "study design", "approach"]),
    ("results", ["results and discussion", "results", "findings",
                 "experiments", "evaluation", "analysis"]),
    ("discussion", ["discussion"]),
    ("conclusion", ["conclusions", "conclusion", "concluding remarks",
                    "conclusion and outlook", "outlook"]),
    ("references", ["references", "bibliography", "literature cited"]),
    ("acknowledgements", ["acknowledgements", "acknowledgments", "funding",
                          "author contributions"]),
    ("appendix", ["appendix", "appendices", "supplementary material",
                  "supplementary information"]),
]

CAPTION = re.compile(r"^\s*(fig(?:ure)?\.?|tab(?:le)?\.?|scheme|algorithm|box)"
                     r"\s*([0-9]+[A-Za-z]?|[IVXLC]+)\b[.:]?", re.I)
NUM_PREFIX = re.compile(r"^\s*(?:\d+(?:\.\d+)*\.?|[IVXLC]+\.|[A-Z]\.)\s+")
SENT_END_BAD = (",", ";", "and", "of", "the", "in", "for", "with", "to", "a", "an")


def _mupdf():
    """pymupdf ships both names; older images only expose `fitz`."""
    try:
        import pymupdf  # type: ignore
        return pymupdf
    except Exception:  # noqa: BLE001
        import fitz  # type: ignore
        return fitz


def _backend_pymupdf(path):
    pymupdf = _mupdf()
    doc = pymupdf.open(path)
    pages = []
    for pno, page in enumerate(doc, start=1):
        d = page.get_text("dict")
        blocks = []
        for b in d.get("blocks", []):
            if b.get("type") != 0:
                continue
            lines = []
            for ln in b.get("lines", []):
                txt = "".join(sp.get("text", "") for sp in ln.get("spans", []))
                if not txt.strip():
                    continue
                spans = ln.get("spans", [])
                size = max((sp.get("size", 0) for sp in spans), default=0)
                bold = any("bold" in (sp.get("font", "") or "").lower() for sp in spans)
                lines.append({"text": txt, "bbox": list(ln.get("bbox", [])),
                              "size": round(float(size), 2), "bold": bold})
            if lines:
                blocks.append({"bbox": list(b.get("bbox", [])), "lines": lines})
        pages.append({"page": pno, "width": page.rect.width,
                      "height": page.rect.height,
                      "rotation": page.rotation, "blocks": blocks})
    doc.close()
    return pages, {"backend": "pymupdf", "has_bbox": True}


def _backend_textonly(path, backend):
    if backend == "pdfminer":
        from pdfminer.high_level import extract_text  # type: ignore
        n = _page_count(path)
        chunks = [extract_text(path, page_numbers=[i]) or "" for i in range(n)]
    elif backend == "pdftotext":
        import subprocess
        import tempfile
        tmp = tempfile.mkdtemp()
        out = os.path.join(tmp, "p.txt")
        subprocess.run(["pdftotext", "-layout", path, out], check=True,
                       capture_output=True)
        chunks = open(out, "r", encoding="utf-8", errors="replace").read().split("\f")
    else:
        from pypdf import PdfReader  # type: ignore
        chunks = [(pg.extract_text() or "") for pg in PdfReader(path).pages]
    pages = []
    for i, txt in enumerate(chunks, start=1):
        pages.append({"page": i, "width": 0, "height": 0, "rotation": 0,
                      "blocks": [{"bbox": [], "lines": [
                          {"text": ln, "bbox": [], "size": 0, "bold": False}
                          for ln in (txt or "").splitlines() if ln.strip()]}]})
    return pages, {"backend": backend, "has_bbox": False}


def _page_count(path):
    try:
        pymupdf = _mupdf()
        d = pymupdf.open(path)
        n = d.page_count
        d.close()
        return n
    except Exception:
        return 0


def load_pdf(path):
    errors = []
    best = ([], {"backend": None, "has_bbox": False}, 0)
    for name, fn in (("pymupdf", _backend_pymupdf),
                     ("pdfminer", lambda p: _backend_textonly(p, "pdfminer")),
                     ("pdftotext", lambda p: _backend_textonly(p, "pdftotext")),
                     ("pypdf", lambda p: _backend_textonly(p, "pypdf"))):
        try:
            pages, meta = fn(path)
            chars = sum(len(ln["text"]) for pg in pages
                        for b in pg["blocks"] for ln in b["lines"])
            if chars > 200:
                return pages, meta, errors
            if chars > best[2]:
                best = (pages, meta, chars)
            errors.append(f"{name}: only {chars} chars")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{name}: {type(exc).__name__}: {exc}")
    return best[0], best[1], errors


def build_page(pg):
    """Join block lines into a canonical page text, recording char offsets so
    every block/line maps back to [char_start, char_end)."""
    parts, blocks = [], []
    cursor = 0
    for bi, b in enumerate(pg["blocks"]):
        lines = []
        bstart = cursor
        for ln in b["lines"]:
            t = C.normalize_text(ln["text"]).strip()
            if not t:
                continue
            if not lines:
                sep = ""
            elif lines[-1]["text"].rstrip().endswith("-"):
                sep = ""  # hyphenated word split across lines
            else:
                sep = " "
            if sep:
                parts.append(sep)
                cursor += len(sep)
            lstart = cursor
            parts.append(t)
            cursor += len(t)
            lines.append({"text": t, "char_start": lstart, "char_end": cursor,
                          "bbox": ln.get("bbox", []), "size": ln.get("size", 0),
                          "bold": bool(ln.get("bold"))})
        if not lines:
            continue
        blocks.append({"block_id": f"p{pg['page']}b{bi}",
                       "bbox": b.get("bbox", []),
                       "char_start": lines[0]["char_start"],
                       "char_end": lines[-1]["char_end"],
                       "lines": lines,
                       "text": " ".join(l["text"] for l in lines)})
        if bi + 1 < len(pg["blocks"]):
            # keep hyphenated words across a block boundary joined
            if not lines[-1]["text"].rstrip().endswith("-"):
                parts.append("\n")
                cursor += 1
    return "".join(parts), blocks


def _map_section(core: str):
    """Single-word keys must match the whole heading (so a body line starting
    with 'method ...' is not a heading); multi-word keys may be a prefix."""
    w = core.lower().strip(" .:;")
    for name, keys in SECTION_KEYS:
        for k in keys:
            if w == k or w == k + "s":
                return name
            if " " in k and (w == k or w.startswith(k + " ")):
                return name
    return None


MULTI_NUM = re.compile(r"^\s*\d+(?:\.\d+){1,3}\.?\s+")
_FLAT_KEYS = {k for _, keys in SECTION_KEYS for k in keys} | {
    k + "s" for _, keys in SECTION_KEYS for k in keys}
# single common nouns that also open ordinary body sentences
WEAK_WORDS = {"data", "dataset", "datasets", "analysis", "results", "method",
              "methods", "approach", "evaluation", "experiments", "summary"}


def heading_name(text, size, body_size, role, bold=False):
    """Line-level heading detection. Handles 'I. INTRODUCTION', '3.2 Results',
    'Abstract—...', and unnumbered small-caps headings.

    Guard rail: a heading must be short, must not end like a sentence fragment,
    and must carry at least one independent heading signal (caps / numbering /
    font size / weight). Body lines that merely start with the word 'data' or
    'analysis' are therefore not promoted to sections.
    """
    t = (text or "").strip()
    if not t or role in {"title", "caption", "header_footer"}:
        return None
    # heading glued to its first sentence: 'Abstract—Nanopublications are a ...'
    if re.match(r"(?i)^(abstract|summary)\s*[—:.\-–]\s*\S", t):
        return "abstract"
    if len(t) > 90:
        return None
    core = NUM_PREFIX.sub("", t).strip(" .:")
    if not core or core.endswith((",", ";", ":")):
        return None
    words = core.split()
    if len(words) > 8:
        return None
    if core.split()[-1].lower() in SENT_END_BAD:
        return None
    if "(" in core and ")" not in core:
        return None
    hit = _map_section(core)
    if not hit:
        return None
    if core.lower() in WEAK_WORDS and not (core.isupper()
                                           or NUM_PREFIX.match(t)
                                           or size >= body_size * 1.08):
        return None
    caps = core.isupper()
    numbered = bool(NUM_PREFIX.match(t))
    multilevel = bool(MULTI_NUM.match(t))
    bigger = body_size > 0 and size >= body_size * 1.08
    exact = core.lower() in _FLAT_KEYS
    no_typo = body_size <= 0  # plain-text input carries no font signal
    strong = (
        (caps and len(words) <= 8)
        or (numbered and (bigger or caps or no_typo))
        or multilevel
        or (bigger and len(words) <= 6)
    )
    return hit if (strong or (exact and len(words) <= 3
                              and (caps or bigger or no_typo))) else None


def _body_size(pages):
    """Modal font size, not a percentile: footnotes and code listings pull a
    percentile down and every 10pt body line then looks like a heading."""
    from collections import Counter
    weight = Counter()
    for pg in pages:
        for b in pg["blocks"]:
            for ln in b["lines"]:
                if ln["size"] > 0:
                    weight[round(ln["size"], 1)] += len(ln["text"])
    return weight.most_common(1)[0][0] if weight else 0.0


def annotate(pages):
    body_size = _body_size(pages)
    out_pages, sections, sentences = [], [], []
    current = "front"
    for pg in pages:
        text, blocks = build_page(pg)
        h = pg.get("height") or 0
        w = pg.get("width") or 0
        for b in blocks:
            first = b["lines"][0]["text"].strip()
            b["role"] = "body"
            b["object_id"] = None
            if (pg["page"] == 1 and body_size > 0
                    and b["lines"][0]["size"] >= body_size * 1.45 and len(first) > 10):
                b["role"] = "title"
            m = CAPTION.match(first)
            if m:
                label = (m.group(1) or "").lower()
                kind = "figure" if label.startswith("fig") else (
                    "table" if label.startswith("tab") else "other")
                b["role"] = "caption"
                b["object_id"] = f"{kind} {m.group(2)}"
            if h and b["role"] == "body":
                bb = b.get("bbox") or [0, 0, 0, 0]
                if bb[3] < h * 0.05 or bb[1] > h * 0.96:
                    if len(first) < 80 and not re.search(r"[.!?]$", first):
                        b["role"] = "header_footer"
        for b in blocks:
            for ln in b["lines"]:
                name = heading_name(ln["text"], ln["size"], body_size,
                                    b["role"], ln.get("bold", False))
                if name:
                    current = name
                    sections.append({"name": name, "page": pg["page"],
                                     "char_start": ln["char_start"],
                                     "heading": ln["text"][:120]})
                    # a heading glued to its first sentence stays body text
                    if len(ln["text"]) <= 90:
                        ln["role"] = "heading"
                ln["section"] = current
            if b["role"] == "caption" and b.get("object_id"):
                kind = b["object_id"].split()[0]
                for ln in b["lines"]:
                    ln["section"] = kind
            b["section"] = b["lines"][0]["section"]
            if b["role"] == "body" and current == "references":
                b["role"] = "reference_item"
        # two-column detection (helps downstream ordering diagnostics only)
        xs = [b["bbox"][0] for b in blocks if b.get("bbox")]
        columns = 2 if (w and xs and min(xs) < w * 0.25 and max(xs) > w * 0.55
                        and len(xs) > 6) else 1
        line_rows = [ln for b in blocks for ln in b["lines"]]
        for b in blocks:
            if b["lines"] and all(ln.get("role") == "heading" for ln in b["lines"]):
                continue  # a heading is a label, not a claim-bearing sentence
            seg = text[b["char_start"]:b["char_end"]]
            for s in C.split_sentences(seg, base=b["char_start"]):
                sentences.append({"sid": "",
                                  "page": pg["page"],
                                  "section": _section_at(line_rows, s["char_start"]),
                                  "block_id": b["block_id"],
                                  "char_start": s["char_start"],
                                  "char_end": s["char_end"], "text": s["text"]})
        out_pages.append({"page": pg["page"], "width": w, "height": h,
                          "columns": columns, "text": text,
                          "sha256": C.sha256_text(text), "blocks": blocks})
    # page-1 author/affiliation blocks are not evidence: mark them
    for pg in out_pages:
        if pg["page"] != 1:
            continue
        if any(b["section"] != "front" for b in pg["blocks"]):
            for b in pg["blocks"]:
                if b["section"] == "front" and b["role"] == "body":
                    b["role"] = "front_matter"
        else:
            for sent in sentences:
                if sent["page"] == pg["page"] and sent["section"] == "front":
                    sent["section"] = "body"
    sentences = [s for s in sentences if not _suppressed(s, out_pages)]
    for i, s in enumerate(sentences, start=1):
        s["sid"] = f"s{i:04d}"
    return out_pages, sections, sentences


def _section_at(lines, pos):
    best = None
    for ln in lines:
        if ln["char_start"] <= pos < ln["char_end"]:
            return ln.get("section", "front")
        if ln["char_start"] <= pos:
            best = ln
    return best.get("section", "front") if best else "front"


def _block_at(blocks, pos):
    for b in blocks:
        if b["char_start"] <= pos < b["char_end"]:
            return b["block_id"]
    return None


def _suppressed(sent, pages):
    for pg in pages:
        if pg["page"] != sent["page"]:
            continue
        for b in pg["blocks"]:
            if b["block_id"] == sent["block_id"]:
                return b["role"] in {"header_footer", "reference_item",
                                     "front_matter", "title"}
    return False


def guess_metadata(pages, text):
    title = ""
    for b in pages[0]["blocks"][:8]:
        if b["role"] == "title":
            title = b["text"].strip()
            break
    if not title:
        for b in pages[0]["blocks"][:4]:
            if len(b["text"]) > 15 and not b["text"].lower().startswith("arxiv"):
                title = b["text"].strip()
                break
    # A DOI or year in the references belongs to the cited source.
    front = "\n".join(b["text"] for b in pages[0]["blocks"]
                      if b.get("role") in {"title", "front_matter", "header_footer"})
    doi = re.search(r"\b(?:doi\s*:\s*|https?://doi\.org/)(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)", front, re.I)
    arx = re.search(r"arXiv:\s*(\d{4}\.\d{4,5})(v\d+)?", front, re.I)
    year = re.search(r"\b(19|20)\d{2}\b", front)
    return {"title": title[:300],
            "doi": doi.group(1).rstrip(".,;") if doi else None,
            "arxiv_id": (arx.group(1) + (arx.group(2) or "")) if arx else None,
            "year": int(year.group(0)) if year else None}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Extract a PDF into doc.json")
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    src = args.pdf
    ext = os.path.splitext(src)[1].lower()
    if ext in {".txt", ".md"}:
        raw = open(src, "r", encoding="utf-8", errors="replace").read()
        # one block per line: roles and headings are decided per block upstream
        blocks = [{"bbox": [], "lines": [{"text": ln, "bbox": [], "size": 0,
                                          "bold": False}]}
                  for ln in raw.splitlines() if ln.strip()]
        pages = [{"page": 1, "width": 0, "height": 0, "blocks": blocks}]
        meta, errors = {"backend": "plaintext", "has_bbox": False}, []
    else:
        pages, meta, errors = load_pdf(src)

    total = sum(len(ln["text"]) for pg in pages for b in pg["blocks"] for ln in b["lines"])
    if not pages or total == 0:
        C.save_json(args.out, {
            "doc_id": None,
            "source": {"path": os.path.abspath(src), "filename": os.path.basename(src),
                       "sha256": C.sha256_file(src) if os.path.exists(src) else None,
                       "pages": len(pages)},
            "text_layer": {"present": False, "chars": total, "quality": "none",
                           "errors": errors,
                           "action": "No extractable text layer. Run the platform OCR / "
                                     "pdf-text tool, save the result as .txt, re-run "
                                     "np_extract on that file, and report the run as partial."},
            "pages": [], "sections": [], "sentences": []})
        print(f"[np_extract] NO_TEXT_LAYER chars={total} tried={errors}", file=sys.stderr)
        return 3

    pages_out, sections, sentences = annotate(pages)
    full = "\n".join(p["text"] for p in pages_out)
    cpp = total / max(1, len(pages_out))
    quality = ("good" if ext in {".txt", ".md"} or cpp > 900
               else "sparse" if cpp > 350 else "poor")
    doc = {
        "doc_id": "sha256:" + C.sha256_text(full)[:16],
        "source": {"path": os.path.abspath(src), "filename": os.path.basename(src),
                   "sha256": C.sha256_file(src) if os.path.exists(src) else None,
                   "pages": len(pages_out), **guess_metadata(pages_out, full)},
        "extraction": {**meta, "tool": C.TOOL_NAME, "version": C.TOOL_VERSION,
                       "normalization": "NFKC + ligature/quote/dash folding",
                       "locator_scheme": "page + canonical char offsets",
                       "body_font_size": round(body_size_of(pages_out), 2),
                       "warnings": []},
        "text_layer": {"present": True, "chars": total,
                       "chars_per_page": round(cpp, 1), "quality": quality,
                       "errors": errors},
        "stats": {"blocks": sum(len(p["blocks"]) for p in pages_out),
                  "sentences": len(sentences),
                  "captions": sum(1 for p in pages_out for b in p["blocks"]
                                  if b["role"] == "caption"),
                  "headings": len(sections)},
        "sections": sections, "pages": pages_out, "sentences": sentences,
    }
    if meta.get("backend") != "pymupdf":
        doc["extraction"]["warnings"].append(
            "no bbox available: evidence crops disabled, text locators still valid")
    if quality == "poor":
        doc["extraction"]["warnings"].append(
            "sparse text layer: verify quotes carefully, OCR may be required")
    C.save_json(args.out, doc)
    print(f"[np_extract] ok backend={meta.get('backend')} pages={len(pages_out)} "
          f"chars={total} quality={quality} sentences={len(sentences)} "
          f"sections={len(sections)}")
    return 0


def body_size_of(pages):
    return _body_size(pages)


if __name__ == "__main__":
    raise SystemExit(main())
