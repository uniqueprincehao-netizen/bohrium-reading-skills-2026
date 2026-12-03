#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""prepare.py -- 第一阶段：把 /input 的原始材料变成可阅读、可引用的结构化底稿。

用法::

    python scripts/prepare.py --input /input --work /app/work [--budget 24000]

产物（全部落在 --work）::

    doc.json        块-行模型（保留页码/坐标，供复核与重切）
    sections.json   章节树 + 图表题注 + 被丢弃的页眉页脚
    units.jsonl     句子单元（唯一可引用的锚点来源）
    brief.md        给模型阅读的紧凑底稿（ID|页码|句子）
    figures.json    图表清单（label/page/caption）
    index.json      运行状态、统计、告警

这一阶段不写结论、不做摘要，只负责「读得准、切得对、指得回」。
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pdfx  # noqa: E402
import sect as sectmod  # noqa: E402
import sent  # noqa: E402

SUFFIX = (".pdf", ".docx", ".doc", ".txt", ".md", ".markdown")


def discover(input_dir):
    """按大小排序候选材料；跳过任务说明与案例配置本身。"""
    found = []
    for root, _, files in os.walk(input_dir):
        for fn in files:
            low = fn.lower()
            if low in ("task.md", "case.json", "readme.md"):
                continue
            if low.endswith(SUFFIX):
                p = os.path.join(root, fn)
                try:
                    found.append({"path": p, "bytes": os.path.getsize(p), "name": fn})
                except OSError:
                    pass
    found.sort(key=lambda x: -x["bytes"])
    return found


def load_case(input_dir):
    for name in ("case.json", "case.JSON"):
        p = os.path.join(input_dir, name)
        if os.path.exists(p):
            try:
                with open(p, encoding="utf-8-sig") as f:
                    case = json.load(f)
                return (case if isinstance(case, dict) else {}), p
            except Exception:
                return {}, p
    return {}, None


def task_text(input_dir):
    p = os.path.join(input_dir, "task.md")
    if os.path.exists(p):
        return open(p, encoding="utf-8", errors="replace").read()
    return ""


def dump(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def declared_primary(case, input_dir, candidates):
    """Use an exact declared path before considering inferred file roles."""
    root = Path(input_dir).resolve()
    by_path = {Path(c["path"]).resolve(): c for c in candidates}
    priorities = {}
    explicit_fields = {"paper", "paper_path", "primary", "primary_file", "primary_document",
                       "manuscript", "document", "document_path", "source_file"}
    path_fields = ("path", "local_path", "file", "filename")
    def visit(value, priority):
        if isinstance(value, str) and value.strip() and "\n" not in value:
            path = (root / value).resolve()
            if path in by_path:
                priorities[path] = max(priority, priorities.get(path, 0))
        elif isinstance(value, list):
            for item in value:
                visit(item, priority)
        elif isinstance(value, dict):
            role = str(value.get("role") or value.get("type") or "").casefold().replace("-", "_")
            if role in {"supplement", "supplementary", "appendix", "attachment", "notes"}:
                priority = 0
            elif role in {"primary", "main", "paper", "article", "manuscript", "main_paper"}:
                priority = 3
            for key in path_fields:
                if key in value:
                    visit(value[key], priority)
            for key, item in value.items():
                if key in explicit_fields:
                    visit(item, 3)
                elif key not in path_fields and isinstance(item, (list, dict)):
                    visit(item, priority)
    for field in explicit_fields:
        visit(case.get(field), 3)
    for field in (*path_fields, "materials", "files", "sources", "inputs", "input"):
        visit(case.get(field), 1)
    if not priorities or max(priorities.values()) == 0:
        return None
    best = max(priorities.values())
    return next(c for path, c in by_path.items() if priorities.get(path) == best)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--budget", type=int, default=24000)
    ap.add_argument("--per-section", type=int, default=14)
    ap.add_argument("--file", default="", help="显式指定主文档")
    args = ap.parse_args()

    t0 = time.time()
    os.makedirs(args.work, exist_ok=True)
    case, case_path = load_case(args.input)
    task = task_text(args.input)
    cands = discover(args.input)

    warnings = []
    primary = None
    if args.file:
        primary = {"path": args.file, "name": os.path.basename(args.file), "bytes": 0}
    elif cands:
        primary = declared_primary(case, args.input, cands) or cands[0]
    if not primary:
        dump(os.path.join(args.work, "index.json"),
             {"status": "blocked", "reason": "no_input_file", "input": args.input,
              "files": [c["name"] for c in cands]})
        print("BLOCKED: 在输入目录未找到 PDF/DOCX/TXT 材料")
        return 2

    doc, err = pdfx.extract(primary["path"])
    if err:
        dump(os.path.join(args.work, "index.json"),
             {"status": "blocked", "reason": err, "path": primary["path"]})
        print("BLOCKED:", err)
        return 2

    warnings.extend(doc["warnings"])
    s = sectmod.build(doc)
    warnings.extend(s["warnings"])
    units, paras, _ = sent.build_units(doc, s)
    # 笔记与底稿必须同源：把句子内容的指纹写进 index 与 brief，assemble 时比对
    run_hash = hashlib.sha256("".join(u["text"] for u in units).encode("utf-8")).hexdigest()[:12]
    brief, dstats = sent.digest(doc, s, units, budget=args.budget, per_section=args.per_section,
                                run_hash=run_hash)
    if dstats["truncated"]:
        warnings.append("digest_truncated: 底稿超出预算，部分低分句未展开；可用 --per-section 调整")

    if doc["pages"] <= 1 and doc["kind"] == "pdf":
        warnings.append("single_page: 单页材料，章节结构可能只是分块而非论文结构")
    if s["structure"] == "estimated":
        warnings.append("structure_estimated: 章节为估计切分，笔记中必须标注该不确定性")
    if doc["language"] == "unknown":
        warnings.append("language_unknown: 语种未识别，术语处理可能不准")

    dump(os.path.join(args.work, "doc.json"),
         {k: v for k, v in doc.items() if k != "page"} | {"page": doc["page"]})
    dump(os.path.join(args.work, "sections.json"),
         {k: v for k, v in s.items() if k != "lines"} | {"lines": s["lines"]})
    with open(os.path.join(args.work, "units.jsonl"), "w", encoding="utf-8") as f:
        for u in units:
            f.write(json.dumps(u, ensure_ascii=False) + "\n")
    dump(os.path.join(args.work, "figures.json"), s["captions"])
    open(os.path.join(args.work, "brief.md"), "w", encoding="utf-8").write(brief)

    index = {
        "status": "ok",
        "primary": primary,
        "case_file": case_path,
        "case_keys": sorted(case.keys()) if isinstance(case, dict) else [],
        "task_chars": len(task),
        "kind": doc["kind"],
        "backend": doc["backend"],
        "pages": doc["pages"],
        "language": doc["language"],
        "chars": doc["chars"],
        "title": s["title"],
        "structure": s["structure"],
        "body_size": s["body_size"],
        "sections": [{"id": s["sections"][i]["id"], "title": s["sections"][i]["title"],
                      "role": s["sections"][i]["role"], "pages": [s["sections"][i]["page_start"],
                                                                  s["sections"][i]["page_end"]],
                      "units": sum(1 for u in units if u["section"] == s["sections"][i]["id"])}
                     for i in s["level1"]],
        "run": run_hash,
        "units": len(units),
        "paragraphs": len(paras),
        "figures": len(s["captions"]),
        "digest": dstats,
        "scanned_pages": doc["scanned_pages"],
        "warnings": warnings,
        "seconds": round(time.time() - t0, 2),
        "input_candidates": [c["name"] for c in cands],
    }
    dump(os.path.join(args.work, "index.json"), index)

    print(json.dumps({"status": "ok", "pages": doc["pages"], "units": len(units),
                      "sections": len(s["level1"]), "digest_chars": dstats["chars"],
                      "warnings": warnings, "seconds": index["seconds"]},
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
