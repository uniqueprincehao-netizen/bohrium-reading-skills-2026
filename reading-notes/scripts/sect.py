#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sect.py -- 章节切分：从版式与编号恢复论文自身的章节树。

输入 pdfx.extract() 的 doc；输出::

    {"title", "body_size", "structure":"typographic|numbered|estimated",
     "sections":[{"id","level","title","role","page_start","page_end",
                  "line_start","line_end","children":[idx],"confidence"}],
     "captions":[{"label","kind","page","quote"}],
     "dropped":[{"text","page","reason"}],
     "warnings":[...]}

判定顺序（从强到弱）
1. 版式：行字号显著大于正文 / 加粗 + 短行；
2. 编号：`3`、`3.1`、`III.`、`Appendix A`；
3. 篇名：Abstract / Introduction / ... / References 的中英常用名；
4. 三者都没有时，用页面结构估计并在 structure 中如实标 estimated。
"""

import re

from pdfx import CJK as CJK_RE, norm_space

# --------------------------------------------------------------------------- #
# 篇名词表（中英）
# --------------------------------------------------------------------------- #
CANON = {
    "abstract": "abstract", "summary": "abstract", "摘要": "abstract",
    "introduction": "introduction", "引言": "introduction", "前言": "introduction",
    "background": "introduction", "研究背景": "introduction",
    "related work": "related_work", "related works": "related_work",
    "literature review": "related_work", "相关工作": "related_work", "文献综述": "related_work",
    "method": "method", "methods": "method", "methodology": "method",
    "approach": "method", "materials and methods": "method", "methods and materials": "method",
    "model": "method", "方法": "method", "研究方法": "method", "模型与方法": "method",
    "experiment": "experiment", "experiments": "experiment",
    "experimental setup": "experiment", "experimental section": "experiment", "实验": "experiment",
    "results": "results", "result": "results", "results and discussion": "results",
    "findings": "results", "结果": "results", "结果与分析": "results",
    "discussion": "discussion", "讨论": "discussion",
    "conclusion": "conclusion", "conclusions": "conclusion",
    "concluding remarks": "conclusion", "conclusion and outlook": "conclusion",
    "结论": "conclusion", "结语": "conclusion", "结论与展望": "conclusion",
    "limitations": "limitations", "局限": "limitations", "研究局限": "limitations",
    "references": "references", "bibliography": "references", "literature cited": "references",
    "参考文献": "references",
    "appendix": "appendix", "appendices": "appendix", "supplementary material": "supplementary",
    "附录": "appendix",
    "acknowledgements": "acknowledgements", "acknowledgments": "acknowledgements", "致谢": "acknowledgements",
    "funding": "funding", "data availability": "data_availability",
    "作者贡献": "contributions", "author contributions": "contributions",
}

NUM_ARABIC = re.compile(r"^\s*(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+(\S.*)$")
NUM_ROMAN = re.compile(r"^\s*((?:[IVXLC]{1,6})|(?:[A-H]))\.\s+(\S.*)$")
CAPTION = re.compile(r"^\s*(fig(?:ure)?\.?|table|tab\.|图|表|scheme|chart)\s*"
                     r"([0-9]{1,3}|[IVX]{1,4}|[A-Z])\s*[.:：|｜]?\s*(.*)$", re.I)
RUNIN = re.compile(r"^\s*(abstract|摘要)\s*[—–\-:：]\s*(\S.*)$", re.I)
NUM_ONLY = re.compile(r"^(?:\d{1,2}(?:\.\d{1,2}){0,3}\.?|[IVXLC]{1,6}\.|[A-H]\.)$")

STOP_TITLE = {"abstract", "introduction", "references"}


def _strip_number(t):
    """去掉标题前的编号，返回 (number, core)。"""
    m = NUM_ARABIC.match(t)
    if m and len(m.group(2)) > 1:
        return m.group(1), m.group(2).strip()
    m = NUM_ROMAN.match(t)
    if m and len(m.group(2)) > 2:
        return m.group(1), m.group(2).strip()
    return None, t.strip()


def _canon(t):
    core = _strip_number(t)[1]
    key = re.sub(r"[\s\.。、:：]+$", "", core.lower())
    key = re.sub(r"\s+", " ", key)
    if key in CANON:
        return CANON[key]
    # 允许 "1 Introduction and Motivation" 这类扩展名
    for k, v in CANON.items():
        if not key.startswith(k + " "):
            continue
        if k in ("appendix", "supplementary", "references"):
            return v          # 附录标题往往很长（"Appendix for “...论文标题...”"）
        if len(key) <= len(k) + 28:
            return v
    return None


def _looks_caption(t):
    return bool(CAPTION.match(t)) and len(t) < 400


def _is_terminal(t):
    return bool(re.search(r"[.。;；,，]$", t.strip()))


def _table_blocks(page):
    """返回属于表格的块下标集合。

    优先使用 PDF 结构化检测（PyMuPDF find_tables）得到的表格 bbox；
    没有时退化为「同一水平带 >=3 个单行窄块且整带跨过版面中线」的启发式。
    目的不是重建表格，而是把表头单元格（Model / big / Petrov et al.）
    排除在标题候选之外——它们加粗且短，极易被误判为章节标题。
    """
    W = page.get("width") or 612.0
    boxes = page.get("tables")
    marked = set()
    if boxes is not None:
        # 检测器可用：即使没检出表格也信任它（避免把作者栏误当表格）
        for bi, b in enumerate(page["blocks"]):
            if b["kind"] != "text" or not b.get("bbox"):
                continue
            cx = (b["bbox"][0] + b["bbox"][2]) / 2.0
            cy = (b["bbox"][1] + b["bbox"][3]) / 2.0
            for x0, y0, x1, y1 in boxes:
                if x0 - 2 <= cx <= x1 + 2 and y0 - 2 <= cy <= y1 + 2:
                    marked.add(bi)
                    break
        return marked
    if boxes:
        for bi, b in enumerate(page["blocks"]):
            if b["kind"] != "text" or not b.get("bbox"):
                continue
            cx = (b["bbox"][0] + b["bbox"][2]) / 2.0
            cy = (b["bbox"][1] + b["bbox"][3]) / 2.0
            for x0, y0, x1, y1 in boxes:
                if x0 - 2 <= cx <= x1 + 2 and y0 - 2 <= cy <= y1 + 2:
                    marked.add(bi)
                    break
        return marked

    cands = []
    for bi, b in enumerate(page["blocks"]):
        if b["kind"] != "text" or len(b["lines"]) != 1 or not b.get("bbox"):
            continue
        w = b["bbox"][2] - b["bbox"][0]
        if 0 < w < 0.30 * W:
            cands.append((bi, b["bbox"]))
    cands.sort(key=lambda x: x[1][1])
    band = []
    for bi, bb in cands:
        if not band:
            band = [(bi, bb)]
            continue
        b0, b1 = band[0][1][1], band[0][1][3]
        if min(bb[3], b1) - max(bb[1], b0) > 0.5 * max(1.0, min(bb[3] - bb[1], b1 - b0)):
            band.append((bi, bb))
        else:
            if len(band) >= 3 and (max(x[1][2] for x in band) - min(x[1][0] for x in band)) > 0.35 * W:
                marked.update(b[0] for b in band)
            band = [(bi, bb)]
    if len(band) >= 3 and (max(x[1][2] for x in band) - min(x[1][0] for x in band)) > 0.35 * W:
        marked.update(b[0] for b in band)
    return marked


def _numeric_row(t):
    """无框线表格的数据行：6 个以上词且过半是数值（"84.4 88.4 86.7 92.7 88.5 ..."）。"""
    toks = t.split()
    if len(toks) < 6:
        return False
    nums = sum(1 for k in toks if re.fullmatch(r"[\d.,/+\-–%]+", k))
    return nums >= 0.5 * len(toks) and nums >= 4


def _wordart(page):
    """词级排版的图页：每个单词一个块（注意力可视化、词云、部分海报式排版）。

    这类页不是正文，若混入句库会产出 "It"、"is"、"in" 这种单句单元，
    反而污染笔记。判定为图页后只保留题注。
    """
    blocks = [b for b in page["blocks"] if b["kind"] == "text" and b["lines"]]
    if len(blocks) < 20:
        return False
    lens = [len(norm_space(" ".join(l["text"] for l in b["lines"]))) for b in blocks]
    short = sum(1 for L in lens if L <= 12)
    return short / len(blocks) > 0.6


def flatten(doc):
    """把块-行模型拉平成按阅读顺序的行序列。"""
    lines = []
    for p in doc["page"]:
        h = p["height"] or 792.0
        cells = _table_blocks(p)
        wordart = _wordart(p)
        for bi, b in enumerate(p["blocks"]):
            if b["kind"] != "text":
                continue
            for li, ln in enumerate(b["lines"]):
                t = ln["text"].rstrip()
                if not norm_space(t):
                    continue
                bb = ln.get("bbox") or [0, 0, 0, 0]
                if bb[2] <= bb[0] or bb[3] <= bb[1]:
                    zone = "body"   # 无版式后端（txt/docx）：没有页边概念
                elif bb[3] < 0.075 * h:
                    zone = "top"
                elif bb[1] > 0.935 * h:
                    zone = "bottom"
                else:
                    zone = "body"
                if bi in cells:
                    zone = "table"
                elif _numeric_row(t):
                    zone = "table"
                elif wordart and not _looks_caption(norm_space(t)):
                    zone = "figure"
                lines.append({
                    "page": p["number"], "block": bi, "line": li,
                    "text": t, "norm": norm_space(t),
                    "size": ln.get("size") or 0.0,
                    "bold": bool(ln.get("bold")),
                    "style": b.get("style") or "",
                    "bbox": ln.get("bbox") or [0, 0, 0, 0],
                    "y0": (ln.get("bbox") or [0, 0, 0, 0])[1],
                    "y1": (ln.get("bbox") or [0, 0, 0, 0])[3],
                    "h": h,
                    "zone": zone,
                })
    return lines


def body_font_size(lines):
    """按字符数加权的字号众数；排除 0（无版式后端）。"""
    hist = {}
    for ln in lines:
        s = round(ln["size"], 1)
        if s <= 0:
            continue
        hist[s] = hist.get(s, 0) + len(ln["norm"])
    if not hist:
        return 0.0
    return max(hist.items(), key=lambda kv: kv[1])[0]


def drop_running(lines, npages):
    """去掉跨页重复的页眉页脚、页码、arXiv 水印。"""
    counts = {}
    for ln in lines:
        if ln["zone"] not in ("top", "bottom"):
            continue
        key = re.sub(r"\d+", "#", ln["norm"].lower())
        if len(key) > 90:
            continue
        counts.setdefault(key, set()).add(ln["page"])
    repeated = {k for k, pgs in counts.items() if len(pgs) >= max(3, int(npages * 0.3))}

    kept, dropped = [], []
    for ln in lines:
        key = re.sub(r"\d+", "#", ln["norm"].lower())
        if ln["zone"] in ("top", "bottom") and key in repeated:
            dropped.append({"text": ln["norm"], "page": ln["page"], "reason": "running_header"})
            continue
        if ln["zone"] in ("top", "bottom") and re.fullmatch(r"(page\s*)?\d{1,4}(\s*(/|of)\s*\d{1,4})?", ln["norm"].lower()):
            dropped.append({"text": ln["norm"], "page": ln["page"], "reason": "page_number"})
            continue
        if re.match(r"^arxiv:\S+", ln["norm"], re.I) or "downloaded from" in ln["norm"].lower():
            dropped.append({"text": ln["norm"], "page": ln["page"], "reason": "watermark"})
            continue
        kept.append(ln)
    return kept, dropped


def title_of(lines, body):
    """首页上半部最大字号的连续行，作为标题。"""
    first = [ln for ln in lines if ln["page"] == 1 and ln["zone"] == "body"]
    if not first:
        return ""
    top = sorted(first, key=lambda ln: ln["size"], reverse=True)[:12]
    if not top or top[0]["size"] <= body * 1.05:
        return ""
    size = top[0]["size"]
    cands = [ln for ln in first if abs(ln["size"] - size) < 0.6 and ln["y0"] < first[0]["h"] * 0.45]
    cands.sort(key=lambda ln: ln["y0"])
    title = norm_space(" ".join(ln["text"] for ln in cands[:4]))
    if len(title) < 8 or len(title) > 320:
        return ""
    return title


def merge_number_lines(lines, body):
    """PDF 常把「3.1」与「Encoder and Decoder Stacks」拆成两行，这里合并为一个标题行。"""
    out, i = [], 0
    while i < len(lines):
        ln = lines[i]
        if NUM_ONLY.match(ln["norm"]) and i + 1 < len(lines):
            nxt = lines[i + 1]
            # 标题可能相对编号有悬挂缩进（如 "3.2.3" + 右移 30pt 的标题），
            # 但表格单元格是并排的，x 差通常远大于 4.5 倍字号，仍可区分。
            dx = nxt["bbox"][0] - ln["bbox"][0]
            near = (abs(nxt["y0"] - ln["y1"]) < max(42.0, 3.4 * (ln["size"] or 10.0))
                    and -2.0 <= dx <= max(36.0, 4.5 * (ln["size"] or 10.0))
                    and (ln["bold"] or ln["size"] >= body))
            ok_text = (len(nxt["norm"]) <= 90 and not _is_terminal(nxt["norm"])
                       and len(re.findall(r"[A-Za-z\u4e00-\u9fff]", nxt["norm"])) >= 2)
            if nxt["page"] == ln["page"] and near and ok_text:
                merged = dict(nxt)
                merged["text"] = ln["norm"] + " " + nxt["norm"]
                merged["norm"] = norm_space(merged["text"])
                merged["bold"] = ln["bold"] or nxt["bold"]
                merged["size"] = max(ln["size"], nxt["size"])
                merged["bbox"] = [min(ln["bbox"][0], nxt["bbox"][0]), ln["bbox"][1],
                                  max(ln["bbox"][2], nxt["bbox"][2]), nxt["bbox"][3]]
                merged["y0"] = ln["y0"]
                out.append(merged)
                i += 2
                continue
        out.append(ln)
        i += 1
    return out


def score_heading(ln, body):
    t = ln["norm"]
    if not t or len(t) > 150:
        return 0
    letters = len(re.findall(r"[A-Za-z\u4e00-\u9fff]", t))
    if letters < 2:
        return 0
    if ln.get("zone") == "table":
        return 0
    if re.match(r"^[·•\-\*\|]\s*", t):
        return 0
    words = len(t.split())
    canon = _canon(t) if len(t) <= 70 else None
    if canon and t[:1].islower() and not CJK_RE.match(t[:1]):
        canon = None  # 小写 "results" 多是正文里的 run-in 小标题，不是章节
    num, core = _strip_number(t)
    if num and NUM_ROMAN.match(t) and ("," in core or len(core.split()) > 8):
        num = None  # "A. Author, B. Author" 这类作者行不是附录标题
    if num and (". " in core or core[:1].islower()):
        num = None  # "0.3 F1 behind ... This" 是表格脚注，不是 0.3 节
    big = body > 0 and ln["size"] >= body + 0.8
    bold = ln["bold"] or "heading" in (ln["style"] or "").lower() or "标题" in (ln["style"] or "")
    short = words <= 18 or (len(t) <= 40 and body > 0)
    s = 0
    if canon:
        s += 5
    if num and short and not _is_terminal(t) and len(core) > 2:
        s += 4
    if big:
        s += 3
    if bold and short:
        s += 2
    if "heading" in (ln["style"] or "").lower() or "标题" in (ln["style"] or ""):
        s += 3
    if t.isupper() and 3 <= len(t) <= 60:
        s += 1
    if _is_terminal(t):
        s -= 3
    if any(ch in t for ch in "=+±×"):
        s -= 2
    if _looks_caption(t):
        s -= 6
    if re.match(r"^(https?://|www\.|doi|arxiv)", t, re.I):
        s -= 4
    if len(t) < 2:
        s -= 3
    return s if s >= 4 else 0


def _drop_front_matter(heads, dropped):
    """页首作者/机构行：同一水平带上一串短标题样式的行，整组丢弃。"""
    out, i = [], 0
    while i < len(heads):
        idx, ln, sc = heads[i]
        grp = [heads[i]]
        j = i + 1
        while (j < len(heads) and heads[j][1]["page"] == 1
               and abs(heads[j][1]["y0"] - grp[0][1]["y0"]) < 26
               and len(heads[j][1]["norm"].split()) <= 6):
            grp.append(heads[j])
            j += 1
        geom = ln["bbox"][2] > ln["bbox"][0]      # 无版式输入没有坐标，不做此判定
        if (geom and ln["page"] == 1 and ln["y0"] < 0.35 * ln["h"] and len(grp) >= 2
                and all(len(g[1]["norm"].split()) <= 6 for g in grp)):
            for g in grp:
                dropped.append({"text": g[1]["norm"], "page": 1, "reason": "front_matter"})
            i = j
            continue
        out.append(heads[i])
        i += 1
    return out


def _merge_wrapped(heads):
    """标题被排版折成多行（常见于附录大标题）：同一字号、紧邻、上句未完则合并。"""
    out, extra, i = [], set(), 0
    while i < len(heads):
        idx, ln, sc = heads[i]
        text, last, j = ln["norm"], ln, i + 1
        while j < len(heads):
            idx2, ln2, sc2 = heads[j]
            same = (ln["bbox"][2] > ln["bbox"][0] and ln2["page"] == last["page"]
                    and 0 <= ln2["y0"] - last["y1"] < max(8.0, 1.4 * (last["size"] or 10.0))
                    and abs((ln2["size"] or 0) - (last["size"] or 0)) < 0.6)
            cont = (not _is_terminal(text)
                    and (ln2["norm"][:1].isupper() or ln2["norm"][:1] in "“\"(") )
            if same and cont and len(text) + len(ln2["norm"]) < 220:
                text = text + " " + ln2["norm"]
                extra.add(idx2)
                last = ln2
                j += 1
            else:
                break
        if j > i + 1:
            merged = dict(last)
            merged["text"] = text
            merged["norm"] = norm_space(text)
            merged["y0"] = ln["y0"]
            merged["size"] = max(ln["size"], last["size"])
            merged["bbox"] = [min(ln["bbox"][0], last["bbox"][0]), ln["bbox"][1],
                              max(ln["bbox"][2], last["bbox"][2]), last["bbox"][3]]
            out.append((idx, merged, max(sc, heads[j - 1][2])))
        else:
            out.append(heads[i])
        i = j
    return out, extra


def build(doc):
    lines_all = flatten(doc)
    body = body_font_size(lines_all)
    lines, dropped = drop_running(lines_all, doc["pages"])

    # run-in 摘要（"Abstract— ..."）拆成标题 + 正文
    expanded = []
    for ln in lines:
        m = RUNIN.match(ln["text"])
        if m and len(ln["norm"]) > 30:
            expanded.append(dict(ln, text=m.group(1), norm=norm_space(m.group(1)),
                                 size=body or ln["size"], bold=True, y1=ln["y0"] + 1))
            rest = m.group(2)
            expanded.append(dict(ln, text=rest, norm=norm_space(rest)))
        else:
            expanded.append(ln)
    lines = merge_number_lines(expanded, body)
    title = title_of(lines, body)
    if not title:
        # 无版式输入（txt/docx 片段）退化为「首页第一行」，但排除期刊页眉与投稿信息
        first = next((ln for ln in lines if ln["page"] == 1 and ln["zone"] == "body"), None)
        if first and 8 <= len(first["norm"]) <= 200 and not _canon(first["norm"]) \
                and not re.match(r"^(ieee|proceedings|journal|original article|research article|"
                                 r"doi|arxiv|preprint|vol\.|no\.)", first["norm"], re.I):
            title = first["norm"]

    title_key = re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", title.lower())
    heads = []
    for idx, ln in enumerate(lines):
        if title_key and ln["page"] == 1:
            k = re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", ln["norm"].lower())
            if k and (k == title_key or k in title_key) and ln["size"] >= body * 1.05:
                continue  # 标题行不是章节
        sc = score_heading(ln, body)
        if sc:
            heads.append((idx, ln, sc))

    # 同名标题去重：保留首次出现（目录页/页眉重复）
    seen, uniq = set(), []
    for idx, ln, sc in heads:
        key = re.sub(r"^[\d\.\s]+", "", ln["norm"].lower())
        if key in seen and len(key) > 4:
            dropped.append({"text": ln["norm"], "page": ln["page"], "reason": "duplicate_heading"})
            continue
        seen.add(key)
        uniq.append((idx, ln, sc))
    heads = uniq
    heads = _drop_front_matter(heads, dropped)
    heads, extra_lines = _merge_wrapped(heads)

    sections = []
    for k, (idx, ln, sc) in enumerate(heads):
        num, core = _strip_number(ln["norm"])
        level = (num.count(".") + 1) if (num and NUM_ARABIC.match(ln["norm"])) else 1
        if NUM_ROMAN.match(ln["norm"]):
            level = 1
        end = len(lines)
        for idx2, ln2, _ in heads[k + 1:]:
            num2, _ = _strip_number(ln2["norm"])
            lv2 = (num2.count(".") + 1) if (num2 and NUM_ARABIC.match(ln2["norm"])) else 1
            if lv2 <= level:
                end = idx2
                break
        conf = "high" if sc >= 7 else ("medium" if sc >= 5 else "low")
        sections.append({
            "level": level,
            "title": norm_space(core)[:180],
            "title_raw": ln["norm"][:180],
            "role": _canon(ln["norm"]) or "other",
            "page_start": ln["page"],
            "page_end": _page_end(lines, idx, end, ln["page"]),
            "line_start": idx,
            "line_end": end - 1,
            "confidence": conf,
            "score": sc,
            "children": [],
        })

    # 附录之后的所有章节统一标 appendix，避免把附录小标题当正文结构
    seen_appendix = False
    for sec in sections:
        if sec["role"] == "appendix":
            seen_appendix = True
        elif seen_appendix and sec["role"] not in ("references", "acknowledgements"):
            sec["role"] = "appendix"

    heading_lines = {h[0] for h in heads} | extra_lines

    # 层级挂接
    stack = []
    for i, s in enumerate(sections):
        while stack and sections[stack[-1]]["level"] >= s["level"]:
            stack.pop()
        if stack:
            sections[stack[-1]]["children"].append(i)
            s["parent"] = stack[-1]
        stack.append(i)

    structure = "typographic" if body > 0 else "numbered"
    warnings = []
    level1 = [i for i, s in enumerate(sections) if s["level"] == 1]
    if len(level1) < 3:
        warnings.append("weak_structure: 一级标题少于 3 个，章节可能依赖估计")
        structure = "estimated"
        if len(sections) < 3:
            sections = _page_sections(doc)
            level1 = list(range(len(sections)))
            warnings.append("page_split: 未识别出标题，按页边界切分（结论须标注结构不可靠）")

    # 给一级章节编号 S0, S1, ...；子章节继承所属一级章节的 id 作为 top
    for n, i in enumerate(level1):
        sections[i]["id"] = f"S{n}"
        sections[i]["top"] = i
    for i, s in enumerate(sections):
        s.setdefault("id", f"S?{i}")
    for i, s in enumerate(sections):
        if "top" in s:
            continue
        cur, guard = i, 0
        while "parent" in sections[cur] and guard < 20:
            cur = sections[cur]["parent"]
            guard += 1
        sections[i]["top"] = cur if sections[cur]["level"] == 1 else i
    for i, s in enumerate(sections):
        s["top_id"] = sections[s["top"]]["id"]
        s["is_top"] = (s["top"] == i)

    body_pages = {ln["page"] for ln in lines if ln["zone"] == "body"}
    visual_pages = [p["number"] for p in doc["page"]
                    if p["number"] not in body_pages
                    and any(b["kind"] == "text" and b["lines"] for b in p["blocks"])]
    if visual_pages:
        warnings.append("visual_pages:" + ",".join(map(str, visual_pages[:12])))

    captions = []
    for ln in lines:
        m = CAPTION.match(ln["norm"])
        if m and len(ln["norm"]) >= 8:
            label = f"{m.group(1).rstrip('.:').lower()} {m.group(2)}"
            captions.append({"label": label, "kind": "table" if m.group(1).lower().startswith(("table", "tab", "表")) else "figure",
                             "page": ln["page"], "quote": ln["norm"][:300], "y": round(ln["y0"], 1)})

    refs = next((s for s in sections if s["role"] == "references"), None)

    return {
        "title": title,
        "body_size": body,
        "structure": structure,
        "sections": sections,
        "level1": level1,
        "captions": captions,
        "dropped": dropped[:80],
        "references_start": refs["line_start"] if refs else None,
        "visual_pages": visual_pages,
        "warnings": warnings,
        "lines": lines,
        "heading_lines": sorted(heading_lines),
    }


def _page_end(lines, idx, end, fallback):
    """章节末页：回扫最后一个正文行，跳过图表题注与页边行。"""
    for j in range(end - 1, idx, -1):
        if lines[j]["zone"] == "body" and not _looks_caption(lines[j]["norm"]):
            return lines[j]["page"]
    return fallback


def _page_sections(doc):
    out = []
    for p in doc["page"]:
        out.append({"level": 1, "title": f"p.{p['number']}", "title_raw": f"p.{p['number']}",
                    "role": "other", "page_start": p["number"], "page_end": p["number"],
                    "line_start": 0, "line_end": 0, "confidence": "low", "score": 0,
                    "children": [], "parent": None})
    return out


def outline(sect):
    """返回便于人读的章节树文本。"""
    rows = []
    for i in sect["level1"]:
        s = sect["sections"][i]
        rows.append(f"{s['id']}  {s['title']}  (p.{s['page_start']}-{s['page_end']}, {s['role']}, {s['confidence']})")
        for c in s["children"]:
            cs = sect["sections"][c]
            rows.append(f"    - {cs['title']}  (p.{cs['page_start']}-{cs['page_end']}, {cs['role']})")
    return "\n".join(rows)
