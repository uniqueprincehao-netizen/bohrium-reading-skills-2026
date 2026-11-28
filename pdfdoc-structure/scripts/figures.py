"""Figure localisation.

A figure in a research PDF is not one object.  It is a raster XObject, or a
graphic made of dozens of paths, or - very often - both, with the caption
sitting outside the artwork.  ``page.get_images()`` therefore over-counts wildly
(BERT's Figure 1 alone arrives as 13 image fragments); this module rebuilds
*figure regions* by union-finding fragments that touch, then filters decoration.

Filtering rules (each one earns its place on a real page):
  * thin rules (h<3pt or w<3pt) are table rules and underlines, not figures;
  * regions smaller than 30x30pt are glyph-level art, footnote markers, bullets;
  * regions whose area is mostly already-covered text are text highlights.
"""

from __future__ import annotations

import statistics


class _UF:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, a):
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def _gap(a, b):
    """Chebyshev gap between two rects (<=0 when they touch/overlap)."""
    dx = max(a[0] - b[2], b[0] - a[2])
    dy = max(a[1] - b[3], b[1] - a[3])
    return max(dx, dy)


def art_rects(page):
    """Candidate artwork rectangles: image XObjects + non-rule vector paths."""
    rects = []
    try:
        for info in page.get_images(full=True):
            for r in page.get_image_rects(info[0]):
                rr = (r.x0, r.y0, r.x1, r.y1)
                if (rr[2] - rr[0]) >= 6 and (rr[3] - rr[1]) >= 6:
                    rects.append(rr)
    except Exception:
        pass
    try:
        for d in page.get_drawings():
            r = d["rect"]
            w, h = r.x1 - r.x0, r.y1 - r.y0
            if h < 3.0 or w < 3.0:
                continue  # rule / underline / cell border
            if w * h < 400:
                continue
            rects.append((r.x0, r.y0, r.x1, r.y1))
    except Exception:
        pass
    return rects


def cluster_art(page, join_gap=9.0, min_w=30.0, min_h=30.0, text_blocks=(), table_rects=()):
    """Figure regions of one page: list of dicts with bbox + fragment count."""
    rects = art_rects(page)
    if not rects:
        return []
    uf = _UF(len(rects))
    for i in range(len(rects)):
        for j in range(i + 1, len(rects)):
            if _gap(rects[i], rects[j]) <= join_gap:
                uf.union(i, j)
    groups: dict[int, list] = {}
    for i, r in enumerate(rects):
        groups.setdefault(uf.find(i), []).append(r)

    out = []
    for members in groups.values():
        x0 = min(m[0] for m in members)
        y0 = min(m[1] for m in members)
        x1 = max(m[2] for m in members)
        y1 = max(m[3] for m in members)
        w, h = x1 - x0, y1 - y0
        if w < min_w or h < min_h:
            continue
        if any(_inside((x0, y0, x1, y1), t, 0.6) for t in table_rects):
            continue
        if _mostly_text((x0, y0, x1, y1), text_blocks):
            continue
        out.append(
            {
                "bbox": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
                "fragments": len(members),
                "area": round(w * h, 1),
            }
        )
    out.sort(key=lambda g: (g["bbox"][1], g["bbox"][0]))
    return out


def _inside(a, b, frac):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    area = (a[2] - a[0]) * (a[3] - a[1])
    return area > 0 and (ix * iy) / area >= frac


def _mostly_text(region, text_blocks, frac=0.75):
    """True when the region is largely covered by body-text blocks."""
    if not text_blocks:
        return False
    area = (region[2] - region[0]) * (region[3] - region[1])
    if area <= 0:
        return True
    cov = 0.0
    for b in text_blocks:
        ix = max(0.0, min(region[2], b[2]) - max(region[0], b[0]))
        iy = max(0.0, min(region[3], b[3]) - max(region[1], b[1]))
        if ix > 0 and iy > 0:
            cov += ix * iy
    return cov / area >= frac
