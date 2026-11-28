"""Formula and special-character fidelity.

What is preserved and what is *not* claimed:

* Scripts are recovered geometrically - a glyph whose baseline sits above the
  line baseline and whose size is < 0.85em becomes ``^``; below becomes ``_``.
  Consecutive glyphs of the same class form one run, so ``x_{ij}^{2}`` keeps
  its nesting instead of collapsing to ``xij2``.
* Greek letters and maths operators are kept as their Unicode code points and
  reported with the font they came from, so a reviewer can tell a real ``α``
  (U+03B1, CMMI10) from a private-use glyph that merely renders as alpha.
* The ``latex_like`` string is a *lossless-ish normalisation* for reuse and
  search, not a validated LaTeX translation: it is flagged
  ``latex_validated: false`` and must not be typeset as-is.
"""

from __future__ import annotations

import re
import statistics
import unicodedata

GREEK = range(0x0370, 0x0400)
MATH_OPS = set("=+−-×÷±∓≤≥≈≠<>∞∑∏∫∂√∈∉⊂⊃∪∩→←↔⇒⇔∀∃∇·⋅∘⊗⊕∝≡∼")
SUBSET_FONTS = ("cmmi", "cmsy", "cmex", "symbol", "mtmi", "mtsy", "stix", "math")
REPLACEMENT = {"\ufffd", "\u25a1", "\u25af"}


def _is_greek(ch: str) -> bool:
    return len(ch) == 1 and ord(ch) in GREEK


def _is_mathsym(ch: str) -> bool:
    if ch in MATH_OPS:
        return True
    return unicodedata.category(ch) == "Sm"


def reconstruct_line(chars, tol_ratio=1.5):
    """Build (latex_like, runs, meta) for one line of glyphs.

    chars: iterable of dicts with keys c, origin(x,y), size, font, bbox.
    """
    chars = [c for c in chars if c.get("c")]
    if not chars:
        return "", [], {"greek": [], "symbols": [], "lossy": False}

    chars.sort(key=lambda c: c["origin"][0])
    sizes = [c["size"] for c in chars if c["c"].strip()]
    main = statistics.median(sizes) if sizes else max(c["size"] for c in chars)
    base_candidates = [c["origin"][1] for c in chars if c["size"] >= main * 0.92]
    base = statistics.median(base_candidates) if base_candidates else chars[0]["origin"][1]

    runs = []
    greek, symbols, lossy = [], [], False
    for c in chars:
        ch = c["c"]
        small = c["size"] < main * 0.86
        dy = c["origin"][1] - base
        script = 0
        if small and dy < -max(0.8, main * 0.12):
            script = 1  # superscript
        elif small and dy > max(0.8, main * 0.12):
            script = -1  # subscript
        if _is_greek(ch):
            greek.append({"char": ch, "font": c["font"], "codepoint": f"U+{ord(ch):04X}"})
        elif _is_mathsym(ch):
            symbols.append({"char": ch, "font": c["font"], "codepoint": f"U+{ord(ch):04X}"})
        if ch in REPLACEMENT or "(cid:" in c["font"].lower():
            lossy = True
        prev = runs[-1]["script"] if runs else 0
        if not runs or script != prev:
            runs.append({"script": script, "text": ch})
        else:
            runs[-1]["text"] += ch

    out = []
    for r in runs:
        t = r["text"]
        if r["script"] == 1:
            out.append("^{" + t + "}")
        elif r["script"] == -1:
            out.append("_{" + t + "}")
        else:
            out.append(t)
    latex_like = "".join(out)
    meta = {
        "greek": greek,
        "symbols": symbols,
        "lossy": lossy,
        "base_size": round(main, 2),
    }
    return latex_like, runs, meta


EQ_NO_RE = re.compile(r"\((\d{1,3}|[A-Z]\.?\d{1,2})\)\s*$")


def detect_display_equation(block, page_width, text=None):
    """A centred, single-line block with maths density and/or an (n) tag.

    `text` may be supplied as the character-reconstructed form: block.text
    concatenates fragments in line order, which puts a superscript *before* the
    line it belongs to, while the reconstructed string follows the glyphs left
    to right.
    """
    # count visual rows, not fragments: one equation can arrive as five text
    # objects (base, superscript, subscript, number, ...) on a single baseline
    rows = {round(l.y0 / 4) for l in block.lines}
    if len(rows) > 2:
        return None
    txt = (text if text is not None else block.text).strip()
    if len(txt) < 3 or len(txt) > 300:
        return None
    if not re.search(r"[=<>≈≤≥]", txt):
        return None
    sym = sum(1 for ch in txt if ch in MATH_OPS or _is_greek(ch) or ch in "∂∇Σ∫")
    density = sym / max(1, len(txt))
    centred = abs((block.x0 + block.x1) / 2 - page_width / 2) < page_width * 0.12
    has_no = bool(EQ_NO_RE.search(txt))
    if not has_no and not (centred and density >= 0.04):
        return None
    m = EQ_NO_RE.search(txt)
    return {
        "equation_number": m.group(1) if m else None,
        "centred": centred,
        "math_symbol_density": round(density, 3),
    }


def summarise_specials(text):
    """Count the characters whose loss would silently corrupt a method section."""
    g = [ch for ch in text if _is_greek(ch)]
    s = [ch for ch in text if ch in MATH_OPS]
    subs = re.findall(r"[\u00b9\u00b2\u00b3\u2070-\u209c]", text)
    return {
        "greek_chars": len(g),
        "math_operators": len(s),
        "unicode_scripts": len(subs),
        "distinct_greek": "".join(sorted(set(g))),
    }
