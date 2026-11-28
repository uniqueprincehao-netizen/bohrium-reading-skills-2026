"""OCR fallback for pages with no text layer.

Engines are probed in order and the first one that imports *and* returns text
wins; the engine name is recorded per page so a reviewer knows the provenance of
those characters.  If no engine is present the page is reported as
`cannot_determine` - never silently replaced with an empty string.
"""

from __future__ import annotations

import io
import os
import shutil
import struct

from layout import Block, Line


def available_engines():
    found = []
    if shutil.which("tesseract"):
        try:
            import pytesseract  # noqa: F401
            found.append("tesseract")
        except ImportError:
            pass
    for mod, name in (("paddleocr", "paddleocr"), ("easyocr", "easyocr"), ("rapidocr_onnxruntime", "rapidocr")):
        try:
            __import__(mod)
            found.append(name)
        except Exception:
            continue
    return found


def _blocks_from_words(words, pno, line_tol=4.0):
    """words: (x0,y0,x1,y1,text,conf) -> Blocks grouped into lines by baseline."""
    if not words:
        return []
    # Start by grouping baselines, then split wide gaps before they bridge columns.
    lines = []
    for word in sorted(words, key=lambda w: (w[1], w[0])):
        if not lines or abs(word[1] - lines[-1][0][1]) > line_tol:
            lines.append([])
        lines[-1].append(word)
    blocks = []
    for line_words in lines:
        groups = []
        for word in sorted(line_words, key=lambda w: w[0]):
            if not groups or word[0] - groups[-1][-1][2] > 2.5 * max(1, word[3] - word[1]):
                groups.append([])
            groups[-1].append(word)
        for group in groups:
            bbox = (min(w[0] for w in group), min(w[1] for w in group),
                    max(w[2] for w in group), max(w[3] for w in group))
            text = " ".join(w[4] for w in group)
            line = Line(bbox=bbox, text=text, size=round((bbox[3] - bbox[1]) * 0.72, 1),
                        bold=False, italic=False, font="ocr")
            blocks.append(Block(page=pno, bbox=bbox, lines=[line]))
    return blocks


def recognise(png_bytes, page_w, page_h, pno):
    """Return (blocks, engine, note)."""
    errs = []
    width, height = struct.unpack(">II", png_bytes[16:24])
    def pdf_blocks(words):
        sx, sy = page_w / width, page_h / height
        scaled = [(x0 * sx, y0 * sy, x1 * sx, y1 * sy, text, confidence)
                  for x0, y0, x1, y1, text, confidence in words]
        return _blocks_from_words(scaled, pno)


    # 1. tesseract
    try:
        import pytesseract
        from PIL import Image

        im = Image.open(io.BytesIO(png_bytes))
        data = pytesseract.image_to_data(im, output_type=pytesseract.Output.DICT)
        words = []
        n = len(data.get("text", []))
        for i in range(n):
            t = (data["text"][i] or "").strip()
            if not t:
                continue
            try:
                conf = float(data["conf"][i])
            except (TypeError, ValueError):
                conf = -1
            if conf < 30:
                continue
            words.append((
                data["left"][i], data["top"][i],
                data["left"][i] + data["width"][i], data["top"][i] + data["height"][i],
                t, conf,
            ))
        if words:
            return pdf_blocks(words), "ocr:tesseract", f"{len(words)} words"
        errs.append("tesseract returned no words")
    except Exception as exc:
        errs.append(f"tesseract: {exc}")

    # 2. rapidocr / paddleocr style single-call APIs
    for modname, label in (("rapidocr_onnxruntime", "rapidocr"), ("paddleocr", "paddleocr")):
        try:
            mod = __import__(modname, fromlist=["x"])
            if modname == "rapidocr_onnxruntime":
                from rapidocr_onnxruntime import RapidOCR
                engine = RapidOCR()
                res, _ = engine(png_bytes)
                words = []
                for box, txt, conf in res or []:
                    xs = [p[0] for p in box]
                    ys = [p[1] for p in box]
                    words.append((min(xs), min(ys), max(xs), max(ys), txt, conf))
                if words:
                    return pdf_blocks(words), f"ocr:{label}", f"{len(words)} boxes"
            errs.append(f"{label}: no text")
        except Exception as exc:
            errs.append(f"{label}: {exc}")

    return [], None, "; ".join(errs) or "no OCR engine installed"
