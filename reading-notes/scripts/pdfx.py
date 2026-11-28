#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pdfx.py -- 文档抽取层：PDF / DOCX / TXT -> 带页码与版式信息的「块-行」模型。

对外唯一入口::

    from pdfx import extract
    doc = extract("paper.pdf")

返回结构（可 json 序列化）::

    {"path","kind","backend","pages","language","chars",
     "scanned_pages":[...], "warnings":[...],
     "page":[{"number","width","height","blocks":[
               {"kind":"text|image","bbox":[x0,y0,x1,y1],
                "style":"",              # docx 段落样式名，PDF 为空
                "lines":[{"text","bbox","size","bold","italic"}]}]}]}

设计约束
1. PyMuPDF 为主后端（保留字号/粗体/坐标），缺失时依次降级
   pdfplumber -> pdftotext -layout -> 纯文本；每级降级都写入 warnings。
2. 双栏按「全宽块切段 + 段内先左栏后右栏」重排，避免串栏。
3. 扫描页（字符数过少且存在图像）显式标记，不伪造文本；有 OCR 才补。
4. 所有坐标是 PDF point，原点左上（PyMuPDF 约定），便于后续按版式判定。
"""

import os
import re
import shutil
import subprocess
import zipfile

CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
LATIN = re.compile(r"[A-Za-z]")


# --------------------------------------------------------------------------- #
# 归一化与基础工具
# --------------------------------------------------------------------------- #
def norm_space(s):
    """把任意空白（含换行、全角空格）压成单空格并去首尾空白。"""
    return re.sub(r"\s+", " ", (s or "").replace("\u3000", " ")).strip()


def detect_language(text):
    """粗判语种：中文 / 英文 / 其他。阈值来自常见论文正文的字符构成。"""
    sample = text[:200000]
    cjk = len(CJK.findall(sample))
    lat = len(LATIN.findall(sample))
    if cjk > 40 and cjk >= lat * 0.25:
        return "zh"
    if lat > 200:
        return "en"
    return "unknown"


def _bbox_size(bbox):
    try:
        return max(0.0, bbox[2] - bbox[0]), max(0.0, bbox[3] - bbox[1])
    except Exception:
        return 0.0, 0.0


# --------------------------------------------------------------------------- #
# 双栏重排
# --------------------------------------------------------------------------- #
def split_columns(blocks, width):
    """把跨栏的整块按行拆成「左栏段 / 右栏段」。

    PyMuPDF 常把整列参考文献合并成一个块，块级双栏判定因此失效，
    只按 y 排序会让左右栏逐行交错。这里先按行的水平中心拆块，再做区域排序。
    """
    mid = width / 2.0
    tot = sum(len(b["lines"]) for b in blocks if b["kind"] == "text")
    if tot < 20:
        return blocks
    left = right = 0
    for b in blocks:
        if b["kind"] != "text":
            continue
        for ln in b["lines"]:
            cx = (ln["bbox"][0] + ln["bbox"][2]) / 2.0
            if cx < mid - 0.01 * width:
                left += 1
            elif cx > mid + 0.01 * width:
                right += 1
    if left < 0.3 * tot or right < 0.3 * tot:
        return blocks

    out = []
    for b in blocks:
        if b["kind"] != "text":
            out.append(b)
            continue
        run, side = [], None
        for ln in b["lines"]:
            w = ln["bbox"][2] - ln["bbox"][0]
            cur = "F" if w > 0.70 * width else ("L" if (ln["bbox"][0] + ln["bbox"][2]) / 2.0 < mid else "R")
            if run and cur != side:
                out.append(_run_block(b, run))
                run = []
            run.append(ln)
            side = cur
        if run:
            out.append(_run_block(b, run))
    return out


def _run_block(src, lines):
    x0 = min(l["bbox"][0] for l in lines)
    y0 = min(l["bbox"][1] for l in lines)
    x1 = max(l["bbox"][2] for l in lines)
    y1 = max(l["bbox"][3] for l in lines)
    return {"kind": "text", "bbox": [x0, y0, x1, y1], "style": src.get("style", ""), "lines": lines}


def needs_reorder(blocks, height, width=0.0):
    """判断内容流顺序是否明显错乱：相邻行大幅回跳，或段落在两栏间来回切换。

    PyMuPDF 的内容流顺序通常已是阅读顺序；只有出现明确错乱信号才几何重排，
    避免把本来正确的顺序（如悬挂缩进的参考文献）改坏。
    传入的 blocks 应已按行切过栏（每块只属一侧），否则栏检测会被跨栏块干扰。
    """
    boxes = []
    for b in blocks:
        if b["kind"] != "text":
            continue
        for ln in b["lines"]:
            bb = ln.get("bbox") or [0, 0, 0, 0]
            if bb[2] > bb[0]:
                boxes.append(bb)
    if len(boxes) < 4 or height <= 0:
        return False
    jumps = sum(1 for a, b in zip(boxes, boxes[1:]) if b[1] < a[1] - 0.25 * height)
    if jumps / (len(boxes) - 1) > 0.25:
        return True
    if width <= 0:
        return False
    mid = width / 2.0
    rows = [b["bbox"] for b in blocks
            if b["kind"] == "text" and b["lines"]
            and b["bbox"][1] > 0.10 * height
            and (b["bbox"][2] - b["bbox"][0]) < 0.60 * width]
    if len(rows) < 8:
        return False
    lb = [bb for bb in rows if (bb[0] + bb[2]) / 2.0 < mid]
    rb = [bb for bb in rows if (bb[0] + bb[2]) / 2.0 >= mid]
    # 中缝必须是「空」的：任何一条跨中线的行都说明这页不是干净的双栏
    # （图题、跨栏表格、公式都会跨线），此时重排只会把版面拆坏。
    crossers = [bb for bb in boxes
                if bb[0] < mid - 6 and bb[2] > mid + 6 and (bb[2] - bb[0]) < 0.60 * width]
    # 图/表页的“列”其实是散落的短标签（"Input"、"my"、"dog"），不是正文栏：
    # 短行占比过高就不重排。
    short = [bb for bb in rows if (bb[2] - bb[0]) < 0.08 * width]
    if len(short) > 0.2 * len(rows):
        return False
    gutter_ok = (len(lb) >= 4 and len(rb) >= 4 and not crossers
                 and max(bb[2] for bb in lb) < mid + 8
                 and min(bb[0] for bb in rb) > mid - 8)
    if not gutter_ok:
        return False
    flips = sum(1 for a, b in zip(rows, rows[1:])
                if ((a[0] + a[2]) / 2.0 < mid) != ((b[0] + b[2]) / 2.0 < mid))
    return flips / (len(rows) - 1) > 0.35


def order_blocks(blocks, width):
    """按阅读顺序重排块。

    规则：
      * 宽度 > 0.68*页宽 的块视作「全宽块」（标题、通栏摘要、跨栏图表）。
      * 被全宽块切开的区段内部，先输出左栏（块中心 < 页宽/2）再输出右栏。
      * 单栏页面退化为按 y 排序，行为与常规阅读顺序一致。
    """
    if not blocks or width <= 0:
        return blocks

    for b in blocks:
        w, _ = _bbox_size(b["bbox"])
        b["_full"] = w > 0.68 * width
        b["_cx"] = (b["bbox"][0] + b["bbox"][2]) / 2.0

    left = [b for b in blocks if not b["_full"] and b["_cx"] < width * 0.5]
    right = [b for b in blocks if not b["_full"] and b["_cx"] >= width * 0.5]
    two_col = len(left) >= 3 and len(right) >= 3

    ordered = []
    region = []

    def flush():
        if not region:
            return
        if two_col:
            ordered.extend(sorted([b for b in region if b["_cx"] < width * 0.5],
                                  key=lambda b: (round(b["bbox"][1], 1), b["bbox"][0])))
            ordered.extend(sorted([b for b in region if b["_cx"] >= width * 0.5],
                                  key=lambda b: (round(b["bbox"][1], 1), b["bbox"][0])))
        else:
            ordered.extend(sorted(region, key=lambda b: (round(b["bbox"][1], 1), b["bbox"][0])))
        region.clear()

    for b in sorted(blocks, key=lambda b: (round(b["bbox"][1], 1), b["bbox"][0])):
        if b["_full"]:
            flush()
            ordered.append(b)
        else:
            region.append(b)
    flush()

    for b in ordered:
        b.pop("_full", None)
        b.pop("_cx", None)
    return ordered


# --------------------------------------------------------------------------- #
# PyMuPDF 后端
# --------------------------------------------------------------------------- #
def _load_fitz():
    try:
        import pymupdf as fitz  # PyMuPDF >= 1.24
        return fitz
    except Exception:
        pass
    try:
        import fitz  # 老版本
        return fitz
    except Exception:
        return None


def _words_of_line(words, bbox):
    y0, y1 = bbox[1] - 1.5, bbox[3] + 1.5
    x0, x1 = bbox[0] - 1.5, bbox[2] + 1.5
    return [w for w in words if y0 <= (w[1] + w[3]) / 2.0 <= y1 and x0 <= (w[0] + w[2]) / 2.0 <= x1]


def _column_edges(blocks, width):
    """页面上的「主左边缘」：足够多的行从同一 x 起排，才可能是栏的左边界。"""
    xs = []
    for b in blocks:
        if b["kind"] != "text":
            continue
        for ln in b["lines"]:
            if ln["bbox"][2] > ln["bbox"][0]:
                xs.append(round(ln["bbox"][0]))
    need = max(4, int(0.08 * len(xs))) if xs else 0
    edges = []
    for x in sorted(set(xs)):
        n = sum(1 for v in xs if abs(v - x) <= 3)
        if n >= need:
            edges.append(x)
    return edges


def _split_merged_line(line, words, width, height, edges):
    """把 "1 Introduction 3.1 Setup" 这类跨栏拼接行按栏左边界拆开。

    单栏论文的公式行在中线附近也会出现大空隙，因此不能只看空隙：
    右半段必须恰好起排于一条「主左边缘」（即右栏左边界），否则不动。
    """
    if (line["bbox"][3] - line["bbox"][1]) > 0.08 * height:
        return [line]
    if line["bbox"][1] < 0.10 * height:
        return [line]
    ws = _words_of_line(words, line["bbox"])
    if len(ws) < 4:
        return [line]
    mid = width / 2.0
    left = [w for w in ws if w[2] <= mid + 2]
    right = [w for w in ws if w[0] >= mid - 2]
    if len(left) < 1 or len(right) < 2:
        return [line]
    rx = min(w[0] for w in right)
    if not any(abs(rx - e) <= 4 for e in edges if e > mid - 0.10 * width):
        return [line]
    gap = rx - max(w[2] for w in left)
    if gap < 0.03 * width:
        return [line]

    def mk(group):
        txt = norm_space(" ".join(w[4] for w in sorted(group, key=lambda w: (round(w[1], 1), w[0]))))
        bb = [min(w[0] for w in group), min(w[1] for w in group),
              max(w[2] for w in group), max(w[3] for w in group)]
        return {"text": txt, "bbox": [round(v, 2) for v in bb], "size": line["size"],
                "bold": line["bold"], "italic": line["italic"]}
    return [mk(left), mk(right)]


def _split_merged_lines(blocks, words, width, height):
    edges = _column_edges(blocks, width)
    out = []
    for b in blocks:
        if b["kind"] != "text" or not b["lines"]:
            out.append(b)
            continue
        new_lines = []
        for ln in b["lines"]:
            new_lines.extend(_split_merged_line(ln, words, width, height, edges))
        nb = dict(b)
        nb["lines"] = new_lines
        if new_lines:
            nb["bbox"] = [min(l["bbox"][0] for l in new_lines), min(l["bbox"][1] for l in new_lines),
                          max(l["bbox"][2] for l in new_lines), max(l["bbox"][3] for l in new_lines)]
        out.append(nb)
    return out


def _pymupdf(path):
    fitz = _load_fitz()
    if fitz is None:
        return None
    doc = fitz.open(path)
    pages = []
    reordered_pages, warn_pages = [], []
    for pno in range(doc.page_count):
        page = doc[pno]
        width, height = page.rect.width, page.rect.height
        raw = page.get_text("dict")
        blocks = []
        for b in raw.get("blocks", []):
            if b.get("type") == 1:  # image
                blocks.append({"kind": "image", "bbox": list(b.get("bbox", [0, 0, 0, 0])), "lines": []})
                continue
            lines = []
            for ln in b.get("lines", []):
                # 注意：不能丢弃纯空白 span，否则词间空格会整体消失（“of continuous”->“ofcontinuous”）
                spans = [s for s in ln.get("spans", []) if (s.get("text") or "") != ""]
                visible = [s for s in spans if (s.get("text") or "").strip()]
                if not visible:
                    continue
                text = "".join(s.get("text", "") for s in spans)
                if not norm_space(text):
                    continue
                size = max((s.get("size") or 0.0) for s in visible)
                bold = any(bool((s.get("flags") or 0) & 2 ** 4) or "bold" in (s.get("font") or "").lower()
                           for s in visible)
                italic = any(bool((s.get("flags") or 0) & 2 ** 1) or "italic" in (s.get("font") or "").lower()
                             for s in spans)
                lines.append({"text": text, "bbox": list(ln.get("bbox", b.get("bbox", [0, 0, 0, 0]))),
                              "size": round(float(size), 2), "bold": bold, "italic": italic})
            if not lines:
                continue
            blocks.append({"kind": "text", "bbox": list(b.get("bbox", [0, 0, 0, 0])),
                           "style": "", "lines": lines})
        words = []
        try:
            words = page.get_text("words")
        except Exception:
            words = []
        blocks = _split_merged_lines(blocks, words, width, height)
        # 只为「疑似表格页」调用 find_tables：单行窄块 >= 2 时才算疑似，避免全篇开销
        narrow = sum(1 for b in blocks
                     if b["kind"] == "text" and len(b["lines"]) == 1
                     and 0 < (b["bbox"][2] - b["bbox"][0]) < 0.30 * width)
        tables = None
        if narrow >= 2:
            try:
                finder = page.find_tables()
                tables = [[round(float(v), 1) for v in t.bbox] for t in finder.tables]
            except Exception:
                tables = None  # 检测器不可用，交由启发式兜底

        runs = split_columns(blocks, width)   # 逐块按行切出左/右栏段（不改内容）
        # 含表格/图片的页不做几何重排：这类页的“列”多半是单元格与图注，重排会拆坏版面
        has_art = bool(tables) or any(b["kind"] == "image" for b in blocks)
        if not has_art and needs_reorder(runs, height, width):
            ordered = order_blocks(runs, width)
            reordered_pages.append(pno + 1)
        else:
            ordered = blocks
        # 完整性自检：重排/拆行只能改顺序，不能丢字。与 PyMuPDF 原始文本逐页比对字母数字量。
        try:
            # 图中旋转标签不走行模型，会带来 1–2% 的固有差；超过 3% 才视为真丢字
            raw_n = sum(sum(ch.isalnum() for ch in w[4]) for w in page.get_text("words"))
            got_n = sum(ch.isalnum() for ch in "".join(ln["text"] for b in ordered
                                                       if b["kind"] == "text" for ln in b["lines"]))
            if raw_n and (raw_n - got_n) > 0.03 * raw_n:
                warn_pages.append(f"{pno + 1}({got_n}/{raw_n})")
        except Exception:
            pass
        pages.append({"number": pno + 1, "width": round(width, 2), "height": round(height, 2),
                      "blocks": ordered, "tables": tables})
    meta = {"title": (doc.metadata or {}).get("title") or "", "pages": doc.page_count}
    doc.close()
    warn = []
    if reordered_pages:
        warn.append(f"reordered_pages:{','.join(map(str, reordered_pages[:12]))}")
    if warn_pages:
        warn.append("text_loss:" + ",".join(warn_pages[:12]))
    return pages, meta, warn


# --------------------------------------------------------------------------- #
# pdftotext 后端（无版式，仅文本）
# --------------------------------------------------------------------------- #
def _which(name):
    return shutil.which(name)


def _pdftotext(path):
    exe = _which("pdftotext")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "-layout", "-enc", "UTF-8", path, "-"],
                             capture_output=True, timeout=180)
        if out.returncode != 0 or not out.stdout.strip():
            return None
        text = out.stdout.decode("utf-8", "replace")
    except Exception:
        return None
    pages = []
    for i, chunk in enumerate(text.split("\f")):
        lines = [ln.rstrip() for ln in chunk.splitlines()]
        blocks = []
        cur = []
        for ln in lines:
            if not ln.strip():
                if cur:
                    blocks.append(_plain_block(cur))
                    cur = []
            else:
                cur.append(ln)
        if cur:
            blocks.append(_plain_block(cur))
        pages.append({"number": i + 1, "width": 612.0, "height": 792.0, "blocks": blocks})
    while pages and not any(b["lines"] for b in pages[-1]["blocks"]):
        pages.pop()
    return pages, {"title": "", "pages": len(pages)}, ["backend:pdftotext(no_typography)"]


def _plain_block(lines):
    return {"kind": "text", "bbox": [0, 0, 0, 0], "style": "",
            "lines": [{"text": ln, "bbox": [0, 0, 0, 0], "size": 0.0, "bold": False, "italic": False}
                      for ln in lines]}


# --------------------------------------------------------------------------- #
# 纯文本后端 / DOCX
# --------------------------------------------------------------------------- #
def _plaintext(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = raw.decode("utf-8", "replace")
    pages = []
    for i, chunk in enumerate(text.split("\f")):
        lines = [ln.rstrip() for ln in chunk.splitlines()]
        blocks, cur = [], []
        for ln in lines:
            if not ln.strip():
                if cur:
                    blocks.append(_plain_block(cur))
                    cur = []
            else:
                cur.append(ln)
        if cur:
            blocks.append(_plain_block(cur))
        pages.append({"number": i + 1, "width": 612.0, "height": 792.0, "blocks": blocks})
    if not pages:
        pages = [{"number": 1, "width": 612.0, "height": 792.0, "blocks": []}]
    return pages, {"title": "", "pages": len(pages)}, ["backend:plaintext(no_typography)"]


_W_P = re.compile(r"<w:p[ >].*?</w:p>", re.S)
_W_TEXT = re.compile(r"<w:t[^>]*>(.*?)</w:t>", re.S)
_W_STYLE = re.compile(r'<w:pStyle w:val="([^"]+)"')


def _docx(path):
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
    except Exception:
        return None
    blocks = []
    for m in _W_P.finditer(xml):
        seg = m.group(0)
        text = "".join(_W_TEXT.findall(seg))
        text = (text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
                    .replace("&quot;", '"').replace("&apos;", "'"))
        if not norm_space(text):
            continue
        st = _W_STYLE.search(seg)
        style = st.group(1) if st else ""
        head = bool(re.search(r"heading|标题|title", style, re.I))
        blocks.append({"kind": "text", "bbox": [0, 0, 0, 0], "style": style,
                       "lines": [{"text": text, "bbox": [0, 0, 0, 0],
                                  "size": 16.0 if head else 10.5,
                                  "bold": head, "italic": False}]})
    pages = [{"number": 1, "width": 595.0, "height": 842.0, "blocks": blocks}]
    return pages, {"title": "", "pages": 1}, ["backend:docx(no_page_breaks)"]


# --------------------------------------------------------------------------- #
# OCR 兜底（仅在明确检测到扫描页时尝试）
# --------------------------------------------------------------------------- #
def ocr_page(path, pno):
    """有 tesseract 才做，返回 (text, backend) 或 (None, None)。不静默失败。"""
    exe = _which("tesseract")
    if not exe:
        return None, None
    try:
        fitz = _load_fitz()
        if fitz is None:
            return None, None
        doc = fitz.open(path)
        pix = doc[pno - 1].get_pixmap(dpi=200)
        tmp = os.path.join(os.path.dirname(os.path.abspath(path)), f".ocr_p{pno}.png")
        pix.save(tmp)
        out = subprocess.run([exe, tmp, "stdout", "-l", "chi_sim+eng"],
                             capture_output=True, timeout=120)
        os.remove(tmp)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.decode("utf-8", "replace"), "tesseract"
    except Exception:
        return None, None
    return None, None


# --------------------------------------------------------------------------- #
# 总入口
# --------------------------------------------------------------------------- #
def extract(path, do_ocr=True):
    ext = os.path.splitext(path)[1].lower()
    warnings = []

    if ext in (".pdf", ".PDF"):
        res = _pymupdf(path)
        if res is None:
            res = _pdftotext(path)
        if res is None:
            res = _plaintext(path)
            warnings.append("pdf_text_only: 未安装 PyMuPDF/pdftotext，仅取得纯文本，版式与页码不可靠")
        pages, meta, w = res
        kind = "pdf"
    elif ext in (".docx", ".doc"):
        res = _docx(path)
        if res is None:
            return None, f"unsupported_docx: 无法解析 {os.path.basename(path)}"
        pages, meta, w = res
        kind = "docx"
    else:
        pages, meta, w = _plaintext(path)
        kind = "text"
        warnings.append("non_paged_input: 文本类输入无真实页码，锚点以段号为单位")

    warnings.extend(w)

    # 扫描页检测：页字符 < 25 且存在图像块
    scanned = []
    for p in pages:
        txt = "".join(ln["text"] for b in p["blocks"] if b["kind"] == "text" for ln in b["lines"])
        has_img = any(b["kind"] == "image" for b in p["blocks"])
        if len(norm_space(txt)) < 25 and has_img:
            scanned.append(p["number"])
    if scanned:
        warnings.append("scanned_pages:" + ",".join(map(str, scanned[:20])))

    if scanned and do_ocr and kind == "pdf":
        recovered = 0
        for pno in scanned:
            txt, backend = ocr_page(path, pno)
            if not txt:
                continue
            page = pages[pno - 1]
            page["blocks"] = [{"kind": "text", "bbox": [0, 0, 0, 0], "style": "",
                               "lines": [{"text": ln, "bbox": [0, 0, 0, 0], "size": 0.0,
                                          "bold": False, "italic": False}
                                         for ln in txt.splitlines() if ln.strip()]}]
            page["ocr"] = backend
            recovered += 1
        if recovered:
            warnings.append(f"ocr_recovered:{recovered}/{len(scanned)}")
        else:
            warnings.append("ocr_unavailable: 扫描页未恢复文本，相关结论必须标为无法判断")

    all_text = "\n".join("".join(ln["text"] for b in p["blocks"] if b["kind"] == "text" for ln in b["lines"])
                         for p in pages)
    return {
        "path": os.path.abspath(path),
        "kind": kind,
        "backend": next((w.split(":", 1)[1] for w in warnings if w.startswith("backend:")), "pymupdf"),
        "pages": len(pages),
        "language": detect_language(all_text),
        "chars": len(all_text),
        "title_hint": (meta.get("title") or "").strip(),
        "scanned_pages": scanned,
        "warnings": warnings,
        "page": pages,
    }, None


def page_text(page):
    """页文本：块内行以换行连接，块间空行。供锚点校验与检索使用。"""
    out = []
    for b in page["blocks"]:
        if b["kind"] != "text":
            continue
        t = "\n".join(ln["text"] for ln in b["lines"])
        if norm_space(t):
            out.append(t)
    return "\n\n".join(out)


def iter_lines(doc):
    """逐行产出 (page_no, block_idx, line_idx, line)。"""
    for p in doc["page"]:
        for bi, b in enumerate(p["blocks"]):
            if b["kind"] != "text":
                continue
            for li, ln in enumerate(b["lines"]):
                yield p["number"], bi, li, ln


if __name__ == "__main__":
    import json
    import sys
    d, err = extract(sys.argv[1])
    if err:
        print(err)
        sys.exit(2)
    slim = {k: v for k, v in d.items() if k != "page"}
    slim["page_count"] = len(d["page"])
    print(json.dumps(slim, ensure_ascii=False, indent=2))
