"""extract.py -- 文献抽取、清洗与分段（litpipe 的底层实现，仅依赖标准库）。

设计目标
1. 尽量把 PDF/DOCX/TXT/MD/HTML 变成"块-行"结构，保留页码与阅读顺序；
2. 对多栏、跨页、页眉页脚、连字符断词做确定性处理；
3. 每个块给出可复核的类型（heading/body/caption/formula/table/reference），
   为后续段落级对齐与编号核验提供锚点；
4. 任何第三方库缺失时逐级降级，并在 meta 中如实记录 backend 与风险。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
LATIN_RE = re.compile(r"[A-Za-z]")
DIGIT_RE = re.compile(r"\d")

LIGATURES = {
    "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi",
    "\ufb04": "ffl", "\ufb05": "st", "\ufb06": "st",
    "\u00ad": "", "\u00a0": " ", "\u200b": "", "\u200e": "", "\u200f": "",
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2212": "-",
}

SECTION_WORDS = re.compile(
    r"^(?:(?:supplementary|appendix)\s+)?"
    r"(?:abstract|summary|introduction|background|related\s+work|literature\s+review|"
    r"methods?|materials?\s+and\s+methods?|experimental(?:\s+(?:section|setup|procedures?))?|"
    r"theory|model|model\s+description|data(?:\s+and\s+methods?)?|"
    r"results?(?:\s+and\s+(?:discussion|analysis))?|discussion|"
    r"conclusions?|concluding\s+remarks|outlook|limitations?|"
    r"references|bibliography|acknowledg(?:e)?ments?|"
    r"supplementary(?:\s+(?:information|material|data))?|appendix(?:\s+[A-Z])?|"
    r"author\s+contributions?|funding|conflicts?\s+of\s+interest|"
    r"摘要|引言|前言|背景|相关工作|方法|材料与方法|实验|结果|讨论|结论|"
    r"参考文献|致谢|附录|补充材料)$",
    re.I,
)

CAPTION_RE = re.compile(
    r"^(?:(?:Supplementary|Extended\s+Data)\s+)?"
    r"(?:Fig(?:ure)?s?|Tab(?:le)?s?|Scheme|Chart|Algorithm|Eq(?:uation)?s?)\s*\.?\s*"
    r"(?:S?\d+[A-Za-z]?(?:\.\d+)*)"
    r"|[图表]\s*\d+"
)

REF_ITEM_RE = re.compile(r"^(?:\[\d{1,3}\]|\d{1,3}[.)]\s+[A-Z\u4e00-\u9fff])")

MATH_CHARS = set("=+-−×÷∑∫∏≤≥≈∝∂√∞±·<>≠≡∼~^_/")
TERMINAL = ".!?;:。！？；："


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #
def sha256_file(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def sha256_text(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def read_text_file(path):
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "big5", "latin-1"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace"), "utf-8-replace"


def clean_inline(text):
    for k, v in LIGATURES.items():
        text = text.replace(k, v)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def norm_key(text):
    """用于页眉页脚比对：数字归一、压缩空白。"""
    t = re.sub(r"\d+", "#", text.lower())
    t = re.sub(r"\s+", " ", t).strip()
    return t


def lang_of(text):
    cjk = len(CJK_RE.findall(text))
    latin = len(LATIN_RE.findall(text))
    if cjk == 0 and latin == 0:
        return "none"
    if cjk >= 0.35 * (cjk + latin) and cjk >= 4:
        return "zh"
    if latin >= 0.6 * (cjk + latin):
        return "en"
    return "mixed"


def word_count(text):
    return len(re.findall(r"[A-Za-z][A-Za-z'\-]*", text))


def split_sentences(text):
    """按句末标点切句，保护常见缩写中的句点。"""
    protect = re.compile(
        r"\b(?:e\.g|i\.e|et\s+al|Fig|Figs|Tab|Eq|Eqs|Ref|Refs|vs|approx|ca|cf|"
        r"No|Dr|Prof|St|Mt|Inc|Ltd|Co|Univ|Dept|vol|pp|resp|Sec|Suppl)\.",
        re.I,
    )
    t = protect.sub(lambda m: m.group(0).replace(".", "\x00"), text)
    parts = re.split(r"(?<=[.!?。！？])\s+", t)
    return [p.replace("\x00", ".").strip() for p in parts if p.strip()]


# --------------------------------------------------------------------------- #
# PDF
# --------------------------------------------------------------------------- #
def _bbox_ok(b):
    return b is not None and len(b) == 4


def detect_two_col(blocks, width):
    """只看核心块（排除通栏块）的 x0 聚类，判断本页是否双栏。"""
    texts = [b for b in blocks if not b.get("image")]
    if len(texts) < 4 or width <= 0:
        return None
    mid = width / 2.0
    core = [b for b in texts
            if not (b["bbox"][0] < mid - 40 and b["bbox"][2] > mid + 40)]
    left = [b for b in core if (b["bbox"][0] + b["bbox"][2]) / 2 < mid]
    right = [b for b in core if (b["bbox"][0] + b["bbox"][2]) / 2 >= mid]
    if len(left) < 2 or len(right) < 1:
        return None
    xs = [b["bbox"][0] for b in right]
    if min(xs) > 0.33 * width and max(xs) - min(xs) < 0.12 * width:
        # 右栏对齐成立；只有 1 块时证据不足，交给整篇文档的栏式投票
        return True if len(right) >= 2 else None
    return False


def _reading_order(blocks, width, doc_two_col=None):
    """按 y 排序 + 双栏分带；跨栏块（标题/摘要/通栏图注）作为分带边界。

    单页块数太少无法判定时，沿用整篇文档的栏式判断（跨页一致性）。
    """
    texts = [b for b in blocks if not b.get("image")]
    if len(texts) < 2 or width <= 0:
        return sorted(blocks, key=lambda b: (round(b["bbox"][1], 1), b["bbox"][0]))

    mid = width / 2.0
    spanning = [b for b in texts if b["bbox"][0] < mid - 40 and b["bbox"][2] > mid + 40]
    core = [b for b in texts if b not in spanning]
    left = [b for b in core if (b["bbox"][0] + b["bbox"][2]) / 2 < mid]
    right = [b for b in core if (b["bbox"][0] + b["bbox"][2]) / 2 >= mid]

    local = detect_two_col(blocks, width)
    two_col = local if local is not None else bool(doc_two_col)
    if not two_col:
        return sorted(blocks, key=lambda b: (round(b["bbox"][1], 1), b["bbox"][0]))

    ordered, left_q, right_q = [], [], []

    def flush():
        ordered.extend(sorted(left_q, key=lambda b: (round(b["bbox"][1], 1), b["bbox"][0])))
        ordered.extend(sorted(right_q, key=lambda b: (round(b["bbox"][1], 1), b["bbox"][0])))
        left_q.clear()
        right_q.clear()

    for b in sorted(blocks, key=lambda b: (round(b["bbox"][1], 1), b["bbox"][0])):
        x0, _, x1, _ = b["bbox"]
        if x0 < mid - 40 and x1 > mid + 40:
            flush()
            ordered.append(b)
            continue
        (left_q if (x0 + x1) / 2 < mid else right_q).append(b)
    flush()
    return ordered


def _pdf_pymupdf(path):
    try:
        import pymupdf as fitz  # >=1.24
    except ImportError:
        import fitz  # pragma: no cover

    doc = fitz.open(path)
    raw_pages = []
    for i, page in enumerate(doc, start=1):
        width, height = float(page.rect.width), float(page.rect.height)
        data = page.get_text("dict")
        blocks = []
        for b in data.get("blocks", []):
            bbox = [float(v) for v in b.get("bbox", (0, 0, 0, 0))]
            if b.get("type") == 1:
                blocks.append({"lines": [], "bbox": bbox, "image": True})
                continue
            lines = []
            for ln in b.get("lines", []):
                s = "".join(sp.get("text", "") for sp in ln.get("spans", []))
                if s.strip():
                    lines.append(s)
            if lines:
                blocks.append({"lines": lines, "bbox": bbox, "image": False})
            elif _bbox_ok(bbox):
                blocks.append({"lines": [], "bbox": bbox, "image": True})
        raw_pages.append({"page": i, "width": width, "height": height, "blocks": blocks})

    votes = [detect_two_col(pg["blocks"], pg["width"]) for pg in raw_pages]
    votes = [v for v in votes if v is not None]
    doc_two_col = (sum(1 for v in votes if v) > len(votes) / 2) if votes else False
    pages = []
    for pg in raw_pages:
        pg["blocks"] = _reading_order(pg["blocks"], pg["width"], doc_two_col)
        pages.append(pg)
    meta = {"title": (doc.metadata or {}).get("title", "") or "",
            "page_count": len(pages)}
    doc.close()
    return {"pages": pages, "backend": "pymupdf", "meta": meta, "layout": "blocks"}


def _pdf_pdftotext(path):
    out = subprocess.run(["pdftotext", "-layout", str(path), "-"],
                         capture_output=True, text=True, errors="replace")
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip() or "pdftotext failed")
    pages = []
    for i, raw in enumerate(out.stdout.split("\f"), start=1):
        if i > 1 and not raw.strip():
            continue
        pages.append({"page": i, "width": 0, "height": 0,
                      "blocks": _text_to_blocks(raw)})
    return {"pages": pages, "backend": "pdftotext", "meta": {"page_count": len(pages)},
            "layout": "flat"}


def _pdf_mutool(path):
    out = subprocess.run(["mutool", "draw", "-F", "txt", "-o", "-", str(path)],
                         capture_output=True, text=True, errors="replace")
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip() or "mutool failed")
    pages = []
    for i, raw in enumerate(out.stdout.split("\f"), start=1):
        pages.append({"page": i, "width": 0, "height": 0, "blocks": _text_to_blocks(raw)})
    return {"pages": pages, "backend": "mutool", "meta": {"page_count": len(pages)},
            "layout": "flat"}


def _pdf_pypdf(path):
    import pypdf

    reader = pypdf.PdfReader(str(path))
    pages = []
    for i, page in enumerate(reader.pages, start=1):
        pages.append({"page": i, "width": 0, "height": 0,
                      "blocks": _text_to_blocks(page.extract_text() or "")})
    return {"pages": pages, "backend": "pypdf", "meta": {"page_count": len(pages)},
            "layout": "flat"}


def _text_to_blocks(raw):
    blocks, buf = [], []
    for line in raw.split("\n"):
        if not line.strip():
            if buf:
                blocks.append({"lines": buf, "bbox": [0, 0, 0, 0], "image": False})
                buf = []
            continue
        buf.append(line)
    if buf:
        blocks.append({"lines": buf, "bbox": [0, 0, 0, 0], "image": False})
    return blocks


def extract_pdf(path):
    errors = []
    for backend in (_pdf_pymupdf, _pdf_pypdf, _pdf_pdftotext, _pdf_mutool):
        try:
            doc = backend(path)
            if doc["pages"]:
                return doc
            errors.append(f"{backend.__name__}: empty")
        except Exception as exc:  # noqa: BLE001 - 逐级降级
            errors.append(f"{backend.__name__}: {exc}")
    raise RuntimeError("PDF 抽取失败：" + " | ".join(errors))


# --------------------------------------------------------------------------- #
# DOCX / HTML / 纯文本
# --------------------------------------------------------------------------- #
W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _docx_text_of_p(p_el):
    parts = []
    for node in p_el.iter():
        tag = node.tag
        if tag == W_NS + "t" and node.text:
            parts.append(node.text)
        elif tag == W_NS + "tab":
            parts.append("\t")
        elif tag in (W_NS + "br", W_NS + "cr"):
            parts.append("\n")
    return "".join(parts)


def _docx_has_image(p_el):
    for node in p_el.iter():
        if node.tag in (W_NS + "drawing", W_NS + "pict"):
            return True
    return False


def _docx_table_rows(tbl_el):
    rows = []
    for tr in tbl_el.findall(W_NS + "tr"):
        cells = []
        for tc in tr.findall(W_NS + "tc"):
            txt = " ".join(_docx_text_of_p(p).strip() for p in tc.findall(W_NS + "p"))
            cells.append(re.sub(r"\s+", " ", txt).strip())
        if any(c for c in cells):
            rows.append(cells)
    return rows


def extract_docx(path):
    """优先 python-docx；缺失时用 zip+xml 兜底（保证容器内可用）。"""
    blocks = []
    try:
        from docx import Document
        from docx.table import Table

        doc = Document(str(path))
        body = doc.element.body
        for child in body.iterchildren():
            if child.tag == W_NS + "p":
                lines = [_docx_text_of_p(child)]
                if any(l.strip() for l in lines):
                    blocks.append({"lines": lines, "bbox": [0, 0, 0, 0], "image": False})
                elif _docx_has_image(child):
                    blocks.append({"lines": [], "bbox": [0, 0, 0, 0], "image": True})
            elif child.tag == W_NS + "tbl":
                rows = _docx_table_rows(child)
                if rows:
                    blocks.append({"lines": [" | ".join(r) for r in rows],
                                   "bbox": [0, 0, 0, 0], "image": False,
                                   "table_rows": rows})
        meta = {"title": (doc.core_properties.title or "")}
        return {"pages": [{"page": 1, "width": 0, "height": 0, "blocks": blocks}],
                "backend": "python-docx", "meta": meta, "layout": "flow"}
    except Exception:
        pass

    import zipfile
    import xml.etree.ElementTree as ET

    with zipfile.ZipFile(path) as zf:
        xml = zf.read("word/document.xml")
    root = ET.fromstring(xml)
    body = root.find(W_NS + "body")
    for child in list(body) if body is not None else []:
        if child.tag == W_NS + "p":
            txt = _docx_text_of_p(child)
            if txt.strip():
                blocks.append({"lines": [txt], "bbox": [0, 0, 0, 0], "image": False})
            elif _docx_has_image(child):
                blocks.append({"lines": [], "bbox": [0, 0, 0, 0], "image": True})
        elif child.tag == W_NS + "tbl":
            rows = _docx_table_rows(child)
            if rows:
                blocks.append({"lines": [" | ".join(r) for r in rows],
                               "bbox": [0, 0, 0, 0], "image": False, "table_rows": rows})
    return {"pages": [{"page": 1, "width": 0, "height": 0, "blocks": blocks}],
            "backend": "docx-xml", "meta": {}, "layout": "flow"}


def extract_html(path):
    from html.parser import HTMLParser

    class P(HTMLParser):
        def __init__(self):
            super().__init__()
            self.lines, self.skip = [], 0

        def handle_starttag(self, tag, attrs):
            if tag in ("script", "style"):
                self.skip += 1
            if tag in ("p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "table"):
                self.lines.append("")

        def handle_endtag(self, tag):
            if tag in ("script", "style") and self.skip:
                self.skip -= 1

        def handle_data(self, data):
            if not self.skip and data.strip():
                self.lines.append(data)

    parser = P()
    parser.feed(read_text_file(path)[0])
    raw = "\n".join(parser.lines)
    return {"pages": [{"page": 1, "width": 0, "height": 0, "blocks": _text_to_blocks(raw)}],
            "backend": "html.parser", "meta": {}, "layout": "flow"}


def extract_txt(path, page_markers=True):
    text, enc = read_text_file(path)
    pages, current = [], []
    marker = re.compile(r"^(?:<!--\s*page\s*(\d+)\s*-->|\[\[page\s*(\d+)\]\]|_{3,}\s*page\s*(\d+)\s*_{3,})\s*$", re.I)
    idx = 1
    for line in text.replace("\r\n", "\n").split("\n"):
        m = marker.match(line.strip()) if page_markers else None
        if m:
            if current:
                pages.append({"page": idx, "width": 0, "height": 0,
                              "blocks": _text_to_blocks("\n".join(current))})
                current = []
            idx = int(next(g for g in m.groups() if g))
            continue
        if page_markers and line.strip() == "\f":
            continue
        current.append(line)
    if current:
        pages.append({"page": idx, "width": 0, "height": 0,
                      "blocks": _text_to_blocks("\n".join(current))})
    return {"pages": pages, "backend": "text", "meta": {"encoding": enc},
            "layout": "flow"}


def extract_document(path):
    path = Path(path)
    suffix = path.suffix.lower()
    doc = None
    if suffix == ".pdf":
        doc = extract_pdf(path)
    elif suffix in (".docx", ".docm"):
        doc = extract_docx(path)
    elif suffix in (".html", ".htm"):
        doc = extract_html(path)
    elif suffix in (".txt", ".md", ".text", ".csv", ".tsv"):
        doc = extract_txt(path)
    elif suffix in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"):
        doc = {"pages": [{"page": 1, "width": 0, "height": 0,
                          "blocks": [{"lines": [], "bbox": [0, 0, 0, 0], "image": True}]}],
               "backend": "image", "meta": {}, "layout": "none"}
    elif suffix in (".doc", ".ppt", ".xlsx", ".xls"):
        raise RuntimeError(f"暂不支持直接解析 {suffix}，请先用 office 渲染/转换工具转成 PDF 或 DOCX")
    else:
        doc = extract_txt(path, page_markers=False)

    doc["path"] = str(path)
    doc["kind"] = suffix.lstrip(".")
    doc["sha256"] = sha256_file(path)
    doc["bytes"] = path.stat().st_size
    total = sum(len(l) for pg in doc["pages"] for b in pg["blocks"] for l in b["lines"])
    n = max(1, len(doc["pages"]))
    if doc["backend"] == "image":
        doc["text_layer"] = "missing"
    elif suffix in (".txt", ".md", ".text", ".csv", ".tsv", ".htm", ".html"):
        doc["text_layer"] = "ok" if total else "missing"
    elif total < 80 * n:
        doc["text_layer"] = "missing"
    elif total < 300 * n:
        doc["text_layer"] = "partial"
    else:
        doc["text_layer"] = "ok"
    doc["chars"] = total
    return doc


# --------------------------------------------------------------------------- #
# 清洗：页眉页脚、页码、断词、连字
# --------------------------------------------------------------------------- #
def _iter_lines(block):
    return block.get("lines") or []


def clean_pages(doc):
    pages = doc["pages"]
    n_pages = max(1, len(pages))
    counter = Counter()
    for pg in pages:
        blocks = [b for b in pg["blocks"] if not b.get("image")]
        if not blocks:
            continue
        page_keys = set()
        for blk in (blocks[0], blocks[-1]):
            lines = [l for l in _iter_lines(blk) if l.strip()]
            if not lines:
                continue
            picked = lines[:2] if blk is blocks[0] else lines[-2:]
            for line in picked:
                key = norm_key(line)
                if 3 < len(key) <= 90 and re.search(r"[A-Za-z\u4e00-\u9fff]", key):
                    page_keys.add(key)
        counter.update(page_keys)

    repeated = {k for k, v in counter.items() if v >= max(2, int(0.5 * n_pages))}
    page_no = re.compile(r"^\s*(?:\d{1,4}|[ivxlcdm]{1,8}|第\s*\d+\s*页(?:\s*/\s*共\s*\d+\s*页)?)\s*$", re.I)

    dropped = 0
    for pg in pages:
        for blk in pg["blocks"]:
            if blk.get("image"):
                continue
            kept = []
            for line in _iter_lines(blk):
                key = norm_key(line)
                if page_no.match(line):
                    dropped += 1
                    continue
                if key in repeated:
                    dropped += 1
                    continue
                kept.append(line)
            blk["lines"] = kept
        pg["blocks"] = [b for b in pg["blocks"] if b.get("image") or b.get("lines")]
    doc["clean"] = {"dropped_lines": dropped, "repeated_keys": len(repeated)}
    return doc


def join_lines(lines):
    out = ""
    for raw in lines:
        line = clean_inline(raw)
        if not line:
            continue
        if not out:
            out = line
            continue
        if out.endswith("-") and not out.endswith("--"):
            out = out[:-1] + line.lstrip()
        elif CJK_RE.match(out[-1]) and CJK_RE.match(line[0]):
            out += line
        elif out[-1] in "([{/（【《":
            out += line
        elif line[0] in ")]},.;:!?，。；：！？、）】》":
            out += line
        else:
            out += " " + line
    return re.sub(r"\s+", " ", out).strip()


# --------------------------------------------------------------------------- #
# 块类型判定
# --------------------------------------------------------------------------- #
def is_caption(text):
    return bool(CAPTION_RE.match(text.strip()))


def is_formula(text):
    s = text.strip()
    if not (3 <= len(s) <= 300) or "=" not in s:
        return False
    if re.search(r"[a-z]{4,}\s+[a-z]{4,}", s):
        return False
    tokens = s.split()
    if not tokens or len(tokens) > 42:
        return False
    mathy = 0
    for tok in tokens:
        if any(c in MATH_CHARS for c in tok):
            mathy += 1
        elif re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,3}", tok):
            mathy += 0.6
    return mathy / len(tokens) >= 0.45


def is_heading(text):
    s = text.strip()
    if not (2 <= len(s) <= 140):
        return False
    core = s.rstrip(" .")
    if core[-1:] in ".!?;:。！？；：，,、":
        return False
    if SECTION_WORDS.match(core):
        return True
    m = re.match(r"^(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+(.+)$", core)
    if m:
        rest = m.group(2)
        if re.match(r"[A-Za-z\u4e00-\u9fff]", rest) and len(rest.split()) <= 14:
            if not re.search(r"\d+\.\d+\s*%", rest):
                return True
    if core.isupper() and 1 <= len(core.split()) <= 10 and re.search(r"[A-Z]{3}", core):
        return True
    if re.match(r"^(Supplementary|Extended Data)\s+(Fig(?:ure)?|Table|Note|Section)\b", core, re.I):
        return True
    return False


def is_ref_item(text):
    return bool(REF_ITEM_RE.match(text.strip()))


# --------------------------------------------------------------------------- #
# 组装 unit
# --------------------------------------------------------------------------- #
def build_units(doc, doc_id, max_chars=1200):
    """返回 (units, stats)。unit 是"段落级"最小对齐单元。"""
    units = []
    section = ""
    para_in_page = Counter()
    stats = Counter()

    for pg in doc["pages"]:
        page_no = pg["page"]
        for blk in pg["blocks"]:
            if blk.get("image") and not blk.get("lines"):
                # 图片不产生翻译单元，但要在页码层面留痕（公式/表格为图片时供人工接管）
                stats["image_blocks"] += 1
                pg.setdefault("image_count", 0)
                pg["image_count"] = pg.get("image_count", 0) + 1
                continue

            if blk.get("table_rows"):
                text = "\n".join(" | ".join(c for c in row if c is not None)
                                 for row in blk["table_rows"])
            else:
                text = join_lines(blk["lines"])
            if not text:
                continue
            md = re.match(r"^(#{1,6})\s+(.+)$", text)
            if md:
                text = md.group(2).strip()
            kind = "body"
            if md:
                kind = "heading"
            elif (page_no == 1 and not units and 3 <= len(text.split()) <= 25
                  and len(text) <= 170 and text[-1] not in TERMINAL
                  and not re.search(r"\d{4}", text)):
                kind = "heading"   # 首页首个短块通常为论文标题
            elif blk.get("table_rows"):
                kind = "table"
            elif is_caption(text):
                kind = "caption"
            elif is_heading(text):
                kind = "heading"
            elif is_formula(text):
                kind = "formula"
            elif re.fullmatch(r"(?:\d+(?:\.\d+)*\.?\s+)?(?:references|bibliography)",
                              section.strip(), re.I) and is_ref_item(text):
                kind = "reference"
            elif (text.count(" | ") >= 2
                  and sum(1 for t in re.findall(r"\S+", text) if re.fullmatch(r"[\d.,%+\-]+", t)) >= 2):
                kind = "table_like"

            if kind == "heading":
                section = text.strip()
                units.append({
                    "unit_id": None, "doc_id": doc_id, "kind": "heading",
                    "section": section, "page_start": page_no, "page_end": page_no,
                    "source": text, "order": len(units) + 1,
                })
                continue

            records = []
            if len(text) > max_chars and kind in ("body", "table_like"):
                sents = split_sentences(text)
                buf = ""
                for s in sents:
                    if buf and len(buf) + len(s) + 1 > max_chars:
                        records.append(buf)
                        buf = s
                    else:
                        buf = (buf + " " + s).strip() if buf else s
                if buf:
                    records.append(buf)
                if len(records) > 1:
                    stats["split_units"] += 1
            else:
                records = [text]

            for i, rec in enumerate(records, start=1):
                if kind != "heading":
                    para_in_page[page_no] += 1
                part = f" ({i}/{len(records)})" if len(records) > 1 else ""
                units.append({
                    "unit_id": None, "doc_id": doc_id, "kind": kind,
                    "section": section or "(front matter)",
                    "page_start": page_no, "page_end": page_no,
                    "para_index": para_in_page[page_no],
                    "source": rec, "part": part.strip(" ()") or None,
                    "table_rows": blk.get("table_rows") if kind == "table" else None,
                    "order": len(units) + 1,
                })
                stats["blocks"] += 1

    # 跨页/跨块断段拼接
    merged = []
    for u in units:
        prev = merged[-1] if merged else None
        if (prev and u["kind"] == "table_like" and prev["kind"] == "table_like"
                and u["page_start"] == prev["page_end"]):
            prev["source"] = prev["source"].rstrip() + "\n" + u["source"].lstrip()
            prev["kind"] = "table"
            stats["table_rows_merged"] = stats.get("table_rows_merged", 0) + 1
            continue
        if (prev and u["kind"] == "body" and prev["kind"] == "body"
                and not u.get("image_only")
                and _needs_stitch(prev["source"], u["source"])
                and len(prev["source"]) + len(u["source"]) <= max_chars * 2):
            prev["source"] = _stitch_text(prev["source"], u["source"])
            prev["page_end"] = u["page_end"]
            prev["stitched"] = True
            prev.setdefault("stitch_pages", [prev["page_start"]])
            prev["stitch_pages"].append(u["page_start"])
            stats["stitched"] += 1
            continue
        merged.append(u)

    for idx, u in enumerate(merged, start=1):
        u["unit_id"] = f"U{idx:04d}"
        span = (f"p.{u['page_start']}" if u["page_start"] == u["page_end"]
                else f"pp.{u['page_start']}-{u['page_end']}")
        if u.get("para_index") and u["kind"] not in ("heading", "caption", "reference"):
            u["anchor"] = f"{span} ¶{u['para_index']}"
        elif u["kind"] == "caption":
            u["anchor"] = f"{span} caption"
        elif u["kind"] == "heading":
            u["anchor"] = span
        else:
            u["anchor"] = span
        if u.get("part"):
            u["anchor"] += f" [{u['part']}]"
        u["chars"] = len(u["source"])
        u["words"] = word_count(u["source"])
        u["lang"] = lang_of(u["source"])
        u["order"] = idx

    return merged, dict(stats)


def _needs_stitch(prev, nxt):
    p, n = prev.rstrip(), nxt.lstrip()
    if not p or not n:
        return False
    if p[-1] in TERMINAL or p[-1] in ")]}）】」”’":
        return False
    if n[0].isupper() and len(n.split()) > 3:
        return False
    if re.match(r"^(?:Table|Fig(?:ure)?|Scheme|Algorithm|DOI|https?://|www\.)", n):
        return False
    if re.match(r"^\d{1,2}(?:\.\d{1,2}){0,3}\.?\s+[A-Z]", n):
        return False
    return bool(re.match(r"^[a-z0-9(\[（]", n) or p.endswith(("-", "—", "/", "and", "or", "of", "the", "in", "to", "for", "with", "that", "which")))


def _stitch_text(prev, nxt):
    p, n = prev.rstrip(), nxt.lstrip()
    if p.endswith("-") and not p.endswith("--"):
        return p[:-1] + n
    return p + " " + n
