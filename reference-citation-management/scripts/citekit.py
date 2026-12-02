#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""citekit — reference & citation manager for academic manuscripts.

Usage
-----
  python citekit.py inspect --input /input/case.json
  python citekit.py run     --input /input/case.json --out /app/output
  python citekit.py run     --input case.json --out out --style apa --online
  python citekit.py format  --input case.json --style ieee --out refs.md
  python citekit.py selftest

Every run writes result.json plus editable manuscript artifacts.  Nothing is
invented: citations can only point at records present in the supplied library.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import traceback
import shutil
import subprocess
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import ck_core as C
import ck_doc as D
import ck_report as R

VERSION = "1.0.0"


# --------------------------------------------------------------------------
# input resolution
# --------------------------------------------------------------------------

MS_KEYS = ("manuscript", "manuscript_text", "manuscript_path", "manuscript_md",
           "document", "doc", "draft", "paper", "article", "article_text",
           "text", "content", "source", "source_text", "input_text",
           "稿件", "正文", "文稿", "原文", "正文文本")
LIB_KEYS = ("library", "references", "bibliography", "refs", "literature",
            "reference_library", "reference_list", "reference_records",
            "sources", "candidate_references", "bib",
            "文献库", "文献", "参考文献库")
FILE_KEYS = ('path', 'local_path', 'file', 'filename')
CONTRACT_KEYS = ("output_contract", "output_contracts", "deliverables",
                 "required_outputs", "output_spec", "契约", "输出契约")


def _first(d, keys):
    for k in keys:
        if k in d and d[k] not in (None, "", [], {}):
            return d[k], k
    low = {str(k).lower(): k for k in d}
    for k in keys:
        kk = low.get(k.lower())
        if kk and d[kk] not in (None, "", [], {}):
            return d[kk], kk
    return None, None


def listed_file(case, base_dir, suffixes, preferred):
    """Resolve one declared file, retaining ambiguity as a missing input."""
    paths = {}
    def walk(value, role=""):
        if isinstance(value, list):
            for item in value:
                walk(item, role)
        elif isinstance(value, dict):
            label = str(value.get("role") or value.get("type") or role)
            for key, item in value.items():
                if key not in ("role", "type", "description", "title"):
                    walk(item, label if key in ("path", "file", "filename", "local_path") else key)
        elif isinstance(value, str) and len(value) < 500 and "\n" not in value:
            path = Path(base_dir, value)
            if path.suffix.lower() in suffixes and path.is_file() and path.name.lower() not in {"task.md", "readme.md", "case.json"}:
                exact = any(x in (role + " " + path.stem).lower() for x in preferred)
                paths[path.resolve()] = max(paths.get(path.resolve(), 0), 2 if exact else 1)
    for key in ("materials", "inputs", "input_files", "files", "resources"):
        walk(case.get(key))
    if not paths:
        return None
    winners = [p for p, weight in paths.items() if weight == max(paths.values())]
    return winners[0] if len(winners) == 1 else None


def resolve_manuscript(case, base_dir):
    v, k = _first(case, MS_KEYS)
    if v is None:
        for sub in ("materials", "inputs", "input", "data", "files", "resources"):
            if isinstance(case.get(sub), dict):
                v, k = _first(case[sub], MS_KEYS)
                if v is not None:
                    base_dir = os.path.join(base_dir, "")
                    break
    if v is None:
        path = listed_file(case, base_dir, {".md", ".markdown", ".txt", ".tex", ".docx"},
                           ("manuscript", "draft", "稿件", "正文"))
        if path is None:
            return "", None, "not_found"
        text, _ = D.read_any(path)
        return text, "materials", "path:" + os.path.relpath(path, base_dir)
    if isinstance(v, dict):
        v2, descriptor = _first(v, ("text", "content", "body", "markdown", "md", *FILE_KEYS))
        if isinstance(v2, str):
            v = v2
            if descriptor in FILE_KEYS and not Path(base_dir, v).is_file():
                return "", k, "missing_path:" + v
        else:
            return "", None, "dict_without_text"
    if not isinstance(v, str):
        return "", None, "unsupported_type"
    s = v.strip().lstrip("\ufeff")
    cand = s if os.path.isabs(s) else os.path.join(base_dir, s)
    if len(s) < 500 and "\n" not in s and os.path.isfile(cand):
        text, fmt = D.read_any(cand)
        return text, k, "path:" + os.path.relpath(cand, base_dir)
    if k.endswith("_path") or re.fullmatch(r"[^\n]+\.(?:md|tex|txt|docx)", s, re.I):
        return "", k, "missing_path:" + s
    return v, k, "inline"


def resolve_library(case, base_dir):
    v, k = _first(case, LIB_KEYS)
    if v is None:
        for sub in ("materials", "inputs", "input", "data", "files", "resources"):
            if isinstance(case.get(sub), dict):
                v, k = _first(case[sub], LIB_KEYS)
                if v is not None:
                    break
    if v is None:
        path = listed_file(case, base_dir, {".bib", ".ris", ".enw", ".json"},
                           ("bib", "library", "refs", "references", "文献"))
        if path is None:
            return None, None
        v, k = str(path), "materials"
    if isinstance(v, dict):
        path, _ = _first(v, FILE_KEYS)
        if isinstance(path, str):
            v = path
    return v, k


def read_task(case, base_dir, input_path):
    for key in ("task", "task_text", "instruction", "prompt", "要求", "task_md"):
        if isinstance(case.get(key), str) and case[key].strip():
            return case[key]
    p = os.path.join(base_dir, "task.md")
    if os.path.isfile(p):
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    for p in (os.path.join(os.path.dirname(input_path), "task.md"), "/input/task.md"):
        if os.path.isfile(p):
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                return f.read()
    return ""


def detect_requirements(task, case):
    t = (task or "") + " " + json.dumps({k: v for k, v in case.items()
                                        if isinstance(v, str)}, ensure_ascii=False)
    req = {"style": None, "system": None, "dedupe": None, "verify": None,
           "renumber": None, "bilingual": None, "evidence": []}

    def hit(pat, name):
        m = re.search(pat, t, re.I)
        if m:
            req["evidence"].append({"requirement": name, "matched": m.group(0)[:40]})
            return True
        return False

    for pat, st in ((r"GB\s*/?\s*T\s*7714[-\s]?20\d\d", "gb7714"),
                    (r"国标|顺序编码制|著者[-—]出版年制", "gb7714"),
                    (r"\bAPA\s*7|APA\s*第?7", "apa"), (r"\bAPA\b", "apa"),
                    (r"\bIEEE\b", "ieee"), (r"\bMLA\b", "mla"),
                    (r"\bChicago\b|芝加哥", "chicago")):
        if re.search(pat, t, re.I):
            req["style"] = st
            break
    if re.search(r"著者[-—]出版年|author[- ]date|作者[-—]年份", t, re.I):
        req["system"] = "author-year"
    elif re.search(r"顺序编码|顺序编号|numeric|数字编号", t, re.I):
        req["system"] = "numeric"
    req["dedupe"] = bool(re.search(r"去重|合并|重复|duplicate|dedup|merge", t, re.I))
    req["verify"] = bool(re.search(r"核验|核查|校验|真实|verify|check|fabricat", t, re.I))
    req["renumber"] = bool(re.search(r"重编|编号|序号|renumber|顺序", t, re.I))
    req["bilingual"] = bool(re.search(r"双语|中英|bilingual", t, re.I))
    return req


# --------------------------------------------------------------------------
# main pipeline
# --------------------------------------------------------------------------

def render_docx_pdf(docx_path):
    """Render the final Office file with an isolated LibreOffice profile."""
    source = Path(docx_path).resolve()
    binary = shutil.which("soffice") or shutil.which("libreoffice")
    if not binary and os.name == "nt":
        candidate = Path(os.environ.get("ProgramFiles", ""), "LibreOffice/program/soffice.exe")
        if candidate.is_file():
            binary = str(candidate)
    if not binary:
        raise RuntimeError("未找到 LibreOffice")
    target = source.with_suffix(".pdf")
    with tempfile.TemporaryDirectory() as scratch:
        tmp = Path(scratch)
        command = [binary, "-env:UserInstallation=" + (tmp / "profile").as_uri(),
                   "--headless", "--convert-to", "pdf", "--outdir", str(tmp), str(source)]
        subprocess.run(command, check=True, capture_output=True, timeout=90)
        rendered = tmp / target.name
        if not rendered.is_file() or not rendered.read_bytes().startswith(b"%PDF-"):
            raise RuntimeError("LibreOffice 未返回 PDF")
        shutil.copyfile(rendered, target)
    return str(target)


def save_result(out_dir, result):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as stage:
        path = Path(stage) / "result.json"
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
        os.replace(path, out / path.name)


def read_case(input_path):
    case = json.loads(Path(input_path).read_text(encoding="utf-8-sig"))
    if not isinstance(case, dict):
        raise ValueError("case.json must contain a JSON object")
    return case


def run_pipeline(input_path, out_dir, style=None, system=None, min_score=0.17,
                 claim_min=0.24, merge_span=True, max_per=2, online=False,
                 verbose=False, fields_path=None):
    t0 = time.time()
    log = {"version": VERSION, "started": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "input": input_path, "steps": [], "assumptions": [], "errors": []}

    def step(name, **kw):
        log["steps"].append({"step": name, "t": round(time.time() - t0, 3), **kw})

    case, base_dir, case_id = {}, os.path.dirname(os.path.abspath(input_path)), ""
    try:
        case = read_case(input_path)
        case_id = str(case.get("case_id") or case.get("id") or case.get("caseId") or
                      os.path.splitext(os.path.basename(input_path))[0])
    except Exception as e:
        log["errors"].append(f"case.json 读取失败：{e}")
        case = {}
        case_id = os.path.splitext(os.path.basename(str(input_path)))[0]
    step("load_case", case_id=case_id, keys=list(case.keys())[:40])

    contract, _ = _first(case, CONTRACT_KEYS)
    initial = dict.fromkeys(R._contract_fields(contract))
    initial.update(case_id=case_id, status="partial", sources=[],
                   uncertainty=[{"type": "in_progress", "detail": "引用材料整理与核验尚未完成"}])
    save_result(out_dir, initial)

    task = read_task(case, base_dir, input_path)
    req = detect_requirements(task, case)
    style = C.norm_style(style or req["style"] or case.get("style") or "gb7714")
    system = system or req["system"] or ("numeric" if style in ("gb7714", "ieee") else "author-year")
    step("detect_requirements", style=style, system=system,
         dedupe=req["dedupe"], verify=req["verify"])

    ms_text, ms_key, ms_src = resolve_manuscript(case, base_dir)
    lib_raw, lib_key = resolve_library(case, base_dir)
    if not ms_text and ms_src == "not_found" and Path(base_dir, "manuscript.md").is_file():
        ms_text = Path(base_dir, "manuscript.md").read_text(encoding="utf-8-sig")
        ms_src, ms_key = "path:manuscript.md", "manuscript"
    if not ms_text.strip():
        log["errors"].append("未找到稿件正文：" + ms_src)
    step("resolve_inputs", manuscript=ms_src, manuscript_key=ms_key,
         library_key=lib_key, chars=len(ms_text or ""))

    fmt = D._guess_fmt_from_text(ms_text or "")
    if ms_src.startswith("path:"):
        suffix = Path(ms_src[5:]).suffix.lower()
        if suffix in {".md", ".markdown", ".txt", ".docx", ".tex"}:
            fmt = "tex" if suffix == ".tex" else "md"
    blocks_all = D.parse_blocks(ms_text or "", fmt)
    body_blocks, ref_blocks = D.split_ref_section(blocks_all)
    parsed_entries = []
    for b in ref_blocks:
        for line in [b["text"]]:
            r = D.parse_ref_string(line)
            if r and r.get("title"):
                marker = re.match(r"^\s*(?:[\[［](\d+)[\]］]|(\d+)[.)、])", line)
                if marker:
                    r["_number"] = int(marker.group(1) or marker.group(2))
                parsed_entries.append(r)
    step("parse_manuscript", blocks=len(blocks_all), body=len(body_blocks),
         ref_section_entries=len(parsed_entries))

    lib, lib_meta = C.load_library(lib_raw, base_dir) if lib_raw is not None else ([], {"source": "none"})
    if not lib and parsed_entries:
        lib, lib_meta = C.load_library(parsed_entries, base_dir)
        lib_meta["source"] = "parsed_from_reference_section"
        log["assumptions"].append({
            "item": "文献库来源",
            "assumption": "case 未提供结构化文献库，改为从文末参考文献列表逐条解析",
            "impact": "解析字段为启发式结果，卷期页与作者可能有偏差",
        })
    if not lib:
        log["errors"].append("未找到可用文献库（library/references 为空且文末无可解析条目）")
    step("load_library", source=lib_meta.get("source"), count=len(lib))

    # ---- dedup -----------------------------------------------------------
    lib_before = len(lib)
    lib_pre = json.loads(json.dumps(lib, ensure_ascii=False))  # snapshot for号码回溯
    lib, key_map, decisions = R.dedup(lib)
    merged_groups = [d for d in decisions if d["decision"] == "merge"]
    review_pairs = [d for d in decisions if d["decision"] == "review"]
    # stable re-key, remember mapping from any old key
    old_keys = {}
    for r in lib:
        old_keys[r.get("_old_key") or r["key"]] = r
    R.rekey(lib)
    final_key_of_old = {}
    for r in lib:
        for src in (r.get("merge", {}) or {}).get("merged_from", []) or [r.get("_old_key")]:
            if src:
                final_key_of_old[src] = r["key"]
        final_key_of_old[r.get("_old_key") or r["key"]] = r["key"]
    for old, new in list(key_map.items()):
        final_key_of_old[old] = final_key_of_old.get(old, new)
    # rebuild key_map against final keys
    key_map = {k: final_key_of_old.get(k, final_key_of_old.get(v, v)) for k, v in key_map.items()}
    for d in decisions:
        d["a_final"] = final_key_of_old.get(d["a"], d["a"])
        d["b_final"] = final_key_of_old.get(d["b"], d["b"])
    step("dedup", before=lib_before, after=len(lib), merged_pairs=len(merged_groups),
         review_pairs=len(review_pairs))

    by_key = {r["key"]: r for r in lib}
    key_set = set(by_key)

    # ---- old numbering -> keys ------------------------------------------
    num2key, num_assume = {}, "none"
    if parsed_entries:
        duplicate_numbers = {n for n, count in _counts(row.get("_number", order)
                             for order, row in enumerate(parsed_entries, 1)).items() if count > 1}
        for i, ent in enumerate(parsed_entries, 1):
            number = ent.get("_number", i)
            if str(number) in duplicate_numbers:
                log["errors"].append(f"文末编号 {number} 重复，保留该编号等待确认")
                continue
            ent = C.make_ref(ent, i, source="manuscript")
            doi = ent["doi"]
            author = C.first_author_surname(ent).casefold()
            ranked = {}
            for record in lib_pre:
                if doi:
                    score = 1.0 if doi == C.norm_doi(record.get("doi")) else 0.0
                else:
                    similarity = R.title_sim(ent.get("title", ""), record.get("title", ""))
                    if similarity < 0.62:
                        continue
                    score = similarity
                    for field in ("year", "volume", "pages"):
                        if ent.get(field) and str(ent[field]) == str(record.get(field)):
                            score += 0.05
                    if author and author == C.first_author_surname(record).casefold():
                        score += 0.05
                if score:
                    key = final_key_of_old[record["key"]]
                    ranked[key] = max(ranked.get(key, 0.0), round(score, 6))
            best_score = max(ranked.values(), default=0)
            matches = [key for key, score in ranked.items() if score == best_score]
            if len(matches) == 1:
                num2key[number] = matches[0]
                num_assume = "matched_by_doi_or_bibliography"
            else:
                log["assumptions"].append({
                    "item": f"文末编号 {number} 映射",
                    "assumption": "未能与文献库条目可靠匹配，正文中对应编号保留原样",
                    "impact": "该编号未参与重排",
                })
    elif lib:
        for i, r in enumerate(lib_pre, 1):
            num2key[i] = final_key_of_old.get(r["key"], r["key"])
        num_assume = "positional"
        log["assumptions"].append({
            "item": "编号映射",
            "assumption": "case 未给文末列表，按文献库给定顺序视作原编号 1..n",
            "impact": "若原编号与库顺序不一致，需人工校正",
        })
    step("map_old_numbers", mapped=len(num2key), mode=num_assume)

    ay_index = {}
    for r in lib:
        fam = C.first_author_surname(r).lower()
        if fam and r.get("year"):
            identity = (fam, str(r["year"])[:4])
            ay_index[identity] = None if identity in ay_index else r["key"]

    # ---- normalize existing markers -------------------------------------
    norm_issues = []
    body_norm = []
    key_alias = {}
    for r in lib_pre or lib:
        for sid in r.get("src_ids") or []:
            s2 = str(sid).strip()
            key_alias[s2] = final_key_of_old.get(r["key"], r["key"])
            key_alias[s2.lower()] = key_alias[s2]
    for b in body_blocks:
        nt, iss = D.normalize_markers(b["text"], num2key, key_set, ay_index, key_alias)
        norm_issues.extend([{**i, "block": b["text"][:40]} for i in iss])
        body_norm.append({**b, "text": nt})
    step("normalize_markers", issues=len(norm_issues))

    # ---- insert citations ------------------------------------------------
    index = D.build_index(lib)
    cfg = {"min_score": min_score, "claim_min": claim_min,
           "merge_span": merge_span, "max_citations_per_sentence": max_per}
    blocks_out, plan, gaps = D.plan_and_insert(body_norm, lib, index, cfg)
    inserted = [p for p in plan if p.get("status") == "inserted"]
    step("insert_citations", sentences_with_new_citation=len(inserted),
         evidence_gaps=len(gaps))

    # ---- numbering -------------------------------------------------------
    order = D.assign_numbers(blocks_out)
    renumber = []
    for old_num, key in sorted(num2key.items()):
        if key in order:
            renumber.append({"old_number": old_num, "new_number": order[key],
                             "key": key, "title": by_key.get(key, {}).get("title")})
    blocks_final = D.render_citations(blocks_out, order, style, by_key, system)
    step("renumber", cited=len(order), remapped=sum(1 for x in renumber
                                                    if x["old_number"] != x["new_number"]))

    # ---- verify ----------------------------------------------------------
    audit = D.audit_existing(blocks_out, lib, index, thr=cfg["min_score"] + 0.02)
    ver = R.verify(lib, blocks_final, order, plan, gaps, cfg)
    ver["existing_citations"] = audit
    for a in audit:
        if a["flag"]:
            ver["checks"].append({
                "check": "existing_citation_mismatch", "level": "warn",
                "target": a["worst_key"],
                "message": f"原稿该句所引文献与句意主题重合度偏低（{a['worst_score']}），建议复核",
                "evidence": a,
            })
            ver["counts"]["warn"] = ver["counts"].get("warn", 0) + 1
    ver["numbering"] = renumber
    ver["numbering_continuous"] = (sorted(order.values()) == list(range(1, len(order) + 1))) if order else True
    ver["marker_issue_count"] = len(norm_issues)
    if not ver["numbering_continuous"]:
        ver["checks"].append({"check": "numbering_gap", "level": "error", "target": "numbering",
                              "message": "正文编号不连续", "evidence": {"order": order}})
    step("verify", counts=ver["counts"], passed=ver["passed"])

    # ---- render ----------------------------------------------------------
    os.makedirs(out_dir, exist_ok=True)
    sys_label = "顺序编码制" if system == "numeric" else "著者-出版年制"
    base_label = C.STYLES[style]["label"].replace(" 顺序编码制", "")
    style_label = base_label if sys_label in base_label else f"{base_label}（{sys_label}）"
    ref_entries = R.build_reflist_text(lib, order, style, system)
    title = ""
    for b in blocks_final:
        if b["kind"] == "heading" and b.get("level", 2) <= 1:
            title = b["text"]
            break
    if not title:
        for b in blocks_final:
            if b["kind"] in ("para",):
                title = b["text"][:40]
                break
    title = title or "稿件"

    md_body = R.blocks_to_markdown(blocks_final)
    md_full = md_body.rstrip() + "\n\n## 参考文献\n\n" + "\n\n".join(ref_entries) + "\n"
    paths = {}
    paths["manuscript"] = os.path.join(out_dir, "manuscript_cited.md")
    with open(paths["manuscript"], "w", encoding="utf-8") as f:
        f.write(md_full)
    paths["manuscript_body"] = os.path.join(out_dir, "manuscript_body_only.md")
    with open(paths["manuscript_body"], "w", encoding="utf-8") as f:
        f.write(md_body)
    paths["references"] = os.path.join(out_dir, "references.md")
    with open(paths["references"], "w", encoding="utf-8") as f:
        f.write(f"# 参考文献（{C.STYLES[style]['label']}）\n\n" + "\n\n".join(ref_entries) + "\n")
    paths["bibtex"] = os.path.join(out_dir, "references.bib")
    with open(paths["bibtex"], "w", encoding="utf-8") as f:
        f.write(C.export_list([by_key[k] for k in sorted(order, key=lambda x: order[x])
                               if k in by_key], "bibtex") + "\n")
    paths["ris"] = os.path.join(out_dir, "references.ris")
    with open(paths["ris"], "w", encoding="utf-8") as f:
        f.write(C.export_list([by_key[k] for k in sorted(order, key=lambda x: order[x])
                               if k in by_key], "ris") + "\n")
    paths["html"] = os.path.join(out_dir, "preview.html")
    with open(paths["html"], "w", encoding="utf-8") as f:
        f.write(R.build_html(title, md_body, ref_entries, style_label))
    try:
        paths["docx"] = R.build_docx(os.path.join(out_dir, "manuscript_cited.docx"),
                                     blocks_final, ref_entries)
    except Exception as e:
        log["errors"].append(f"DOCX 生成失败：{e}")
        paths["docx"] = None
    if paths.get("docx"):
        try:
            paths["pdf"] = render_docx_pdf(paths["docx"])
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            log["errors"].append("Word 预览未生成：" + str(exc))
    step("render", files=[os.path.basename(p) for p in paths.values() if p])

    # ---- change log ------------------------------------------------------
    changes = []
    for i, p in enumerate(plan, 1):
        if p.get("status") == "inserted":
            changes.append({
                "id": f"C{i:03d}", "action": "insert_citation",
                "target": p["sentence_id"], "before": "无引用标记",
                "after": "".join(f"[{order.get(x['key'], '?')}]" for x in p["inserted"])
                         if system == "numeric" else "（作者，年）",
                "reason": f"论断句（强度 {p['claim_score']}，{p['need']}）需要来源支撑；"
                          f"匹配依据：{p['inserted'][0]['basis']}",
                "evidence": {"sentence": p.get("sentence"),
                             "refs": [x["key"] for x in p["inserted"]]},
            })
        elif p.get("status") == "merged_span":
            changes.append({"id": f"C{i:03d}", "action": "merge_span",
                            "target": p["sentence_id"],
                            "reason": p.get("note", "多句一引合并"),
                            "evidence": {"refs": [x["key"] for x in p.get("inserted", [])]}})
    for d in decisions:
        if d["decision"] == "merge":
            changes.append({"id": f"M{len(changes):03d}", "action": "merge_reference",
                            "target": f"{d['a']}+{d['b']}",
                            "before": f"{d['a_title']} ｜ {d['b_title']}",
                            "after": d["a_final"],
                            "reason": d["basis"], "evidence": {"confidence": d["confidence"]}})
    for x in renumber:
        if x["old_number"] != x["new_number"]:
            changes.append({"id": f"N{len(changes):03d}", "action": "renumber",
                            "target": x["key"],
                            "before": f"[{x['old_number']}]", "after": f"[{x['new_number']}]",
                            "reason": "按正文首次出现顺序重排", "evidence": x})
    for g in gaps:
        changes.append({"id": f"G{len(changes):03d}", "action": "flag_evidence_gap",
                        "target": g["sentence_id"], "after": "未插入引用",
                        "reason": g["reason"], "evidence": g})
    for i in norm_issues[:80]:
        changes.append({"id": f"W{len(changes):03d}", "action": "marker_warning",
                        "target": i.get("raw", ""), "reason": i.get("type", ""),
                        "evidence": i})
    step("change_log", records=len(changes))

    sources = []
    if ms_text.strip():
        source = {"role": "manuscript", "field": ms_key}
        if ms_src.startswith("path:"):
            path = Path(base_dir, ms_src[5:])
            source.update(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        else:
            source["sha256"] = hashlib.sha256(ms_text.encode("utf8")).hexdigest()
        sources.append(source)
    if lib_pre:
        source = {"role": "reference_library", "field": lib_key, "records": len(lib_pre)}
        path = Path(base_dir, lib_raw) if isinstance(lib_raw, str) and "\n" not in lib_raw and len(lib_raw) < 500 else None
        if path is not None and path.is_file():
            source.update(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        else:
            content = json.dumps(lib_raw if lib_raw is not None else parsed_entries,
                                 ensure_ascii=False, sort_keys=True)
            source["sha256"] = hashlib.sha256(content.encode("utf8")).hexdigest()
        sources.append(source)
    status = ("failed" if not ms_text.strip() else
              "partial" if log["errors"] or gaps or norm_issues or not ver["passed"] else "complete")
    status_reason = (
        "已生成定稿及同步文献表" if status == "complete" else
        "；".join(log["errors"][:3]) or "引用、证据或编号存在待核事项"
    )

    # ---- result.json -----------------------------------------------------
    for r in lib:
        r.pop("raw", None) if not r.get("raw") else None
    canonical = {
        "case_id": case_id,
        "status": status,
        "status_reason": status_reason,
        "sources": sources,
        "change_records": changes,
        "inputs": {"manuscript": ms_src, "manuscript_key": ms_key, "library_key": lib_key,
                   "library_source": lib_meta.get("source"),
                   "library_count_raw": lib_before, "task_chars": len(task)},
        "requirements": req,
        "manuscript": {"path": paths["manuscript"], "docx": paths.get("docx"),
                       "body_path": paths["manuscript_body"],
                       "chars": len(md_full), "title": title},
        "references": {"style": C.STYLES[style]["label"], "system": system,
                       "path": paths["references"], "count": len(ref_entries),
                       "entries": ref_entries, "bibtex": paths["bibtex"],
                       "ris": paths["ris"]},
        "citation_plan": plan,
        "dedup": {"before": lib_before, "after": len(lib),
                  "merged_pairs": len(merged_groups),
                  "review_pairs": len(review_pairs),
                  "decisions": decisions,
                  "merged_detail": [r["merge"] for r in lib if r.get("merge")]},
        "verification": ver,
        "numbering": {"order": order, "map": renumber},
        "change_log": changes,
        "uncertainty": [{"type": "run_issue", "detail": e} for e in log["errors"]] + norm_issues + gaps + [{"type": "assumption", **a} for a in log["assumptions"]] +
                       [c for c in ver["checks"] if c["level"] in ("warn", "error")][:40],
        "artifacts": {k: v for k, v in paths.items() if v},
        "summary": _summary_text(lib, ref_entries, plan, gaps, ver, decisions),
    }
    overrides = {}
    if fields_path:
        try:
            overrides = read_case(fields_path)
        except (OSError, ValueError) as exc:
            if canonical["status"] == "complete":
                canonical["status"] = "partial"
            canonical["status_reason"] = "案例专有字段文件无法读取"
            canonical["uncertainty"].append({"type": "field_values_unreadable", "detail": str(exc)})
    echo, unmapped = R.map_contract(contract, canonical, overrides)
    if unmapped and canonical["status"] == "complete":
        canonical["status"] = "partial"
        canonical["status_reason"] = "部分案例专有字段仍需根据材料补充"
        echo, unmapped = R.map_contract(contract, canonical, overrides)
    canonical["output_contract_fields"] = list(echo.keys())
    canonical["contract_echo"] = echo
    canonical["contract_unmapped"] = unmapped
    if unmapped:
        canonical["uncertainty"].append({
            "type": "contract_field_unmapped", "fields": unmapped,
            "note": "契约字段缺少符合类型的已核实值"})

    # Internal diagnostics use the canonical schema until the result is ready.
    for field, value in echo.items():
        if value is not None or field not in canonical:
            canonical[field] = value
    save_result(out_dir, canonical)
    with open(os.path.join(out_dir, "citation_plan.json"), "w", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=2)
    with open(os.path.join(out_dir, "dedup_report.md"), "w", encoding="utf-8") as f:
        f.write(_dedup_md(decisions, lib, lib_before))
    with open(os.path.join(out_dir, "verification.md"), "w", encoding="utf-8") as f:
        f.write(_verify_md(ver))
    with open(os.path.join(out_dir, "change_log.md"), "w", encoding="utf-8") as f:
        f.write(_changes_md(changes))
    log["elapsed_s"] = round(time.time() - t0, 2)
    log["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    with open(os.path.join(out_dir, "run_log.json"), "w", encoding="utf-8") as f:
        json.dump(log, f, ensure_ascii=False, indent=2)
    return canonical, log


def _summary_text(lib, ref_entries, plan, gaps, ver, decisions):
    ins = [p for p in plan if p.get("status") == "inserted"]
    return (f"正文新增引用 {len(ins)} 处；参考文献 {len(ref_entries)} 条；"
            f"去重合并 {sum(1 for d in decisions if d['decision']=='merge')} 组；"
            f"存疑/待核 {ver['counts'].get('warn', 0)} 条，错误 {ver['counts'].get('error', 0)} 条；"
            f"缺证据句 {len(gaps)} 处。编号连续性：{'通过' if ver.get('numbering_continuous') else '需检查'}。")


def _dedup_md(decisions, lib, before):
    out = ["# 文献去重与条目归并报告", "",
           f"- 处理前条目数：{before}",
           f"- 处理后条目数：{len(lib)}",
           f"- 合并组数：{sum(1 for d in decisions if d['decision'] == 'merge')}", ""]
    merges = [d for d in decisions if d["decision"] == "merge"]
    if merges:
        out += ["## 已合并", "", "| 原始条目 A | 原始条目 B | 合并后条目 | 判据 | 置信度 |", "|-|-|-|-|-|"]
        for d in merges:
            out.append(f"| {d['a']} | {d['b']} | {d['a_final']} | {d['basis']} | {d['confidence']} |")
        out.append("")
    keeps = [d for d in decisions if d["decision"] == "keep_separate"]
    if keeps:
        out += ["## 判为不同文献（防误合并）", "", "| A | B | 不合并理由 |", "|-|-|-|"]
        for d in keeps:
            out.append(f"| {d['a_title'][:40]} | {d['b_title'][:40]} | {d['basis']} |")
        out.append("")
    conflicts = [c for r in lib for c in ((r.get("merge") or {}).get("conflicts") or [])]
    if conflicts:
        out += ["## 字段冲突（保留值 / 弃用值）", "", "| 字段 | 保留 | 弃用 |", "|-|-|-|"]
        for c in conflicts:
            out.append(f"| {c['field']} | {c['kept']} | {c['discarded']} |")
        out.append("")
    return "\n".join(out)


def _verify_md(ver):
    out = ["# 来源核验与一致性检查", "",
           f"- 错误：{ver['counts'].get('error', 0)}　警告：{ver['counts'].get('warn', 0)}"
           f"　提示：{ver['counts'].get('info', 0)}",
           f"- 结论：{'通过' if ver['passed'] else '存在需人工确认的问题'}", ""]
    groups = {}
    for c in ver["checks"]:
        groups.setdefault(c["level"], []).append(c)
    for lv, label in (("error", "错误"), ("warn", "警告"), ("info", "提示")):
        if lv in groups:
            out += [f"## {label}", "", "| 检查项 | 对象 | 说明 |", "|-|-|-|"]
            for c in groups[lv]:
                out.append(f"| {c['check']} | {c['target']} | {c['message'][:120]} |")
            out.append("")
    out += ["## 说明", "", ver.get("note", ""), ""]
    return "\n".join(out)


def _changes_md(changes):
    out = ["# 改动记录", "", "| 编号 | 动作 | 对象 | 前 | 后 | 依据 |", "|-|-|-|-|-|-|"]
    for c in changes:
        out.append(f"| {c['id']} | {c['action']} | {c['target']} | "
                   f"{str(c.get('before',''))[:40]} | {str(c.get('after',''))[:40]} | "
                   f"{str(c.get('reason',''))[:90]} |")
    return "\n".join(out)


# --------------------------------------------------------------------------
# inspect
# --------------------------------------------------------------------------

def inspect(input_path):
    case = read_case(input_path)
    base = os.path.dirname(os.path.abspath(input_path))
    ms, mkey, msrc = resolve_manuscript(case, base)
    lib_raw, lkey = resolve_library(case, base)
    lib, meta = C.load_library(lib_raw, base) if lib_raw is not None else ([], {})
    blocks = D.parse_blocks(ms or "", D._guess_fmt_from_text(ms or ""))
    body, refb = D.split_ref_section(blocks)
    n_markers = sum(len(D.find_markers(b["text"])) for b in body)
    task = read_task(case, base, input_path)
    req = detect_requirements(task, case)
    out = {
        "case_id": case.get("case_id") or case.get("id"),
        "top_level_keys": list(case.keys()),
        "manuscript": {"source": msrc, "key": mkey, "chars": len(ms or ""),
                       "blocks": len(blocks), "body_blocks": len(body),
                       "ref_section_blocks": len(refb),
                       "existing_markers": n_markers},
        "library": {"key": lkey, "source": meta.get("source"), "count": len(lib),
                    "types": _counts(r.get("type") for r in lib),
                    "langs": _counts(r.get("lang") for r in lib),
                    "with_doi": sum(1 for r in lib if r.get("doi"))},
        "requirements": req,
        "output_contract": _first(case, CONTRACT_KEYS)[0],
        "suggested_command": f'python {os.path.join(HERE, "citekit.py")} run '
                             f'--input {input_path} --out /app/output --style {req["style"] or "gb7714"}',
    }
    return out


def _counts(it):
    d = {}
    for x in it:
        d[str(x)] = d.get(str(x), 0) + 1
    return dict(sorted(d.items(), key=lambda kv: -kv[1]))


# --------------------------------------------------------------------------
# self test
# --------------------------------------------------------------------------

def selftest(work=None):
    """Run the bundled demo case end-to-end and assert the invariants that
    matter: numbering continuity, no leaked placeholders, dedup effective,
    contract fields filled, artifacts written."""
    import tempfile
    work = work or tempfile.mkdtemp(prefix="citekit_selftest_")
    demo = os.path.normpath(os.path.join(HERE, "..", "examples", "demo-case", "case.json"))
    if os.path.isfile(demo):
        inp = demo
    else:
        case = {
            "case_id": "selftest-inline",
            "task": "按 GB/T 7714-2015 顺序编码制插入引用，去重并重排编号。",
            "manuscript": ("# 城市轨道交通客流韧性研究\n\n"
                           "已有研究表明，网络拓扑结构会显著影响客流的传播范围。\n\n"
                           "在2020年至2023年间，全网日均客运量下降了约34%。\n\n"
                           "## 参考文献\n\n"
                           "[1] 李明. 城市轨道交通网络韧性测度方法[J]. 交通运输工程学报, 2021, 21(3): 45-56.\n\n"
                           "[2] Liu Y. Resilience of metro networks[J]. TRA, 2022, 158: 210-228. "
                           "DOI: 10.1016/j.tra.2022.01.007.\n"),
            "output_contract": {"manuscript_path": "定稿", "status": "状态"},
        }
        os.makedirs(work, exist_ok=True)
        inp = os.path.join(work, "case.json")
        with open(inp, "w", encoding="utf-8") as f:
            json.dump(case, f, ensure_ascii=False, indent=2)

    out = os.path.join(work, "out")
    res, log = run_pipeline(inp, out, style="gb7714", system="numeric",
                            min_score=0.14, claim_min=0.24)

    fails = []
    md_path = os.path.join(out, "manuscript_cited.md")
    txt = open(md_path, encoding="utf-8").read() if os.path.isfile(md_path) else ""
    if not res["numbering"]["order"]:
        fails.append("未产生任何正文引用")
    if not res["verification"]["numbering_continuous"]:
        fails.append("编号不连续")
    if res["dedup"]["after"] >= res["dedup"]["before"]:
        fails.append("去重未生效")
    if "[?]" in txt:
        fails.append("存在未解析引用标记")
    if "{{C:" in txt:
        fails.append("占位符泄漏到成品")
    for fn in ("result.json", "manuscript_cited.docx", "preview.html",
               "references.md", "references.bib", "dedup_report.md",
               "verification.md", "change_log.md"):
        if not os.path.isfile(os.path.join(out, fn)):
            fails.append(f"缺少产物 {fn}")
    nums = sorted(res["numbering"]["order"].values())
    if nums and nums != list(range(1, len(nums) + 1)):
        fails.append(f"编号非 1..n 连续：{nums}")
    body = txt.split("## 参考文献")[0]
    for m in re.finditer(r"\[(\d+(?:[,，\-]\d+)*)\]", body):
        for part in m.group(1).replace("，", ",").split(","):
            if "-" in part:
                a, b = part.split("-")[0], part.split("-")[-1]
                if not (a.isdigit() and b.isdigit()):
                    fails.append(f"正文标记异常：{m.group(0)}")
            elif not part.isdigit():
                fails.append(f"正文标记异常：{m.group(0)}")
    rj = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    for f in (res.get("output_contract_fields") or []):
        if f not in rj.get("contract_echo", {}):
            fails.append(f"契约字段未回填：{f}")
    if rj.get("contract_unmapped"):
        fails.append(f"契约字段未映射：{rj['contract_unmapped']}")
    # re-run must be idempotent
    res2, _ = run_pipeline(inp, os.path.join(work, "out2"), style="gb7714",
                           system="numeric", min_score=0.14, claim_min=0.24)
    if res2["numbering"]["order"] != res["numbering"]["order"]:
        fails.append("重复运行结果不一致（非确定性）")
    return {"ok": not fails, "failures": fails, "out_dir": out,
            "case": os.path.basename(os.path.dirname(inp)),
            "summary": res.get("summary"),
            "steps": [s["step"] for s in log["steps"]]}


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description="citekit — 参考文献与引用管理")
    sub = ap.add_subparsers(dest="cmd")

    p1 = sub.add_parser("run", help="完整流水线")
    p1.add_argument("--input", required=True)
    p1.add_argument("--out", default="/app/output")
    p1.add_argument("--style", default=None)
    p1.add_argument("--system", default=None, choices=[None, "numeric", "author-year"])
    p1.add_argument("--min-score", type=float, default=0.17)
    p1.add_argument("--claim-min", type=float, default=0.24)
    p1.add_argument("--no-merge-span", action="store_true")
    p1.add_argument("--max-per-sentence", type=int, default=2)
    p1.add_argument("--online", action="store_true")
    p1.add_argument("--quiet", action="store_true")
    p1.add_argument("--fields", help="Verified case-specific field values as a JSON object")

    p2 = sub.add_parser("inspect", help="检查输入结构")
    p2.add_argument("--input", required=True)

    p3 = sub.add_parser("format", help="仅转换文献格式")
    p3.add_argument("--input", required=True)
    p3.add_argument("--style", default="gb7714")
    p3.add_argument("--fmt", default=None, help="bibtex|ris|endnote")
    p3.add_argument("--out", default=None)

    p4 = sub.add_parser("selftest", help="内置自测")
    p4.add_argument("--work", default=None)

    a = ap.parse_args(argv)
    if a.cmd == "inspect":
        print(json.dumps(inspect(a.input), ensure_ascii=False, indent=2))
        return 0
    if a.cmd == "format":
        base = os.path.dirname(os.path.abspath(a.input))
        case = read_case(a.input)
        lib_raw, _ = resolve_library(case, base)
        lib, meta = C.load_library(lib_raw, base)
        lib, km, _ = R.dedup(lib)
        R.rekey(lib)
        txt = C.export_list(lib, a.fmt) if a.fmt else "\n\n".join(
            C.format_reference(r, a.style, i + 1) for i, r in enumerate(lib))
        if a.out:
            open(a.out, "w", encoding="utf-8").write(txt + "\n")
        else:
            print(txt)
        return 0
    if a.cmd == "selftest":
        r = selftest(a.work)
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r["ok"] else 1
    if a.cmd == "run":
        try:
            res, log = run_pipeline(a.input, a.out, a.style, a.system, a.min_score,
                                    a.claim_min, not a.no_merge_span,
                                    a.max_per_sentence, a.online, fields_path=a.fields)
            if not a.quiet:
                brief = {k: res[k] for k in ("case_id", "status", "summary")}
                brief["artifacts"] = res["artifacts"]
                brief["contract_unmapped"] = res.get("contract_unmapped")
                print(json.dumps(brief, ensure_ascii=False, indent=2))
            return 0 if res["status"] in ("complete", "partial") else 2
        except Exception as e:
            err = {"status": "failed", "error": f"{type(e).__name__}: {e}",
                   "trace": traceback.format_exc()[-2000:]}
            try:
                path = Path(a.out) / "result.json"
                result = read_case(path) if path.is_file() else {}
                result.setdefault("case_id", Path(a.input).stem)
                if "run_error" not in result and result.get("uncertainty") == [
                    {"type": "in_progress", "detail": "引用材料整理与核验尚未完成"}
                ]:
                    result["status"] = "failed"
                result.setdefault("status", "failed")
                result["run_error"] = err["error"]
                save_result(a.out, result)
            except (OSError, ValueError, TypeError):
                pass
            print(json.dumps(err, ensure_ascii=False, indent=2))
            return 2
    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
