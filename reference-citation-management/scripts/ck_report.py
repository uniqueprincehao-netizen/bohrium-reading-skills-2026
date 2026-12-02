#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ck_report.py — deduplication, verification, rendering and result assembly."""

from __future__ import annotations

import difflib
import html
import json
import os
import re
import zipfile

from ck_core import (CJK_RE, authors_list, clean, first_author_surname,
                     format_reference, norm_doi, norm_title, tokenize,
                     TYPE_CODES)
from ck_doc import PH_RE, find_markers, split_sentences

# --------------------------------------------------------------------------
# deduplication
# --------------------------------------------------------------------------

PREPRINT_HINT = re.compile(
    r"arxiv|biorxiv|medrxiv|ssrn|research\s*square|preprints?\.org|预印本|"
    r"chemrxiv|techrxiv|osf\s*preprints|中国科技论文在线", re.I)
SIBLING_HINT = re.compile(
    r"(?:part|第)\s*(?:[12i]{1,3}|one|two|上|下|中)\s*(?:篇|部分)?|"
    r"\((?:\d)\)|（\d）|\bI{1,3}\s*[-–]\s*I{1,3}\b|续[一二三四]", re.I)


def title_sim(a, b):
    na, nb = norm_title(a), norm_title(b)
    if not na or not nb:
        return 0.0
    r = difflib.SequenceMatcher(None, na, nb).ratio()
    ta, tb = set(tokenize(na)), set(tokenize(nb))
    j = len(ta & tb) / len(ta | tb) if (ta and tb) else 0.0
    return max(r, (r + j) / 2)


def compare_pair(a, b):
    """Return (action, confidence, basis, flags).

    action: "merge"  — same work, merge automatically
            "review" — strong hint but insufficient evidence, keep separate and
                       surface for human confirmation (never auto-merged)
            "keep"   — positively judged as different works (a reason is given)
            "none"   — no relation
    """
    da, db = norm_doi(a.get("doi")), norm_doi(b.get("doi"))
    ta, tb = a.get("title", ""), b.get("title", "")
    sa, sb = first_author_surname(a).lower(), first_author_surname(b).lower()
    ya, yb = a.get("year"), b.get("year")
    va, vb = a.get("volume", ""), b.get("volume", "")
    pa, pb = a.get("pages", ""), b.get("pages", "")
    sim = title_sim(ta, tb)
    shared = len(set(tokenize(ta)) & set(tokenize(tb)))

    if da and db:
        if da == db:
            return "merge", 0.99, "DOI 完全一致", []
        return "keep", 0.0, "DOI 不同，判为不同文献", ["doi_conflict"]

    if SIBLING_HINT.search(ta) or SIBLING_HINT.search(tb):
        if norm_title(ta) != norm_title(tb):
            return "keep", 0.0, "题名含分篇/续篇标识，判为不同文献", ["sibling_version"]

    same_author = bool(sa and sa == sb)
    same_year = bool(ya and yb and ya == yb)
    near_year = bool(ya and yb and abs(ya - yb) <= 2)
    is_preprint = (PREPRINT_HINT.search(a.get("container", "")) or
                   PREPRINT_HINT.search(b.get("container", "")) or
                   a.get("type") == "preprint" or b.get("type") == "preprint")

    if same_author and same_year and sim >= 0.93:
        return "merge", 0.95, f"题名相似度 {sim:.2f}＋第一作者与年份一致", []
    if same_author and near_year and sim >= 0.90 and (va and va == vb):
        return "merge", 0.90, f"题名相似度 {sim:.2f}＋作者一致＋卷号一致", []
    if same_author and is_preprint and sim >= 0.85:
        return "merge", 0.84, "预印本与正式发表版同源（作者＋题名相近）", ["version_preference"]
    if same_author and is_preprint and sim >= 0.62 and shared >= 3 and \
            (not ya or not yb or abs(ya - yb) <= 3):
        return ("review", 0.68,
                f"疑预印本/正式版同源（题名相似度 {sim:.2f}，共有实词 {shared} 个），"
                f"证据不足以自动合并", ["preprint_uncertain"])
    if same_author and sim >= 0.88 and a.get("type") != b.get("type") and \
            {a.get("type"), b.get("type")} & {"conference", "journal"}:
        return "merge", 0.80, "会议版与期刊版同源（作者＋题名相近）", ["version_preference"]
    if (a.get("lang") != b.get("lang") and same_year and va and va == vb and
            pa and pa == pb and sim < 0.5):
        return "merge", 0.76, "中英文题名但卷、期、页、年完全一致，判为同源双语著录", ["cross_language"]
    if sim >= 0.96 and not same_author and same_year:
        return "review", 0.70, f"题名与年份相近，第一作者缺失或不一致（题名相似度 {sim:.2f}）", ["author_unconfirmed"]
    if sim >= 0.90 and same_author and ya and yb and abs(ya - yb) > 2:
        return "keep", 0.0, "题名相似但年份相差较大，判为不同文献", ["year_gap"]
    if same_author and same_year and sim >= 0.60:
        return "keep", 0.0, f"同一作者同年但题名差异较大（{sim:.2f}），判为不同文献", ["same_author_diff_work"]
    return "none", 0.0, "", []


def dedup(lib, cfg=None):
    n = len(lib)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    decisions, candidates, incompatible = [], [], set()
    members_by_root = {i: {i} for i in range(n)}
    strongest = {}
    for i in range(n):
        for j in range(i + 1, n):
            action, confidence, basis, flags = compare_pair(lib[i], lib[j])
            if action == "none":
                continue
            record = {"a": lib[i]["key"], "b": lib[j]["key"],
                      "a_title": lib[i].get("title"), "b_title": lib[j].get("title"),
                      "confidence": confidence, "basis": basis, "flags": flags,
                      "decision": "keep_separate" if action == "keep" else action}
            if action == "merge":
                candidates.append((i, j, record))
                for source, match in ((i, j), (j, i)):
                    score, matches = strongest.get(source, (0, set()))
                    if confidence > score:
                        strongest[source] = (confidence, {match})
                    elif confidence == score:
                        matches.add(match)
            else:
                decisions.append(record)
                if action == "keep":
                    incompatible.add((i, j))
    ambiguous = {}
    for index, (_, matches) in strongest.items():
        distinct = next(((a, b) for a in sorted(matches) for b in sorted(matches)
                         if (a, b) in incompatible), None)
        if distinct:
            ambiguous[index] = distinct

    for i, j, record in sorted(candidates, key=lambda item: -item[2]["confidence"]):
        left, right = find(i), find(j)
        if left == right:
            continue
        conflict = (ambiguous.get(i) or ambiguous.get(j)) if record["confidence"] < 0.99 else None
        conflict = conflict or next(((a, b) for a in sorted(members_by_root[left])
                         for b in sorted(members_by_root[right])
                         if (min(a, b), max(a, b)) in incompatible), None)
        if conflict:
            blocked_a, blocked_b = (lib[k]["key"] for k in conflict)
            record["decision"] = "review"
            record["flags"] = [*record["flags"], "group_conflict"]
            record["basis"] += f"。候选存在身份冲突：{blocked_a} 与 {blocked_b} 已判为不同文献，须核实后再合并。"
        else:
            parent[right] = left
            members_by_root[left].update(members_by_root.pop(right))
        decisions.append(record)

    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)

    merged, key_map = [], {}
    for root, idxs in groups.items():
        members = [lib[i] for i in idxs]
        if len(members) == 1:
            merged.append(members[0])
            key_map[members[0]["key"]] = members[0]["key"]
            continue
        base = _merge_records(members)
        merged.append(base)
        for m in members:
            key_map[m["key"]] = base["key"]

    return merged, key_map, decisions


_PREF = ["doi", "title", "container", "year", "volume", "issue", "pages",
         "publisher", "place", "edition", "abstract", "url"]


def _merge_records(members):
    members = sorted(members, key=lambda r: (-len(r.get("abstract") or ""),
                                            -len(json.dumps(r.get("raw", {}), ensure_ascii=False)),
                                            r["key"]))
    # prefer the formally published record as the identity anchor
    members.sort(key=lambda r: (1 if PREPRINT_HINT.search(r.get("container", "")) else 0,
                                r.get("type") == "preprint"))
    base = json.loads(json.dumps(members[0], ensure_ascii=False))
    sources, conflicts = {}, []
    for f in _PREF:
        for m in members[1:]:
            v = m.get(f)
            if not v or (isinstance(v, str) and not v.strip()):
                continue
            cur = base.get(f)
            if not cur or (isinstance(cur, str) and not cur.strip()):
                base[f] = v
                sources[f] = m["key"]
            elif str(cur) != str(v) and f in ("year", "volume", "issue", "pages", "doi", "container"):
                conflicts.append({"field": f, "kept": cur, "discarded": v,
                                  "kept_from": sources.get(f, members[0]["key"]),
                                  "discarded_from": m["key"]})
    alts = [m.get("abstract") for m in members[1:] if m.get("abstract") and m.get("abstract") != base.get("abstract")]
    if alts:
        base["alt_abstract"] = alts
    base["src_ids"] = sorted({x for m in members for x in m.get("src_ids", [])})
    base["merge"] = {
        "merged_from": [m["key"] for m in members],
        "merged_from_titles": [m.get("title") for m in members],
        "basis": "；".join(sorted({d["basis"] for d in [
            {"basis": compare_pair(members[0], m)[2]} for m in members[1:]] if d["basis"]})) or "同源",
        "confidence": round(max([compare_pair(members[0], m)[1] for m in members[1:]] or [0]), 2),
        "field_sources": sources,
        "conflicts": conflicts,
    }
    return base


def rekey(lib, prefix="R"):
    for i, r in enumerate(lib):
        old = r.get("key")
        r["key"] = f"{prefix}{i + 1:04d}"
        r["_old_key"] = old
    return lib


# --------------------------------------------------------------------------
# verification
# --------------------------------------------------------------------------

DOI_RE = re.compile(r"^10\.\d{4,9}/[-._;()/:a-zA-Z0-9<>]+$")


def verify(lib, blocks, order, plan, gaps, cfg):
    checks = []

    def add(cid, level, target, msg, evidence=None):
        checks.append({"check": cid, "level": level, "target": target,
                       "message": msg, "evidence": evidence or {}})

    for r in lib:
        d = r.get("doi", "")
        if d and not DOI_RE.match(d):
            add("doi_syntax", "error", r["key"], f"DOI 格式不合法：{d}", {"doi": d})
        if not r.get("authors"):
            add("missing_author", "warn", r["key"], "缺少作者字段", {"title": r.get("title")})
        if not r.get("year"):
            add("missing_year", "warn", r["key"], "缺少年份字段", {"title": r.get("title")})
        if r.get("type") == "journal" and not r.get("container"):
            add("missing_container", "warn", r["key"], "期刊论文缺少刊名", {"title": r.get("title")})
        if r.get("year") and (r["year"] < 1500 or r["year"] > 2100):
            add("year_out_of_range", "error", r["key"], f"年份异常：{r['year']}")
        if r.get("page_start") and re.search(r"\D", r["page_start"]):
            add("page_malformed", "info", r["key"], f"页码格式待核：{r.get('pages')}")
        if r.get("container") and PREPRINT_HINT.search(r["container"]):
            add("preprint_source", "info", r["key"],
                "来源为预印本，正式发表信息需人工确认", {"container": r["container"]})

    dois = {}
    for r in lib:
        if r.get("doi"):
            dois.setdefault(r["doi"], []).append(r["key"])
    for d, ks in dois.items():
        if len(ks) > 1:
            add("doi_duplicate", "error", ",".join(ks), f"同一 DOI 出现在多条记录：{d}")

    cited = set(order.keys())
    for r in lib:
        if r["key"] not in cited:
            add("uncited_reference", "info", r["key"], "该条目未被正文引用",
                {"title": r.get("title")})

    for p in plan:
        if p.get("status") != "inserted":
            continue
        for ins in p.get("inserted", []):
            if ins["score"] < 0.22:
                add("weak_topical_match", "warn", ins["key"],
                    f"句 {p['sentence_id']} 与所引文献主题重合度偏低（{ins['score']}），建议人工复核",
                    {"sentence": p.get("sentence"), "basis": ins.get("basis")})
            ref = next((x for x in lib if x["key"] == ins["key"]), None)
            if ref and re.search(r"\d\s*(?:%|％|倍|万|亿|个百分点)", p.get("sentence", "")):
                nums_s = set(re.findall(r"\d+(?:\.\d+)?", p.get("sentence", "")))
                ref_text = (ref.get("abstract") or "") + " " + " ".join(ref.get("alt_abstract") or [])
                nums_r = set(re.findall(r"\d+(?:\.\d+)?", ref_text + " " + (ref.get("title") or "")))
                if nums_s and not (nums_s & nums_r):
                    add("numeric_claim_unverified", "warn", ins["key"],
                        f"句 {p['sentence_id']} 含量化论断，该文献题名/摘要未见同一数值，需核对原文数据",
                        {"numbers_in_claim": sorted(nums_s)[:6]})

    html_text = "".join(b["text"] for b in blocks)
    left = PH_RE.findall(html_text)
    if left:
        add("unresolved_placeholder", "error", "document",
            f"仍有 {len(left)} 处未解析的引用占位符")
    qmarks = html_text.count("[?]")
    if qmarks:
        add("unresolved_citation", "error", "document", f"有 {qmarks} 处引用未能定位到文献条目")

    for g in gaps:
        add("evidence_gap", "warn", g["sentence_id"],
            "论断句在文献库中找不到可支撑条目，未插入引用", g)

    lv = {"error": 0, "warn": 0, "info": 0}
    for c in checks:
        lv[c["level"]] = lv.get(c["level"], 0) + 1
    return {"checks": checks, "counts": lv,
            "passed": lv["error"] == 0,
            "note": "离线核验仅做字段级与文本级一致性检查；DOI 可解析性需联网确认"}


# --------------------------------------------------------------------------
# rendering
# --------------------------------------------------------------------------

def blocks_to_markdown(blocks):
    out = []
    for b in blocks:
        t = b["text"]
        if b["kind"] == "heading":
            out.append("#" * max(1, min(6, b.get("level", 2))) + " " + t)
        elif b["kind"] == "list":
            out.append(t if re.match(r"^\s*(?:[-*+•]|\d+[.)])", t) else "- " + t)
        elif b["kind"] == "table":
            out.append(t)
        elif b["kind"] == "quote":
            out.append("> " + t)
        elif b["kind"] == "caption":
            out.append(t)
        else:
            out.append(t)
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def build_reflist_text(lib, order, style, system=None):
    """Entries in citation order (顺序编码制) or alphabetical (著者-出版年制)."""
    keyed = [(order[k], r) for k, r in ((k, next((x for x in lib if x["key"] == k), None))
                                        for k in order) if r]
    if (system or ("numeric" if style in ("gb7714", "ieee") else "author-year")) == "numeric":
        keyed.sort(key=lambda x: x[0])
        return [f"[{n}] " + format_reference(r, style, None) for n, r in keyed]
    keyed.sort(key=lambda x: (first_author_surname(x[1]).lower(), x[1].get("year") or 0))
    return [format_reference(r, style, None) for _, r in keyed]


def build_html(title, md_body, ref_entries, style_label):
    body_html = _md_to_html(md_body)
    refs = "\n".join(f"<p class=\"ref\">{html.escape(e)}</p>" for e in ref_entries)
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title>
<style>
  :root {{ --ink:#1a1a1a; --muted:#5c5c5c; --rule:#d8d8d8; --bg:#fdfdfb; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--bg); color:var(--ink);
    font-family:"Songti SC","SimSun","Source Han Serif SC",Georgia,serif;
    font-size:16px; line-height:1.85; }}
  main {{ max-width:820px; margin:0 auto; padding:56px 40px 80px; }}
  h1 {{ font-size:1.55em; line-height:1.4; margin:0 0 1.2em; }}
  h2 {{ font-size:1.22em; margin:2em 0 .7em; padding-bottom:.25em;
       border-bottom:1px solid var(--rule); }}
  h3 {{ font-size:1.06em; margin:1.6em 0 .5em; }}
  p {{ margin:0 0 .85em; text-align:justify; text-justify:inter-ideograph; }}
  .ref {{ font-size:.88em; line-height:1.7; margin:0 0 .45em; padding-left:2.2em;
          text-indent:-2.2em; color:var(--ink); }}
  .meta {{ color:var(--muted); font-size:.85em; margin-bottom:2em; }}
  .marker {{ font-family:ui-monospace,Consolas,monospace; font-size:.9em; }}
  @media print {{ body {{ background:#fff; font-size:11.5pt; }}
    main {{ max-width:none; padding:0; }} }}
</style></head><body><main>
<div class="meta">{html.escape(style_label)}</div>
{body_html}
<h2>参考文献</h2>
{refs}
</main></body></html>"""


def _md_to_html(md):
    lines = md.split("\n")
    out, in_ul = [], False
    for ln in lines:
        if not ln.strip():
            if in_ul:
                out.append("</ul>")
                in_ul = False
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", ln)
        if m:
            if in_ul:
                out.append("</ul>")
                in_ul = False
            lvl = len(m.group(1))
            out.append(f"<h{lvl}>{_inline(m.group(2))}</h{lvl}>")
            continue
        if re.match(r"^\s*[-*+•]\s+", ln):
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            out.append("<li>" + _inline(re.sub(r"^\s*[-*+•]\s+", "", ln)) + "</li>")
            continue
        if ln.startswith("|"):
            out.append(f"<p class=\"marker\">{html.escape(ln)}</p>")
            continue
        out.append("<p>" + _inline(ln) + "</p>")
    if in_ul:
        out.append("</ul>")
    return "\n".join(out)


def _inline(s):
    s = html.escape(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"<em>\1</em>", s)
    s = re.sub(r"\[\^([^\]]+)\]", r"<sup>\1</sup>", s)
    return s


DOCX_CT = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
</Types>"""

DOCX_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""

DOCX_DOCRELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""

DOCX_STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:docDefaults><w:rPrDefault><w:rPr>
<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="宋体"/>
<w:sz w:val="24"/><w:szCs w:val="24"/><w:lang w:val="en-US" w:eastAsia="zh-CN"/>
</w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:line="360" w:lineRule="auto" w:after="80"/>
<w:jc w:val="both"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/>
<w:basedOn w:val="Normal"/><w:pPr><w:spacing w:before="320" w:after="160"/>
<w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/><w:sz w:val="32"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/>
<w:basedOn w:val="Normal"/><w:pPr><w:spacing w:before="240" w:after="120"/>
<w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/><w:sz w:val="28"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="RefItem"><w:name w:val="RefItem"/>
<w:basedOn w:val="Normal"/><w:pPr><w:ind w:left="480" w:hanging="480"/>
<w:spacing w:after="60"/></w:pPr><w:rPr><w:sz w:val="21"/></w:rPr></w:style>
</w:styles>"""


def _docx_para(text, style=None):
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    runs = []
    for i, seg in enumerate(text.split("\n")):
        if i:
            runs.append("<w:r><w:br/></w:r>")
        runs.append('<w:r><w:t xml:space="preserve">%s</w:t></w:r>' % html.escape(seg))
    return f"<w:p>{ppr}{''.join(runs)}</w:p>"


def build_docx(path, blocks, ref_entries):
    parts = []
    for b in blocks:
        if b["kind"] == "heading":
            parts.append(_docx_para(b["text"], "Heading1" if b.get("level", 2) <= 1 else "Heading2"))
        else:
            parts.append(_docx_para(b["text"]))
    parts.append(_docx_para("参考文献", "Heading1"))
    for e in ref_entries:
        parts.append(_docx_para(e, "RefItem"))
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           "<w:body>" + "".join(parts) +
           '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
           '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/></w:sectPr>'
           "</w:body></w:document>")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", DOCX_CT)
        z.writestr("_rels/.rels", DOCX_RELS)
        z.writestr("word/_rels/document.xml.rels", DOCX_DOCRELS)
        z.writestr("word/styles.xml", DOCX_STYLES)
        z.writestr("word/document.xml", doc)
    return path


# --------------------------------------------------------------------------
# result assembly & output-contract mapping
# --------------------------------------------------------------------------

CONTRACT_HINTS = [
    ("manuscript", ("manuscript", "draft", "document", "paper", "稿件", "正文", "定稿", "revised", "cited")),
    ("references", ("reference", "bibliograph", "citation_list", "refs", "文献", "参考文献", "ref_list")),
    ("citation_plan", ("citation", "in_text", "marker", "引用", "锚", "anchor")),
    ("dedup", ("dedup", "duplicate", "merge", "重复", "去重", "归并")),
    ("verification", ("verif", "check", "qa", "consisten", "核验", "检查", "一致")),
    ("change_log", ("change", "diff", "log", "修改", "变更", "记录")),
    ("status", ("status", "state", "状态")),
    ("uncertainty", ("uncertain", "manual", "flag", "不确定", "人工", "疑")),
    ("summary", ("summary", "report", "note", "说明", "摘要", "结论")),
    ("artifacts", ("artifact", "file", "output", "产物", "文件")),
]


def _contract_fields(contract):
    if not contract:
        return []
    if isinstance(contract, list):
        return [c if isinstance(c, str) else c.get("name") or c.get("field") for c in contract if isinstance(c, (str, dict))]
    if isinstance(contract, dict):
        if isinstance(contract.get("properties"), dict):
            return list(dict.fromkeys([*contract["properties"], *(contract.get("required") or [])]))
        for k in ("fields", "required", "properties", "output_contract", "keys"):
            v = contract.get(k)
            if isinstance(v, list):
                return [c if isinstance(c, str) else c.get("name") or c.get("field") for c in v if isinstance(c, (str, dict))]
            if isinstance(v, dict):
                return list(v.keys())
        return [k for k in contract.keys() if k not in ("case_id", "notes")]
    return []


def map_contract(contract, canonical, overrides=None):
    """Bind declared fields to real outputs and keep missing values explicit."""
    properties = contract.get("properties", contract.get("fields", contract)) if isinstance(contract, dict) else {}
    properties = properties if isinstance(properties, dict) else {}
    echo, unmapped = {}, []
    manuscript = canonical["manuscript"]
    references = canonical["references"]
    aliases = {
        "manuscript_path": manuscript["path"],
        "reference_list": references["entries"],
        "dedup_report": canonical["dedup"],
        "verification_report": canonical["verification"],
    }
    expected_types = {"string": str, "array": list, "object": dict, "boolean": bool,
                      "integer": int, "number": (int, float)}
    for field in _contract_fields(contract):
        if not isinstance(field, str) or not field.strip():
            continue
        key = field.strip()
        low = key.lower()
        spec = properties.get(key, {})
        kind = spec.get("type") if isinstance(spec, dict) else None
        target = next((name for name, hints in CONTRACT_HINTS
                       if any(hint in low for hint in hints)), None)
        source = key if key in canonical else target
        if overrides and key in overrides and key not in ("case_id", "status"):
            value = overrides[key]
        elif low in aliases:
            value = aliases[low]
        else:
            value = canonical.get(source)
            if kind == "array" and source == "artifacts":
                value = list(canonical["artifacts"].values())
            elif kind == "array" and source == "references":
                value = references["entries"]
            elif kind == "string" and source == "manuscript":
                value = manuscript["docx"] if "docx" in low else manuscript["path"]
            elif kind == "string" and source == "references":
                value = references["path"]
        expected = expected_types.get(kind) if isinstance(kind, str) else None
        if expected and (not isinstance(value, expected) or (isinstance(value, bool) and kind in ("integer", "number"))):
            value = None
        if value is None:
            unmapped.append(key)
        echo[key] = value
    return echo, unmapped
