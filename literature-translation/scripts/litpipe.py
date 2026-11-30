#!/usr/bin/env python3
"""litpipe.py -- 文献翻译流水线的唯一入口（确定性步骤，不调用模型）。

子命令
  prep      抽取 + 清洗 + 分段，产出带页码锚点的段落单元
  ocr       无文本层时逐页渲染并 OCR，产出可回灌的转写稿
  terms     候选术语抽取 + 核心词表命中，生成待译术语清单
  lock      写入/确认术语表（锁定后由核验器强制执行）
  batch     生成逐批翻译任务（含上下文与术语子表）
  ingest    回收一批译文，做结构校验后合并
  check     术语/数字/公式/引用/否定/覆盖六类核验
  fix       术语异译回填（默认 dry-run，--apply 才写入并留痕）
  assemble  生成双语对照稿、术语表、质检报告与 result.json
  contract  解析 output_contract，给出字段映射与缺口
  selftest  自检：合成材料跑通全链路并断言核验器有效

所有中间状态都在 <work> 下，交付物都在 <output> 下。
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import tempfile
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import checks  # noqa: E402
import extract  # noqa: E402

SKILL_DIR = HERE.parent
VERSION = "1.0.0"
UNIT_KINDS = ("heading", "body", "caption", "table", "table_like", "formula")
CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# --------------------------------------------------------------------------- #
# 基础 IO
# --------------------------------------------------------------------------- #
def jload(path, default=None):
    p = Path(path)
    if not p.exists():
        return default
    with open(p, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def jdump(path, obj):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=p.parent) as staging:
        staged = Path(staging) / p.name
        staged.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(staged, p)


def read_jsonl(path):
    p = Path(path)
    if not p.exists():
        return []
    out = []
    with open(p, "r", encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def write_jsonl(path, rows):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=p.parent) as staging:
        staged = Path(staging) / p.name
        with staged.open("w", encoding="utf-8") as f:
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        os.replace(staged, p)


def read_tsv(path):
    p = Path(path)
    if not p.exists():
        return []
    rows = []
    with open(p, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            if not row:
                continue
            if not any((v or "").strip() for v in row.values()):
                continue
            if (row.get("source") or "").strip().startswith("#"):
                continue
            rows.append({k: (v or "").strip() for k, v in row.items() if k})
    return rows


def write_tsv(path, rows, fields):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        for row in rows:
            w.writerow({k: row.get(k, "") for k in fields})


def log_event(work, event, **kw):
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event}
    rec.update(kw)
    path = Path(work) / "run_log.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def emit(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


# --------------------------------------------------------------------------- #
# 输入发现
# --------------------------------------------------------------------------- #
TEXT_EXTS = {".pdf", ".docx", ".docm", ".txt", ".md", ".text", ".html", ".htm",
             ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".csv", ".tsv"}


def _first(d, keys, default=None):
    for k in keys:
        v = d.get(k)
        if isinstance(v, (str, int, float)) and str(v).strip():
            return v
    return default


def parse_case(input_dir):
    input_dir = Path(input_dir)
    case_path = input_dir / "case.json"
    data = jload(case_path)
    if not isinstance(data, dict):
        raise ValueError("case.json must contain a JSON object")
    task_path = input_dir / "task.md"
    if not task_path.exists():
        task_path = input_dir / "TASK.md"
    task_text = ""
    if task_path.exists():
        task_text, _ = extract.read_text_file(task_path)
    task = _first(data, ["task", "instruction", "prompt", "query", "question"], "") or task_text
    if task_text.strip() and task_text.strip() != str(task).strip():
        task = f"{task}\n{task_text.strip()}"
    materials = (data.get("materials") or data.get("inputs") or data.get("files")
                 or data.get("documents") or data.get("attachments") or [])

    paths = []
    for item in materials if isinstance(materials, list) else [materials]:
        raw = None
        if isinstance(item, str):
            raw = item
        elif isinstance(item, dict):
            raw = _first(item, ["local_path", "path", "file", "filename", "uri", "name"])
        if raw:
            p = Path(raw)
            if not p.is_absolute():
                p = input_dir / raw
            paths.append(p)

    # 声明的材料名与实际文件经常对不上（改名、放在子目录、平台给绝对路径）。
    # 只要有一项能解析就按声明走；一项都解析不到时退化为扫描输入目录，
    # 否则整单会以 0 段结束，交付物全空。
    declared = list(paths)
    unresolved = [str(p) for p in declared if not p.exists()]
    if not any(p.exists() for p in declared):
        paths = []
        for p in sorted(input_dir.rglob("*")):
            if p.is_file() and p.suffix.lower() in TEXT_EXTS:
                if p.name.lower() in ("case.json", "task.md"):
                    continue
                paths.append(p)
    else:
        unresolved = []

    # 任务文本里点名的文件也纳入（去重、保序）
    seen = {str(p.resolve()) for p in paths if p.exists()}
    for m in re.finditer(r"[\w\-./\\]+\.(?:pdf|docx|txt|md|html?)", task_text, re.I):
        cand = input_dir / Path(m.group(0)).name
        if cand.exists() and str(cand.resolve()) not in seen:
            paths.append(cand)
            seen.add(str(cand.resolve()))

    dedup, keys = [], set()
    for p in paths:
        key = str(p.resolve()) if p.exists() else str(p)
        if key in keys:
            continue
        keys.add(key)
        dedup.append(p)

    contract = (data.get("output_contract") or data.get("output")
                or data.get("required_outputs") or data.get("result_contract")
                or data.get("output_schema"))
    case_id = _first(data, ["case_id", "id", "caseId", "case", "uid"], input_dir.name)
    return {
        "case_id": str(case_id),
        "task": task,
        "task_path": str(task_path) if task_path.exists() else None,
        "raw_case": data,
        "materials": dedup,
        "unresolved_declared": unresolved,
        "output_contract": contract,
    }


# --------------------------------------------------------------------------- #
# prep
# --------------------------------------------------------------------------- #
def cmd_prep(input_dir="/input", work="/app/work", output="/app/output",
             max_unit_chars=1200, text_override=None, quiet=False):
    work, output = Path(work), Path(output)
    (work / "batches").mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    try:
        info = parse_case(input_dir)
    except (OSError, ValueError) as exc:
        reason = f"读取 case.json 失败，修正输入后重新运行 prep：{exc}"
        jdump(output / "result.json", {"case_id": None, "status": "failed",
              "main_result": None, "sources": [], "uncertainty": [reason], "changes": []})
        raise SystemExit(reason) from None
    early = {"case_id": info["case_id"], "status": "partial", "main_result": None,
             "sources": [], "uncertainty": ["正在抽取材料，尚未完成翻译"], "changes": []}
    for field in parse_contract(info["output_contract"]):
        early.setdefault(field, None)
    jdump(output / "result.json", early)
    log_event(work, "prep.start", case_id=info["case_id"], materials=len(info["materials"]))

    overrides = {}
    entries = [text_override] if isinstance(text_override, (str, Path)) else text_override or []
    for entry in entries:
        match = re.fullmatch(r"(D[1-9][0-9]*)=(.+)", str(entry))
        if match:
            doc_id, filename = match.groups()
        elif len(info["materials"]) == 1:
            doc_id, filename = "D1", str(entry)
        else:
            raise SystemExit("多份材料请使用 --text-override D2=转写文件")
        if int(doc_id[1:]) > len(info["materials"]) or doc_id in overrides or not Path(filename).is_file():
            raise SystemExit(f"无效的材料或转写路径：{entry}")
        overrides[doc_id] = Path(filename)
    docs, all_units = [], []
    warnings = []
    for raw in info.get("unresolved_declared") or []:
        warnings.append({"kind": "material_name_mismatch", "path": raw,
                         "note": "case 声明的材料未找到，已改为扫描输入目录并纳入实际文件；请核对文件名"})
    for i, path in enumerate(info["materials"], start=1):
        doc_id = f"D{i}"
        if not path.exists():
            warnings.append({"kind": "missing_material", "path": str(path),
                             "note": "case 中列出但文件不存在，未纳入"})
            continue
        try:
            doc = extract.extract_document(path)
        except Exception as exc:  # noqa: BLE001
            warnings.append({"kind": "extract_failed", "path": str(path), "note": str(exc)})
            continue
        if doc_id in overrides:
            doc = extract.extract_txt(overrides[doc_id])
            doc.update({"path": str(path), "kind": path.suffix.lstrip("."),
                        "sha256": extract.sha256_file(path), "bytes": path.stat().st_size})
            doc["backend"] = "text-override"
            total = sum(len(l) for pg in doc["pages"] for b in pg["blocks"] for l in b["lines"])
            doc["text_layer"] = "ok" if total > 300 else "partial"
            doc["chars"] = total
            warnings.append({"kind": "text_override", "path": str(overrides[doc_id]),
                             "note": "使用人工/OCR 转写文本替代原始抽取"})
        doc = extract.clean_pages(doc)
        units, stats = extract.build_units(doc, doc_id, max_chars=max_unit_chars)
        image_pages = [pg["page"] for pg in doc["pages"]
                       if any(b.get("image") for b in pg["blocks"])
                       and not any(any(line.strip() for line in b.get("lines", [])) for b in pg["blocks"])]
        if units and image_pages:
            warnings.append({"kind": "image_only_pages", "path": str(path), "pages": image_pages,
                             "note": f"{doc_id} 页面 {image_pages} 只有图像，需要查看原页或补充转写。"})
            doc["text_layer"] = "partial"
        doc["doc_id"] = doc_id
        doc["stats"] = stats
        if not units:
            warnings.append({"kind": "unreadable_material", "path": str(path),
                             "note": f"{doc_id} 没有可读段落，请核对原件并提供带页码的转写。"})
        doc["unit_count"] = len(units)
        doc["image_count"] = sum(pg.get("image_count", 0) for pg in doc["pages"])
        docs.append(doc)
        all_units.extend(units)

    task_text = info["task"] or ""
    target_language = "en" if re.search(
        r"(?:译成|译为|翻译为|输出)(?:英文|英语)|中译英|(?:into|to|in)\s+English", task_text, re.I
    ) else "zh"

    for idx, u in enumerate(all_units, start=1):
        u["unit_id"] = f"U{idx:04d}"
        u["target_language"] = target_language
        if u.get("kind") == "reference":
            u["passthrough"] = True
            u["passthrough_reason"] = "参考文献条目按原文保留（编号与作者年份不动）"
        elif u.get("lang") == "zh" and target_language == "zh":
            u["passthrough"] = True
            u["passthrough_reason"] = "原文已是中文，保留原文"

    src_lang = Counter(u["lang"] for u in all_units if u.get("lang") in ("en", "zh", "mixed")).most_common(1)
    source_language = src_lang[0][0] if src_lang else "unknown"
    scope_hint = None
    m = re.search(r"(?:第\s*([0-9一二三四五六七八九十]+)\s*[节章])|(?:Section\s+(\d+(?:\.\d+)*))", task_text)
    if m:
        scope_hint = (m.group(1) or m.group(2))

    meta = {
        "skill_version": VERSION,
        "case_id": info["case_id"],
        "task": task_text[:8000],
        "task_path": info["task_path"],
        "output_contract": info["output_contract"],
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "input_dir": str(input_dir),
        "docs": [{"doc_id": d.get("doc_id"), "path": d.get("path"), "kind": d.get("kind"),
                  "backend": d.get("backend"), "text_layer": d.get("text_layer"),
                  "pages": len(d.get("pages") or []), "chars": d.get("chars"),
                  "sha256": d.get("sha256"), "bytes": d.get("bytes"),
                  "unit_count": d.get("unit_count"), "image_count": d.get("image_count"),
                  "stats": d.get("stats"), "layout": d.get("layout")} for d in docs],
        "units_total": len(all_units),
        "words_total": sum(u.get("words", 0) for u in all_units),
        "chars_total": sum(u.get("chars", 0) for u in all_units),
        "language": {"source": source_language, "target": target_language},
        "scope": {"pages": None, "sections": None, "units": None, "mode": "all"},
        "scope_hint": scope_hint,
        "warnings": warnings,
    }
    prior_meta = jload(work / "meta.json", {}) or {}
    old_rows = read_jsonl(work / "translations.jsonl")
    hashes = {u["unit_id"]: extract.sha256_text(u["source"]) for u in all_units}
    retained = [row for row in old_rows if prior_meta.get("case_id") == info["case_id"]
                and prior_meta.get("language") == meta["language"]
                and row.get("source_hash") and hashes.get(row.get("unit_id")) == row["source_hash"]]
    write_jsonl(work / "translations.jsonl", retained)
    jdump(work / "meta.json", meta)
    write_jsonl(work / "units.jsonl", all_units)
    jdump(work / "sources.json", {
        "case_id": info["case_id"],
        "inputs": [{"doc_id": d["doc_id"], "path": d["path"], "kind": d["kind"],
                    "sha256": d["sha256"], "pages": len(d["pages"]),
                    "text_layer": d["text_layer"], "backend": d["backend"]} for d in docs],
        "warnings": warnings,
    })

    # 分段预览：便于在翻译前检查阅读顺序与断段
    preview = []
    for u in all_units[:60]:
        head = u["source"][:150].replace("\n", " ")
        preview.append(f"- `{u['unit_id']}` {u['anchor']} [{u['kind']}] {head}")
    (work / "units.preview.md").write_text(
        f"# 分段预览（前 60 段，共 {len(all_units)} 段）\n\n" + "\n".join(preview) + "\n",
        encoding="utf-8")

    # 无文本层：给出可执行的接管路径，不假装翻译成功
    ocr_plan = []
    for d in meta["docs"]:
        if d.get("text_layer") in ("missing", "partial"):
            ocr_plan.append({
                "doc_id": d["doc_id"], "path": d["path"], "pages": d["pages"],
                "text_layer": d.get("text_layer"),
                "suggested": "按页渲染 200-300 dpi，用 OCR 工具或视觉逐页转写；"
                             "转写稿加 <!-- page N --> 分页标记后，用 "
                             "prep --text-override <转写稿> 重跑",
            })
    if ocr_plan:
        jdump(work / "ocr_plan.json", {"docs": ocr_plan})
        if not text_override:
            warnings.append({"kind": "text_layer_missing", "path": ocr_plan[0]["path"],
                             "note": "文本层缺失，需 OCR 或人工转写后再翻译"})

    blocked = len(all_units) == 0
    # 早期诚实交付：即使后续中断也有可核查的状态文件
    stub = {
        "case_id": info["case_id"], "status": "failed" if blocked else "partial",
        "note": ("未能取得可翻译文本：文本层缺失或材料不可解析" if blocked
                 else "仅完成抽取与分段，尚未翻译"),
        "next_action": (["按 work/ocr_plan.json 渲染并 OCR，再用 --text-override 重跑 prep"]
                        if blocked else ["terms -> batch -> ingest -> check -> assemble"]),
        "inputs": [{"path": d["path"], "kind": d["kind"], "pages": len(d["pages"]),
                    "text_layer": d["text_layer"], "sha256": d["sha256"]} for d in docs],
        "units_total": len(all_units), "units_translated": 0,
        "artifacts": [], "runtime": {"started_at": meta["started_at"]},
    }
    early.update(stub)
    early["sources"] = stub["inputs"]
    early["uncertainty"] = [stub["note"]]
    early["units_translated"] = len(retained)
    if retained:
        early["note"] = "已重新抽取原文，通过指纹校验的已有译段可继续使用"
        early["uncertainty"] = ["等待按当前范围装配并复核"]
    jdump(output / "result.json", early)
    log_event(work, "prep.done", units=len(all_units), docs=len(docs))
    if not quiet:
        emit({"ok": not blocked, "case_id": info["case_id"], "docs": len(docs),
              "blocked": blocked, "ocr_plan": [o["doc_id"] for o in ocr_plan],
              "units": len(all_units), "words": meta["words_total"],
              "chars": meta["chars_total"], "language": meta["language"],
              "text_layer": [d["text_layer"] for d in docs],
              "warnings": warnings, "scope_hint": scope_hint,
              "next": "terms"})
    return 0


def cmd_ocr(work="/app/work", dpi=220, lang="eng+chi_sim", pages=None):
    """把无文本层的 PDF 逐页渲染并 OCR，产出带 <!-- page N --> 的转写稿。

    tesseract 缺失时不静默失败：返回可用页图路径，交给视觉/人工转写。
    """
    work = Path(work)
    meta = jload(work / "meta.json")
    if not meta:
        raise SystemExit("缺少 meta.json，请先运行 prep")
    tesseract = shutil.which("tesseract")
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz  # pragma: no cover
        except ImportError:
            fitz = None

    out_dir = work / "ocr"
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for d in meta.get("docs", []):
        if d.get("text_layer") == "ok":
            continue
        path = Path(d["path"])
        if path.suffix.lower() != ".pdf" or fitz is None:
            results.append({"doc_id": d["doc_id"], "status": "manual",
                            "note": "非 PDF 或无渲染库，请人工转写"})
            continue
        doc = fitz.open(str(path))
        parts, images = [], []
        for i, page in enumerate(doc, start=1):
            if pages and i not in pages:
                continue
            pix = page.get_pixmap(dpi=dpi)
            png = out_dir / f"{d['doc_id']}_p{i}.png"
            pix.save(str(png))
            images.append(str(png))
            txt = ""
            if tesseract:
                r = subprocess.run([tesseract, str(png), "stdout", "-l", lang],
                                   capture_output=True, text=True, errors="replace")
                txt = r.stdout.strip()
            parts.append((i, txt, str(png)))
        doc.close()
        if tesseract and any(t for _, t, _ in parts):
            md = out_dir / f"{d['doc_id']}.md"
            body = []
            for i, txt, _ in parts:
                body.append(f"<!-- page {i} -->\n{txt or '⟦OCR 空白页⟧'}")
            md.write_text("\n\n".join(body) + "\n", encoding="utf-8")
            results.append({"doc_id": d["doc_id"], "status": "ocr", "text": str(md),
                            "pages": len(parts), "images": images[:3]})
        else:
            results.append({"doc_id": d["doc_id"], "status": "manual",
                            "pages": len(parts), "images": images,
                            "note": "未找到 tesseract：请按页图人工/视觉转写，"
                                    "保存为带 <!-- page N --> 的文本后用 prep --text-override 重跑"})
    jdump(work / "ocr_result.json", {"results": results, "dpi": dpi, "lang": lang})
    emit({"ok": any(r["status"] == "ocr" for r in results), "results": results})
    return 0


# --------------------------------------------------------------------------- #
# terms
# --------------------------------------------------------------------------- #
STOP = set("""a an the of in on at to for from by with without into onto over under
this that these those we our us they their it its is are was were be been being
has have had do does did not no nor than then thus therefore however moreover
furthermore also both each other such same more most less least very much many
some any all only just can could may might must should would will shall
study paper result results method methods approach model models data set sets
figure fig table eq equation section ref reference respectively using used use
show shows shown observed obtained found based due compared comparison
high low large small new novel different similar significant increase decrease
between among within during after before while where which who whom whose what
when how why here there we our they them their""".split())

SUFFIX = ("tion", "sion", "ment", "ity", "ness", "ance", "ence", "ism", "ist",
          "ics", "ous", "ive", "ic", "al", "ary", "ure", "ate", "sis", "ing", "ed")


def _nounish(w):
    lw = w.lower()
    return len(lw) >= 5 and (lw.endswith(SUFFIX) or lw.endswith("s") and len(lw) > 5)


def extract_candidates(units, limit=120):
    text = " ".join(u["source"] for u in units if u.get("kind") in UNIT_KINDS)
    first_unit = {}
    for u in units:
        if u.get("kind") not in UNIT_KINDS:
            continue
        for m in re.finditer(r"[A-Za-z][A-Za-z'\-]*", u["source"]):
            w = m.group(0)
            first_unit.setdefault(w.lower(), u["unit_id"])

    acronyms = {}
    for m in re.finditer(r"([A-Z][A-Za-z\-]+(?:\s+(?:of|and|for|in|the)?\s*[A-Z][A-Za-z\-]+){0,5})\s*\(([A-Z]{2,8})s?\)", text):
        full, abbr = m.group(1).strip(), m.group(2)
        if len(full.split()) >= 1 and abbr.lower() not in STOP:
            acronyms[full.lower()] = {"source": full, "abbr": abbr}

    tokens = re.findall(r"[A-Za-z][A-Za-z'\-]*", text)
    grams = Counter()
    for n in (1, 2, 3, 4):
        for i in range(len(tokens) - n + 1):
            parts = tokens[i:i + n]
            if any(p.lower() in STOP for p in parts):
                continue
            if n == 1 and not _nounish(parts[0]):
                continue
            phrase = " ".join(parts)
            if len(phrase) < 5 or len(phrase) > 60:
                continue
            grams[phrase.lower()] += 1

    rows = []
    for phrase, freq in grams.items():
        if freq < 2:
            continue
        words = phrase.split()
        if all(w in STOP for w in words):
            continue
        score = freq * (1 + 0.35 * (len(words) - 1)) * (1 + 0.02 * min(30, len(phrase)))
        if phrase in acronyms:
            score *= 2.2
        rows.append({"source": acronyms.get(phrase, {}).get("source", phrase),
                     "freq": freq, "score": round(score, 2),
                     "abbr": acronyms.get(phrase, {}).get("abbr", ""),
                     "first_unit": first_unit.get(words[0], "")})
    rows.sort(key=lambda r: (-r["score"], r["source"]))
    # 去掉被更长短语完全包含且频次相同的碎词
    kept, seen = [], set()
    for r in rows:
        key = r["source"].lower()
        if key in seen:
            continue
        if any(key != k and key in k and r["freq"] <= 1.2 * next(
                (x["freq"] for x in rows if x["source"].lower() == k), 0) for k in seen):
            continue
        seen.add(key)
        kept.append(r)
        if len(kept) >= limit:
            break
    return kept


def load_core(path):
    rows = read_tsv(path)
    out = []
    for r in rows:
        if not r.get("source") or not r.get("target"):
            continue
        out.append({"source": r["source"].strip(), "target": r["target"].strip(),
                    "abbr": (r.get("abbr") or "").strip(),
                    "domain": (r.get("domain") or "").strip(),
                    "confidence": (r.get("confidence") or "high").strip(),
                    "note": (r.get("note") or "").strip()})
    return out


def cmd_terms(work="/app/work", top=80, core=None):
    work = Path(work)
    meta = jload(work / "meta.json")
    if not meta:
        raise SystemExit("缺少 meta.json，请先运行 prep")
    units = read_jsonl(work / "units.jsonl")
    scope = meta.get("scope") or {}
    units = [u for u in units if in_scope(u, scope)]

    core_path = Path(core) if core else SKILL_DIR / "resources" / "glossary_core.txt"
    core_rows = load_core(core_path) if core_path.exists() else []
    core_map = {r["source"].lower(): r for r in core_rows}

    cands = extract_candidates(units, limit=max(120, top))

    # 核心词表里出现过的术语，即使频次低也必须进候选（低频关键术语最容易被漏掉）
    text_all = " ".join(u["source"] for u in units if u.get("kind") in UNIT_KINDS)
    have = {_norm_term_key(c["source"]) for c in cands}
    extra = []
    for key, hit in core_map.items():
        if key in have:
            continue
        n = len(re.findall(rf"(?<![A-Za-z0-9]){re.escape(hit['source'])}(?:s|es|ed|ing)?(?![A-Za-z0-9])",
                           text_all, re.I))
        if n < 1:
            continue
        first = next((u["unit_id"] for u in units
                      if re.search(rf"(?<![A-Za-z0-9]){re.escape(hit['source'])}", u["source"], re.I)),
                     "")
        extra.append({"source": hit["source"], "freq": n, "score": 5 + 3 * n,
                      "abbr": hit.get("abbr", ""), "first_unit": first})
    extra.sort(key=lambda r: (-r["score"], r["source"]))
    cands.extend(extra[:20])

    matched, todo = [], []
    for c in cands:
        hit = core_map.get(c["source"].lower())
        if not hit:
            # 允许词形差：复数/大小写
            base = c["source"].lower().rstrip("s")
            hit = core_map.get(base)
        row = dict(c)
        if hit:
            row["seed_target"] = hit["target"]
            row["seed_domain"] = hit["domain"]
            row["seed_confidence"] = hit.get("confidence", "high")
            row["abbr"] = row["abbr"] or hit["abbr"]
            row["status"] = "seed"
            matched.append(row)
        else:
            row["seed_target"] = ""
            row["seed_domain"] = ""
            row["status"] = "todo"
            todo.append(row)

    write_tsv(work / "terms.candidates.tsv", matched + todo,
              ["source", "freq", "score", "abbr", "first_unit", "seed_target",
               "seed_domain", "seed_confidence", "status"])
    write_tsv(work / "terms.todo.tsv", todo[:top],
              ["source", "freq", "score", "abbr", "first_unit"])

    # 给术语翻译提供最小语境：标题 + 摘要开头
    head = [u["source"] for u in units if u.get("kind") == "heading"][:12]
    body = [u["source"] for u in units if u.get("kind") == "body"][:4]
    ctx = "# 术语判定语境\n\n## 结构线索（标题序列）\n\n" + "\n".join(f"- {h}" for h in head)
    ctx += "\n\n## 开头段落\n\n" + "\n\n".join(b[:600] for b in body)
    (work / "terms.context.md").write_text(ctx + "\n", encoding="utf-8")

    jdump(work / "terms.stats.json", {
        "candidates": len(cands), "seeded": len(matched), "todo": len(todo),
        "core_glossary": str(core_path), "core_terms": len(core_rows)})
    log_event(work, "terms.done", candidates=len(cands), seeded=len(matched), todo=len(todo))
    emit({"ok": True, "candidates": len(cands), "seeded": len(matched),
          "todo": len(todo), "files": ["terms.candidates.tsv", "terms.todo.tsv",
                                       "terms.context.md"]})
    return 0


# --------------------------------------------------------------------------- #
# lock
# --------------------------------------------------------------------------- #
def _norm_term_key(s):
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def cmd_lock(work="/app/work", output="/app/output", glossary=None, accept_seeds=False,
             overrides=None, accept_all_seeds=False):
    work, output = Path(work), Path(output)
    units = read_jsonl(work / "units.jsonl")
    cands = read_tsv(work / "terms.candidates.tsv")
    by_key = {_norm_term_key(c["source"]): c for c in cands}
    locked = []
    changes = []

    if glossary:
        extra = read_tsv(glossary)
        if not extra:
            # 允许直接给 JSON 数组
            data = jload(glossary, default=None)
            if isinstance(data, list):
                extra = [{"source": d.get("source") or d.get("en") or "",
                          "target": d.get("target") or d.get("zh") or "",
                          "abbr": d.get("abbr", ""), "note": d.get("note", "")}
                         for d in data if isinstance(d, dict)]
        for row in extra:
            src = (row.get("source") or "").strip()
            tgt = (row.get("target") or "").strip()
            if not src or not tgt:
                continue
            base = by_key.get(_norm_term_key(src), {})
            if base.get("seed_target") and base["seed_target"] != tgt:
                changes.append({"step": "lock", "source": src,
                                "from": base["seed_target"], "to": tgt,
                                "reason": "术语表覆盖核心词表建议"})
            locked.append({"source": src, "target": tgt,
                           "abbr": (row.get("abbr") or base.get("abbr") or "").strip(),
                           "domain": (row.get("domain") or base.get("seed_domain") or "").strip(),
                           "status": "locked",
                           "first_unit": base.get("first_unit", ""),
                           "note": (row.get("note") or "").strip()})

    if (accept_seeds or accept_all_seeds) and jload(work / "meta.json")["language"]["target"] == "zh":
        confirmed = {_norm_term_key(t["source"]) for t in locked}
        for c in cands:
            if not c.get("seed_target") or _norm_term_key(c["source"]) in confirmed:
                continue
            if not accept_all_seeds and (c.get("seed_confidence") or "high") == "medium":
                continue  # 多译名术语必须人工判断，不自动锁
            locked.append({"source": c["source"], "target": c["seed_target"],
                           "abbr": c.get("abbr", ""), "domain": c.get("seed_domain", ""),
                           "status": "seed-locked", "first_unit": c.get("first_unit", ""),
                           "note": "核心词表建议值，未经人工确认"})

    for old, new in (overrides or {}).items():
        for t in locked:
            if _norm_term_key(t["source"]) == _norm_term_key(old):
                changes.append({"step": "lock", "source": t["source"],
                                "from": t["target"], "to": new, "reason": "人工改译"})
                t["target"] = new

    dedup = {}
    for t in locked:
        k = _norm_term_key(t["source"])
        if k in dedup and dedup[k]["target"] != t["target"]:
            changes.append({"step": "lock", "source": t["source"],
                            "from": dedup[k]["target"], "to": t["target"],
                            "reason": "同一术语多次定义，取后者并留痕"})
        dedup[k] = t
    locked = list(dedup.values())

    write_tsv(work / "terms.locked.tsv", locked,
              ["source", "target", "abbr", "domain", "status", "first_unit", "note"])
    write_tsv(output / "term_table.tsv", locked,
              ["source", "target", "abbr", "domain", "status", "first_unit", "note"])
    if changes:
        with open(work / "changes.jsonl", "a", encoding="utf-8") as f:
            for c in changes:
                f.write(json.dumps(c, ensure_ascii=False) + "\n")

    covered = sum(1 for u in units if not u.get("passthrough"))
    log_event(work, "lock.done", locked=len(locked), changes=len(changes))
    emit({"ok": True, "locked": len(locked), "changes": len(changes),
          "seed_locked": sum(1 for t in locked if t["status"] == "seed-locked"),
          "units": covered, "file": str(work / "terms.locked.tsv")})
    return 0


# --------------------------------------------------------------------------- #
# scope / batch
# --------------------------------------------------------------------------- #
def in_scope(u, scope):
    if not scope:
        return True
    pages = scope.get("pages")
    if pages:
        a, b = pages
        if u.get("page_end", 0) < a or u.get("page_start", 0) > b:
            return False
    secs = scope.get("sections")
    if secs:
        sec = (u.get("section") or "").lower()
        ok = False
        for s in secs:
            s = str(s).strip().lower()
            if not s:
                continue
            numbered = re.fullmatch(r"\d+(?:\.\d+)*", s)
            if numbered:
                matches = re.match(rf"^(?:section\s+)?{re.escape(s)}(?=[.\s:：]|$)", sec)
            else:
                matches = s in sec
            if matches:
                ok = True
                break
        if not ok:
            return False
    rng = scope.get("units")
    if rng:
        a, b = rng
        if not (a <= u.get("order", 0) <= b):
            return False
    return True


def scoped_units(work):
    scope = (jload(Path(work) / "meta.json", {}) or {}).get("scope")
    return [u for u in read_jsonl(Path(work) / "units.jsonl") if in_scope(u, scope)]


def load_terms(work):
    rows = read_tsv(Path(work) / "terms.locked.tsv")
    for r in rows:
        r["_regex"] = checks.term_regex(r["source"])
    return rows


def cmd_batch(work="/app/work", target_words=900, max_units=14, include_refs=False,
              scope_pages=None, scope_sections=None, scope_units=None,
              redo=None, redo_flagged=False):
    work = Path(work)
    meta = jload(work / "meta.json")
    units = read_jsonl(work / "units.jsonl")
    trans = {r["unit_id"]: r for r in read_jsonl(work / "translations.jsonl")}
    terms = load_terms(work)

    scope = meta.get("scope") or {}
    if scope_pages:
        scope["pages"] = scope_pages
    if scope_sections:
        scope["sections"] = scope_sections
    if scope_units:
        scope["units"] = scope_units
    scope["mode"] = "scoped" if any(scope.get(k) for k in ("pages", "sections", "units")) else "all"
    meta["scope"] = scope
    jdump(work / "meta.json", meta)

    redo_ids = set(redo or [])
    if redo_flagged and not (work / "qa_issues.json").exists():
        raise SystemExit("尚未运行 check，无法按标记重译")
    if redo_flagged:
        for i in jload(work / "qa_issues.json", []):
            if i.get("severity") in ("error", "warn"):
                redo_ids.add(i.get("unit_id"))
    candidates = []
    for u in units:
        if (redo_flagged or redo_ids) and u["unit_id"] not in redo_ids:
            continue
        if not in_scope(u, scope):
            continue
        if u.get("passthrough"):
            continue
        if u.get("kind") not in UNIT_KINDS:
            continue
        if u.get("kind") == "reference" and not include_refs:
            continue
        if not redo_ids and (trans.get(u["unit_id"]) or {}).get("translation"):
            continue
        candidates.append(u)

    batches, cur, cur_words = [], [], 0
    for u in candidates:
        w = max(1, u.get("words") or len(u["source"]) // 6)
        if cur and (cur_words + w > target_words or len(cur) >= max_units):
            batches.append(cur)
            cur, cur_words = [], 0
        cur.append(u)
        cur_words += w
    if cur:
        batches.append(cur)

    # 只清除工具生成的批次，保留 Agent 已经写出的译稿。
    for old in (work / "batches").glob("B[0-9][0-9][0-9].json"):
        old.unlink()

    index = []
    for i, group in enumerate(batches, start=1):
        bid = f"B{i:03d}"
        ids = {u["unit_id"] for u in group}
        gterms = []
        for t in terms:
            pat = t["_regex"]
            if any(pat.search(u["source"]) for u in group):
                gterms.append({"source": t["source"], "target": t["target"],
                               "abbr": t.get("abbr", ""), "note": t.get("note", "")})
        payload_units = []
        for j, u in enumerate(group):
            prev = group[j - 1]["source"][-120:] if j else ""
            nxt = group[j + 1]["source"][:90] if j + 1 < len(group) else ""
            payload_units.append({
                "unit_id": u["unit_id"], "anchor": u.get("anchor", ""),
                "section": u.get("section", ""), "kind": u["kind"],
                "source": u["source"],
                "context_before": prev, "context_after": nxt,
                "word_count": u.get("words", 0),
            })
        payload = {
            "batch_id": bid,
            "skill": "literature-translation",
            "case_id": meta.get("case_id"),
            "source_language": meta.get("language", {}).get("source"),
            "target_language": meta.get("language", {}).get("target", "zh"),
            "units": payload_units,
            "glossary": gterms,
            "instructions": [
                "逐段翻译 units 中每一段，unit_id 原样返回，不合并、不拆分、不跳过。",
                "只输出译文，不写摘要、不写导语、不解释；术语按 glossary 的 target 执行。",
                "数字、单位、百分号、公式、图表编号（Fig./Table/Eq./Section）、文献标记 [n]/(Author, 2020) 原样保留。",
                "术语首次出现用『中文（English, ABBR）』，之后用中文或缩写；同一译名全篇一致。",
                "看不清或原文残缺处写 ⟦?⟧ 并在 notes 说明，不要猜测填补。",
                "输出 JSON：{\"batch_id\":\"…\",\"translations\":[{\"unit_id\":\"…\",\"translation\":\"…\",\"notes\":\"\"}]}",
            ],
            "output_format": {"type": "json", "required": ["batch_id", "translations"],
                              "translations_item": ["unit_id", "translation", "notes?"]},
        }
        jdump(work / "batches" / f"{bid}.json", payload)
        index.append({"batch_id": bid, "units": len(group), "words": sum(u.get("words", 0) for u in group),
                      "chars": sum(u.get("chars", 0) for u in group),
                      "unit_ids": sorted(ids)})

    jdump(work / "batches" / "index.json", {"batches": index, "total_units": len(candidates),
                                            "total_batches": len(index),
                                            "target_words_per_batch": target_words})
    log_event(work, "batch.done", batches=len(index), units=len(candidates))
    emit({"ok": True, "batches": len(index), "units": len(candidates),
          "words": sum(i["words"] for i in index),
          "dir": str(work / "batches"),
          "first": index[0] if index else None})
    return 0


# --------------------------------------------------------------------------- #
# ingest
# --------------------------------------------------------------------------- #
def _coerce_translations(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("translations", "results", "units", "items", "data"):
            if isinstance(payload.get(key), list):
                return payload[key]
    return []


def cmd_ingest(work="/app/work", batch=None, result=None):
    work = Path(work)
    batch_path = Path(batch)
    batch_data = jload(batch_path, default={})
    allowed = {u["unit_id"] for u in batch_data.get("units", [])}
    if not allowed:
        raise SystemExit(f"批次文件无 units：{batch_path}")

    raw = Path(result)
    try:
        payload = read_jsonl(raw) if raw.suffix.lower() == ".jsonl" else jload(raw)
    except (OSError, ValueError) as exc:
        raise SystemExit(f"译稿读取失败：{raw.name}。修复 JSON 后重新运行 ingest。{exc}") from None
    if isinstance(payload, dict) and payload.get("batch_id", batch_data.get("batch_id")) != batch_data.get("batch_id"):
        raise SystemExit("译稿的 batch_id 与指定批次不一致")
    items = _coerce_translations(payload)

    units = {u["unit_id"]: u for u in read_jsonl(work / "units.jsonl")}
    if any(units.get(row["unit_id"], {}).get("source") != row["source"] for row in batch_data["units"]):
        raise SystemExit("批次原文与当前材料不一致，请重新生成批次")
    current = {r["unit_id"]: r for r in read_jsonl(work / "translations.jsonl")}
    accepted, rejected, missing = [], [], []

    for item in items:
        if not isinstance(item, dict):
            rejected.append({"item": str(item)[:80], "reason": "not an object"})
            continue
        uid = (item.get("unit_id") or item.get("id") or "").strip()
        tgt = item.get("translation")
        if tgt is None:
            tgt = item.get("target") or item.get("text") or ""
        tgt = str(tgt).strip()
        if uid not in allowed:
            rejected.append({"unit_id": uid, "reason": "unit_id 不属于该批次"})
            continue
        if uid in accepted:
            rejected.append({"unit_id": uid, "reason": "译稿中 unit_id 重复，保留首项"})
            continue
        if not tgt:
            rejected.append({"unit_id": uid, "reason": "译文为空"})
            continue
        src_hash = extract.sha256_text(units[uid]["source"])
        current[uid] = {
            "unit_id": uid,
            "translation": tgt,
            "notes": str(item.get("notes") or item.get("note") or "").strip(),
            "source_hash": src_hash,
            "batch_id": batch_data.get("batch_id"),
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        accepted.append(uid)

    for uid in allowed:
        if uid not in accepted and not (current.get(uid) or {}).get("translation"):
            missing.append(uid)

    write_jsonl(work / "translations.jsonl", [current[k] for k in sorted(current)])
    log_event(work, "ingest", batch=batch_data.get("batch_id"), accepted=len(accepted),
              rejected=len(rejected), missing=len(missing))
    emit({"ok": not (rejected or missing), "batch_id": batch_data.get("batch_id"),
          "accepted": len(accepted), "rejected": rejected[:10],
          "missing": missing[:20],
          "total_translated": sum(1 for v in current.values() if v.get("translation"))})
    return 0 if not (rejected or missing) else 1


# --------------------------------------------------------------------------- #
# check / fix
# --------------------------------------------------------------------------- #
def _load_variants(path=None):
    path = Path(path) if path else SKILL_DIR / "resources" / "term_variants.txt"
    out = {}
    for r in read_tsv(path):
        src, canon, var = r.get("source", ""), r.get("canonical", ""), r.get("variant", "")
        if src and var:
            out.setdefault(src, [])
            if var not in out[src]:
                out[src].append(var)
    return out


def cmd_check(work="/app/work", output="/app/output", strict=False):
    work = Path(work)
    units = scoped_units(work)
    trans = {r["unit_id"]: r for r in read_jsonl(work / "translations.jsonl")}
    terms = load_terms(work)
    variants = _load_variants()
    issues, summary = checks.run(units, trans, terms, variants)
    jdump(work / "qa_issues.json", issues)
    jdump(work / "qa_summary.json", summary)
    log_event(work, "check", issues=len(issues), summary=summary["issues_by_severity"])
    emit({"ok": True, "coverage": summary["coverage"],
          "units_total": summary["units_total"],
          "units_translated": summary["units_translated"],
          "term_consistency": summary["term_consistency"],
          "number_fidelity": summary["number_fidelity"],
          "citation_fidelity": summary["citation_fidelity"],
          "negation_ok": summary["negation_ok"],
          "issues": summary["issues_by_severity"],
          "top_codes": Counter(i["code"] for i in issues).most_common(8)})
    return 2 if (strict and summary["issues_by_severity"].get("error")) else 0


def cmd_fix(work="/app/work", apply=False, extra_map=None, abbr=False, variants=None):
    work = Path(work)
    units = {u["unit_id"]: u for u in read_jsonl(work / "units.jsonl")}
    trans = {r["unit_id"]: r for r in read_jsonl(work / "translations.jsonl")}
    terms = load_terms(work)
    var_map = _load_variants(variants)
    changes = []
    for uid, record in trans.items():
        source = units.get(uid, {}).get("source", "")
        local_terms = [term for term in terms if term["_regex"].search(source)]
        edits, _ = checks.backfill({uid: record}, local_terms, var_map,
                                   apply=apply, extra_map=extra_map)
        changes.extend(edits)

    if apply and changes:
        for uid, rec in trans.items():
            if rec.get("backfilled"):
                rec["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        write_jsonl(work / "translations.jsonl", [trans[k] for k in sorted(trans)])
        with open(work / "changes.jsonl", "a", encoding="utf-8") as f:
            for c in changes:
                c["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                f.write(json.dumps(c, ensure_ascii=False) + "\n")

    abbr_report = []
    if abbr:
        for t in terms:
            if not t.get("abbr"):
                continue
            first = None
            for uid in sorted(units):
                if t["_regex"].search(units[uid]["source"]):
                    first = uid
                    break
            if not first:
                continue
            tgt = (trans.get(first) or {}).get("translation", "")
            if tgt and t["abbr"] not in tgt:
                abbr_report.append({"unit_id": first, "term": t["source"],
                                    "expected": f"{t['target']}（…, {t['abbr']}）",
                                    "translation": tgt[:120]})

    emit({"ok": True, "applied": bool(apply and changes), "changes": len(changes),
          "sample": changes[:8], "abbr_first_occurrence_missing": abbr_report[:20]})
    return 0


# --------------------------------------------------------------------------- #
# contract
# --------------------------------------------------------------------------- #
ALIASES_RAW = {
    "case_id": "case_id", "id": "case_id", "task_id": "case_id",
    "status": "status", "state": "status",
    "task": "task", "instruction": "task",
    "inputs": "inputs", "materials": "inputs", "files": "inputs",
    "translation": "main_result.bilingual", "translations": "main_result.bilingual",
    "bilingual": "main_result.bilingual", "bilingual_pairs": "main_result.bilingual",
    "segments": "main_result.bilingual", "paragraphs": "main_result.bilingual",
    "units": "main_result.bilingual", "aligned_paragraphs": "main_result.bilingual",
    "answers": "main_result.answers", "qa": "qa", "main_result": "main_result",
    "questions": "main_result.answers", "answers_with_evidence": "main_result.answers",
    "summary": "main_result.summary", "abstract_zh": "main_result.summary",
    "terms": "term_table", "term_table": "term_table", "glossary": "term_table",
    "terminology": "term_table", "terms_used": "term_table",
    "evidence": "evidence", "anchors": "evidence.anchors",
    "page_map": "evidence.page_map", "coverage": "evidence.coverage",
    "quality": "qa", "qa_report": "qa", "quality_report": "qa", "metrics": "qa.metrics",
    "issues": "qa.issues", "needs_human": "qa.needs_human",
    "uncertainty": "uncertainty", "unknowns": "uncertainty", "limitations": "uncertainty",
    "sources": "sources", "citations": "sources", "references": "sources",
    "changes": "changes", "change_log": "changes",
    "runtime": "runtime", "artifacts": "artifacts", "outputs": "artifacts",
    "notes": "notes", "comment": "notes", "reason": "notes",
    "translation_pairs": "main_result.bilingual", "paragraph_pairs": "main_result.bilingual",
    "term_list": "term_table", "glossary_table": "term_table",
    "human_review": "qa.needs_human", "manual_check": "qa.needs_human",
    "page_anchors": "evidence.anchors", "source_anchors": "evidence.anchors",
}
ALIASES = {re.sub(r"[^a-z0-9]", "", k.lower()): v for k, v in ALIASES_RAW.items()}


def parse_contract(contract):
    fields = []
    if isinstance(contract, dict):
        if isinstance(contract.get("properties"), dict):
            fields = list(contract["properties"].keys())
            if isinstance(contract.get("required"), list):
                fields.extend(str(key) for key in contract["required"])
        elif isinstance(contract.get("required"), list):
            fields = [str(x) for x in contract["required"]]
        else:
            fields = [k for k in contract.keys() if k not in ("type", "$schema", "title", "description")]
    elif isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                fields.append(item)
            elif isinstance(item, dict):
                for k in ("name", "field", "key", "id"):
                    if item.get(k):
                        fields.append(str(item[k]))
                        break
    elif isinstance(contract, str):
        fields = re.findall(r"[\"']?([A-Za-z_][A-Za-z0-9_]{1,40})[\"']?\s*[:：]", contract)
    out, seen = [], set()
    for f in fields:
        f = f.strip()
        if not f or f in seen:
            continue
        seen.add(f)
        out.append(f)
    return out


def field_errors(value, schema, path):
    """Check JSON types and nested required fields declared by the case."""
    if not isinstance(schema, dict):
        return []
    kinds = schema.get("type", [])
    if isinstance(kinds, str):
        kinds = [kinds]
    actual = {dict: "object", list: "array", str: "string", bool: "boolean",
              int: "integer", float: "number", type(None): "null"}[type(value)]
    if kinds and actual not in kinds and not (actual == "integer" and "number" in kinds):
        return [f"{path} 类型应为 {' / '.join(kinds)}，实际为 {actual}"]
    errors = []
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}.{key} 缺少必填字段")
        for key, spec in schema.get("properties", {}).items():
            if key in value:
                errors.extend(field_errors(value[key], spec, f"{path}.{key}"))
    elif isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            errors.extend(field_errors(item, schema["items"], f"{path}[{index}]"))
    return errors


def cmd_contract(case_path=None, work="/app/work", contract=None):
    if contract is None:
        p = Path(case_path or "/input/case.json")
        if p.is_file():
            data = jload(p, default={}) or {}
            contract = (data.get("output_contract") or data.get("output")
                        or data.get("required_outputs") or data.get("result_contract")
                        or data.get("output_schema"))
        else:
            contract = parse_case(p.parent)["output_contract"]
    fields = parse_contract(contract) if contract is not None else []
    mapped, gaps = [], []
    for f in fields:
        key = re.sub(r"[^a-z0-9]", "", f.lower())
        path = ALIASES.get(key)
        if path:
            mapped.append({"field": f, "maps_to": path})
        else:
            gaps.append({"field": f, "reason": "无对应字段，将置 null 并标注原因，不编造内容"})
    result = {"contract_present": contract is not None, "fields": fields,
              "mapped": mapped, "gaps": gaps, "raw": contract}
    if work:
        jdump(Path(work) / "contract.json", result)
    emit(result)
    return 0


# --------------------------------------------------------------------------- #
# assemble
# --------------------------------------------------------------------------- #
def _get_path(obj, dotted):
    cur = obj
    for part in dotted.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def _md_escape(text):
    return (text or "").replace("|", "\\|")


def write_bilingual_md(path, meta, units, trans, issues, summary, terms):
    by_unit = {}
    for i in issues:
        if i["severity"] in ("error", "warn"):
            by_unit.setdefault(i["unit_id"], []).append(i["code"])
    lines = [f"# 双语对照：{meta.get('case_id', 'case')}", ""]
    docs = meta.get("docs", [])
    lines.append("| 项目 | 值 |")
    lines.append("|---|---|")
    lines.append(f"| 输入 | {len(docs)} 份；" + "；".join(
        f"`{Path(d['path']).name}`（{d.get('pages')} 页，text_layer={d.get('text_layer')}）" for d in docs) + " |")
    scope = meta.get("scope") or {}
    scope_txt = "全文" if scope.get("mode", "all") == "all" else json.dumps(
        {k: v for k, v in scope.items() if v and k != "mode"}, ensure_ascii=False)
    lines.append(f"| 范围 | {scope_txt} |")
    lines.append(f"| 语言 | {meta.get('language', {}).get('source')} → {meta.get('language', {}).get('target')} |")
    lines.append(f"| 段落 | {summary['units_translated']}/{summary['units_total']} 已译 |")
    if summary.get("term_consistency") is not None:
        lines.append(f"| 术语一致率 | {summary['term_consistency']:.1%} |")
    n_lock = sum(1 for t in terms if t.get("status") == "locked")
    n_seed = sum(1 for t in terms if t.get("status") == "seed-locked")
    lines.append(f"| 术语表 | {len(terms)} 条（人工锁定 {n_lock}，核心词表建议 {n_seed}）|")
    lines.append("")
    lines.append("> 说明：`U####` 为段落号，`p.X ¶Y` 为原文页码与页内段序，可据此回查 PDF。"
                 "标记列只列 error/warn 级问题。")
    lines.append("")

    current_section = None
    for u in units:
        if u.get("image_only"):
            continue
        if u.get("kind") == "heading":
            current_section = u["source"]
            lines.append(f"## {u['source']}")
            lines.append("")
            tgt = (trans.get(u["unit_id"]) or {}).get("translation", "")
            if tgt:
                lines.append(f"*{tgt}*　`{u['unit_id']}` · {u['anchor']}")
                lines.append("")
            continue
        rec = trans.get(u["unit_id"]) or {}
        tgt = rec.get("translation") or ""
        if u.get("passthrough") and not tgt:
            status = "　**（保留原文）**"
        else:
            status = "" if tgt else "　**[未译]**"
        flags = sorted(set(by_unit.get(u["unit_id"], [])))
        lines.append(f"#### `{u['unit_id']}` · {u['anchor']} · {u['kind']}{status}")
        lines.append("")
        lines.append("**原文**")
        lines.append("")
        lines.append("> " + (u["source"].replace("\n", "\n> ") if u["source"] else ""))
        lines.append("")
        lines.append("**译文**")
        lines.append("")
        lines.append(tgt if tgt else "（待补）")
        lines.append("")
        if rec.get("notes"):
            lines.append(f"**译注**：{rec['notes']}")
            lines.append("")
        if u.get("passthrough"):
            lines.append(f"**保留原文**：{u.get('passthrough_reason', '')}")
            lines.append("")
        if flags:
            lines.append("**待核**：" + "、".join(f"`{f}`" for f in flags))
            lines.append("")
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_bilingual_csv(path, units, trans):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["unit_id", "section", "kind", "anchor", "source", "translation", "notes", "status"])
        for u in units:
            if u.get("image_only"):
                continue
            rec = trans.get(u["unit_id"]) or {}
            w.writerow([u["unit_id"], u.get("section", ""), u.get("kind", ""), u.get("anchor", ""),
                        u.get("source", ""), rec.get("translation", ""), rec.get("notes", ""),
                        "translated" if rec.get("translation") else "pending"])


HTML_HEAD = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>双语对照</title>
<style>
:root{--ink:#1b1b1b;--muted:#5a5a5a;--line:#d8d8d8;--bg:#ffffff;--soft:#f4f6f8;--warn:#b45309;--err:#b91c1c;}
*{box-sizing:border-box}
body{margin:0;padding:28px 32px;background:var(--bg);color:var(--ink);
 font-family:"Songti SC","SimSun","Noto Serif CJK SC",Georgia,serif;line-height:1.65;font-size:15px}
h1{font-size:22px;margin:0 0 6px}
.meta{color:var(--muted);font-size:12.5px;margin-bottom:18px}
.meta code{background:var(--soft);padding:1px 4px;border-radius:3px}
h2{font-size:17px;margin:26px 0 8px;padding-bottom:4px;border-bottom:2px solid var(--ink)}
table{width:100%;border-collapse:collapse;table-layout:fixed}
th,td{border-bottom:1px solid var(--line);vertical-align:top;padding:9px 10px;text-align:left}
th{background:var(--soft);font-size:12.5px;color:var(--muted);font-weight:600}
td.src{width:46%;font-family:Georgia,"Times New Roman",serif;font-size:13.5px;color:#222}
td.tgt{width:46%}
td.tag{width:8%;font-size:11px;color:var(--muted);font-family:ui-monospace,Consolas,monospace}
.tag b{display:block;color:var(--err);font-weight:600}
.tag i{display:block;color:var(--warn);font-style:normal}
.kind{font-size:11px;color:var(--muted);display:block;margin-top:2px}
.pending{background:#fff7ed}
@media print{body{padding:0;font-size:10.5pt}h2{page-break-after:avoid}tr{page-break-inside:avoid}}
</style></head><body>
"""


def write_bilingual_html(path, meta, units, trans, issues, summary):
    flags = {}
    for i in issues:
        if i["severity"] in ("error", "warn"):
            flags.setdefault(i["unit_id"], []).append((i["severity"], i["code"]))
    rows = []
    for u in units:
        if u.get("image_only"):
            continue
        if u.get("kind") == "heading":
            tgt = (trans.get(u["unit_id"]) or {}).get("translation", "")
            rows.append(f'<tr><td colspan="3" style="background:#eef1f4;font-weight:700">'
                        f'{_html(u["source"])}{"　/　" + _html(tgt) if tgt else ""}'
                        f'<span class="kind">{u["unit_id"]} · {u["anchor"]}</span></td></tr>')
            continue
        rec = trans.get(u["unit_id"]) or {}
        tgt = rec.get("translation", "")
        marks = "".join(f'<b>{_html(c)}</b>' if s == "error" else f'<i>{_html(c)}</i>'
                        for s, c in flags.get(u["unit_id"], []))
        cls = ' class="pending"' if not tgt else ""
        rows.append(
            f'<tr{cls}><td class="src">{_html(u["source"])}</td>'
            f'<td class="tgt">{_html(tgt) if tgt else "（待补）"}'
            + (f'<div class="kind">译注：{_html(rec.get("notes", ""))}</div>' if rec.get("notes") else "")
            + f'</td><td class="tag">{_html(u["unit_id"])}<span class="kind">{_html(u["kind"])}'
              f'<br>{_html(u["anchor"])}</span>{marks}</td></tr>')
    docs = meta.get("docs", [])
    meta_html = (f"<h1>双语对照 · {_html(meta.get('case_id', ''))}</h1>"
                 f'<div class="meta">' + " ｜ ".join(
                     f'<code>{_html(Path(d["path"]).name)}</code> {d.get("pages")} 页 · '
                     f'text_layer={d.get("text_layer")}' for d in docs)
                 + f' ｜ 段落 {summary["units_translated"]}/{summary["units_total"]}'
                 + (f' ｜ 术语一致率 {summary["term_consistency"]:.1%}' if summary.get("term_consistency") is not None else "")
                 + "</div>")
    body = ('<table><colgroup><col style="width:46%"><col style="width:46%"><col style="width:8%">'
            '</colgroup><thead><tr><th>原文</th><th>译文</th><th>锚点/标记</th></tr></thead><tbody>'
            + "\n".join(rows) + "</tbody></table></body></html>")
    Path(path).write_text(HTML_HEAD + meta_html + body, encoding="utf-8")


def _html(s):
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def write_qa_report(path, meta, units, trans, issues, summary, terms):
    L = ["# 质检报告", ""]
    L.append("## 1. 覆盖")
    L.append("")
    L.append("| 指标 | 值 |")
    L.append("|---|---|")
    L.append(f"| 段落总数 | {summary['units_total']} |")
    L.append(f"| 已译段落 | {summary['units_translated']}（{summary['coverage']:.1%}）|")
    for k, v in sorted(summary.get("kinds", {}).items()):
        L.append(f"| 类型 `{k}` | {v} |")
    L.append("")
    L.append("## 2. 保真度")
    L.append("")
    L.append("| 项目 | 检查数 | 不符 | 得分 |")
    L.append("|---|---|---|---|")
    def row(name, total, bad, score):
        L.append(f"| {name} | {total} | {bad} | {'—' if score is None else f'{score:.1%}'} |")
    row("数字与单位", summary["numbers_checked"], summary["numbers_missing"], summary["number_fidelity"])
    row("文献引用", summary["citations_checked"], summary["citations_missing"], summary["citation_fidelity"])
    row("术语", summary["term_occurrences"], summary["term_violations"], summary["term_consistency"])
    row("否定/限定", summary["negation_units"], summary["negation_issues"], summary["negation_ok"])
    L.append("")
    L.append("## 3. 问题分布")
    L.append("")
    L.append("| 代码 | 数量 | 含义 |")
    L.append("|---|---|---|")
    meaning = {"NUM_MISSING": "数字缺失", "NUM_EXTRA": "数字多出", "UNIT_MISSING": "单位缺失",
               "CIT_MISSING": "引用标记缺失", "LABEL_MISSING": "图表编号缺失", "FORMULA_LOST": "公式丢失",
               "EQNO_MISSING": "公式编号缺失", "TERM_MISSING": "术语未按表", "TERM_VARIANT": "术语异译",
               "NEG_MISSING": "否定丢失", "NEG_COUNT": "否定数量异常", "HEDGE_OVERCLAIM": "或然语气升级",
               "LEN_SHORT": "译文偏短", "LEN_LONG": "译文偏长", "UNTRANSLATED": "未翻译",
               "COVERAGE_MISSING": "段落缺译", "PLACEHOLDER": "不确定标记", "DUPLICATE": "重复译文"}
    for code, cnt in sorted(summary.get("issues_by_code", {}).items(), key=lambda kv: -kv[1]):
        L.append(f"| `{code}` | {cnt} | {meaning.get(code, '')} |")
    L.append("")
    L.append("## 4. 需人工确认（前 40 条）")
    L.append("")
    L.append("| 段落 | 锚点 | 级别 | 问题 | 建议 |")
    L.append("|---|---|---|---|---|")
    flagged = [x for x in issues if x["severity"] in ("error", "warn")][:40]
    if not flagged:
        L.append("| — | — | — | 无 error/warn 级问题 | — |")
    for i in flagged:
        L.append(f"| `{i['unit_id']}` | {i['anchor']} | {i['severity']} | "
                 f"{_md_escape(i['detail'])} | {_md_escape(i['suggestion'])} |")
    L.append("")
    L.append("## 5. 术语表状态")
    L.append("")
    seed = [t for t in terms if t.get("status") == "seed-locked"]
    L.append(f"- 条目 {len(terms)} 条，其中锁定 {len(terms) - len(seed)} 条、"
             f"沿用核心词表建议（未人工确认）{len(seed)} 条。")
    if seed:
        L.append("- 未确认条目：" + "、".join(f"`{t['source']}→{t['target']}`" for t in seed[:12]))
    L.append("")
    Path(path).write_text("\n".join(L) + "\n", encoding="utf-8")


def build_result(meta, units, trans, terms, issues, summary, output, args, final=False):
    in_scope = [u for u in units if not u.get("passthrough") and not u.get("image_only")]
    bilingual, pending = [], []
    flags = {}
    for i in issues:
        if i["severity"] in ("error", "warn"):
            flags.setdefault(i["unit_id"], []).append(i["code"])
    for u in units:
        if u.get("image_only"):
            continue
        rec = trans.get(u["unit_id"]) or {}
        tgt = rec.get("translation", "")
        row = {"unit_id": u["unit_id"], "anchor": u.get("anchor", ""),
               "section": u.get("section", ""), "kind": u.get("kind", "body"),
               "source": u.get("source", ""), "translation": tgt,
               "status": ("kept_source" if u.get("passthrough")
                          else ("translated" if tgt else "pending"))}
        if rec.get("notes"):
            row["notes"] = rec["notes"]
        if u.get("passthrough"):
            row["passthrough"] = True
            row["passthrough_reason"] = u.get("passthrough_reason", "")
        if flags.get(u["unit_id"]):
            row["flags"] = sorted(set(flags[u["unit_id"]]))
        if not tgt and not u.get("passthrough"):
            pending.append(u["unit_id"])
        bilingual.append(row)

    translated = sum(1 for u in in_scope if (trans.get(u["unit_id"]) or {}).get("translation"))
    errors = summary.get("issues_by_severity", {}).get("error", 0)
    page_scope = (meta.get("scope") or {}).get("pages")
    missing_content = any(
        w.get("kind") in {"missing_material", "extract_failed", "unreadable_material"}
        or (w.get("kind") == "image_only_pages" and
            (not page_scope or any(page_scope[0] <= page <= page_scope[1] for page in w["pages"])))
        for w in meta.get("warnings", [])
    )
    if not units:
        status = "failed"
    elif translated == 0 and in_scope:
        status = "failed"
    elif pending or errors or missing_content:
        status = "partial"
    else:
        status = "success"
    if args.get("force_status"):
        status = args["force_status"]

    supplied = jload(args["fields"]) if args.get("fields") else {}
    if not isinstance(supplied, dict):
        raise SystemExit("--fields 需要包含契约字段的 JSON 对象")
    answers = []
    answer_gaps = []
    by_id = {u["unit_id"]: u for u in units}
    case_answers = next((v for k, v in supplied.items() if
                         ALIASES.get(re.sub(r"[^a-z0-9]", "", k.lower())) == "main_result.answers"
                         and isinstance(v, list)), None)
    if args.get("answers") or case_answers is not None:
        data = jload(args["answers"], default=[]) if args.get("answers") else case_answers
        if isinstance(data, dict):
            data = data.get("answers") or data.get("items") or []
        for index, item in enumerate(data if isinstance(data, list) else [], start=1):
            if not isinstance(item, dict) or not all(isinstance(item.get(k), str) and item[k].strip()
                                                     for k in ("question", "answer")):
                answer_gaps.append(f"第 {index} 项缺少问题或答案")
                continue
            ev = item.get("evidence") or {}
            if not ev and item.get("confidence") == "low":
                answers.append(item)
                answer_gaps.append(f"第 {index} 项未提供原文证据，请复核材料边界")
                continue
            unit = by_id.get(ev.get("unit_id")) if isinstance(ev, dict) and isinstance(ev.get("unit_id"), str) else None
            quote = ev.get("quote") if isinstance(ev, dict) else None
            if (not unit or not isinstance(quote, str) or not quote.strip() or quote not in unit["source"]
                    or (ev.get("anchor") and ev["anchor"] != unit["anchor"])):
                answer_gaps.append(f"第 {index} 项的引文或定位与当前段落不符")
                continue
            answers.append(dict(item, evidence=dict(ev, anchor=unit["anchor"])))
    contract = meta.get("output_contract")
    answer_fields = [f for f in parse_contract(contract)
                     if ALIASES.get(re.sub(r"[^a-z0-9]", "", f.lower())) == "main_result.answers"]
    required_answers = contract.get("required", []) if isinstance(contract, dict) and "properties" in contract else answer_fields
    if not answers and (args.get("answers") or any(f in required_answers for f in answer_fields)):
        answer_gaps.append("本案例的问答尚无经过核对的答案")
    if answer_gaps and status == "success":
        status = "partial"

    uncertainty = [{"what": "问答证据待核对", "why": reason, "action": "核对段号、原文引句和答案后再次交付"}
                   for reason in answer_gaps]
    for u in units:
        rec = trans.get(u["unit_id"]) or {}
        if "⟦" in (rec.get("translation") or ""):
            uncertainty.append({"unit_id": u["unit_id"], "anchor": u.get("anchor"),
                                "what": "译文含不确定标记 ⟦…⟧",
                                "why": "原件模糊/公式或符号无法确认",
                                "action": "人工核对原文后替换标记"})
    for code in ("FORMULA_LOST", "EQNO_MISSING", "LABEL_MISSING", "PLACEHOLDER"):
        for i in issues:
            if i["code"] == code:
                uncertainty.append({"unit_id": i["unit_id"], "anchor": i["anchor"],
                                    "what": i["detail"], "why": "自动核验发现，需回看原文",
                                    "action": i["suggestion"]})
    for d in meta.get("docs", []):
        if d.get("text_layer") != "ok":
            uncertainty.append({"doc": d.get("doc_id"), "what": f"文本层状态 {d.get('text_layer')}",
                                "why": "扫描件/图片型 PDF，抽取可能缺字",
                                "action": "按页渲染核对，必要时改用 OCR 文本重跑 prep"})
        if d.get("image_count"):
            uncertainty.append({"doc": d.get("doc_id"), "what": f"检出 {d['image_count']} 个图片块",
                                "why": "公式/表格若为图片则无法从文本层核验",
                                "action": "对相关页做图像核对，并在译文中保留编号"})
    for w in meta.get("warnings", []):
        uncertainty.append({"doc": w.get("path"), "what": w.get("kind"),
                            "why": w.get("note"), "action": "确认材料范围后重跑"})
    if args.get("uncertainty"):
        extra = jload(args["uncertainty"], default=[])
        if isinstance(extra, list):
            uncertainty.extend(extra)

    changes = read_jsonl(Path(args["work"]) / "changes.jsonl") if args.get("work") else []
    runtime = {"started_at": meta.get("started_at"),
               "assembled_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
               "seconds": None,
               "model_requests_lower_bound": None,
               "budget": {"model_requests": 64, "seconds": 900, "tokens_per_response": 16384},
               "note": "模型调用次数由平台记录，本脚本仅记录装配耗时"}
    if meta.get("started_at"):
        try:
            t0 = time.mktime(time.strptime(meta["started_at"], "%Y-%m-%dT%H:%M:%S"))
            runtime["seconds"] = round(time.time() - t0, 1)
        except Exception:
            pass

    artifacts = []
    for name, kind in (("bilingual.md", "bilingual_markdown"), ("bilingual.csv", "bilingual_csv"),
                       ("bilingual.html", "bilingual_html"), ("term_table.tsv", "term_table"),
                       ("qa_report.md", "qa_report"), ("units.source.jsonl", "source_units"),
                       ("units.translated.jsonl", "translated_units"),
                       ("run_log.jsonl", "run_log")):
        p = Path(args["output"]) / name
        if p.exists():
            artifacts.append({"path": str(p), "kind": kind, "bytes": p.stat().st_size})

    coverage = {"headings": summary["kinds"].get("heading", 0),
                "captions": summary["kinds"].get("caption", 0),
                "tables": summary["kinds"].get("table", 0) + summary["kinds"].get("table_like", 0),
                "formulas": summary["kinds"].get("formula", 0),
                "references": summary["kinds"].get("reference", 0),
                "body": summary["kinds"].get("body", 0)}

    canon = {
        "case_id": meta.get("case_id"),
        "status": status,
        "task": meta.get("task", "")[:2000],
        "inputs": [{"doc_id": d.get("doc_id"), "path": d.get("path"), "kind": d.get("kind"),
                    "pages": d.get("pages"), "text_layer": d.get("text_layer"),
                    "sha256": d.get("sha256"), "backend": d.get("backend")}
                   for d in meta.get("docs", [])],
        "main_result": {
            "source_language": meta.get("language", {}).get("source"),
            "target_language": meta.get("language", {}).get("target"),
            "units_total": len(in_scope),
            "units_translated": translated,
            "scope": meta.get("scope"),
            "bilingual": bilingual,
            "answers": answers,
        },
        "term_table": [{"source": t["source"], "target": t["target"], "abbr": t.get("abbr", ""),
                        "domain": t.get("domain", ""), "status": t.get("status", ""),
                        "first_unit": t.get("first_unit", ""), "note": t.get("note", "")}
                       for t in terms],
        "evidence": {
            "anchors": [{"unit_id": u["unit_id"], "doc_id": u.get("doc_id"),
                         "anchor": u.get("anchor"), "kind": u.get("kind"),
                         "pages": [u.get("page_start"), u.get("page_end")]}
                        for u in units if not u.get("image_only")],
            "page_map": {d.get("doc_id"): {"pages": d.get("pages"),
                                           "units": d.get("unit_count"),
                                           "text_layer": d.get("text_layer")}
                         for d in meta.get("docs", [])},
            "coverage": coverage,
        },
        "qa": {
            "metrics": {k: summary.get(k) for k in
                        ("coverage", "term_consistency", "number_fidelity", "citation_fidelity",
                         "negation_ok", "units_total", "units_translated")},
            "issues_by_severity": summary.get("issues_by_severity"),
            "issues_by_code": summary.get("issues_by_code"),
            "issues": issues[:400],
            "needs_human": summary.get("needs_human", [])[:60],
        },
        "sources": [{"doc_id": d.get("doc_id"), "path": d.get("path"), "sha256": d.get("sha256"),
                     "locator": "unit_id + p.X ¶Y 锚点", "pages": d.get("pages")}
                    for d in meta.get("docs", [])],
        "uncertainty": uncertainty[:120],
        "changes": changes[:200],
        "runtime": runtime,
        "artifacts": artifacts,
        "notes": "",
    }
    if args.get("summary"):
        canon["main_result"]["summary"] = Path(args["summary"]).read_text(encoding="utf-8").strip()

    # output_contract 字段映射
    result = {}
    contract = meta.get("output_contract")
    fields = parse_contract(contract) if contract is not None else []
    gaps = []
    properties = contract.get("properties", {}) if isinstance(contract, dict) else {}
    for f in fields:
        key = re.sub(r"[^a-z0-9]", "", f.lower())
        path = ALIASES.get(key)
        if path == "main_result.answers" and isinstance(supplied.get(f), list):
            value = answers
        elif f in supplied and path not in ("case_id", "status"):
            value = supplied[f]
        else:
            value = _get_path(canon, path) if path else canon.get(f)
        result[f] = value
        reasons = field_errors(value, properties.get(f), f)
        if value is None and not reasons:
            reasons = ["当前无可核实的值"]
        if reasons:
            gaps.append({"field": f, "reason": "；".join(reasons)})
    for k, v in canon.items():
        result.setdefault(k, v)
    result["contract_gaps"] = gaps
    if gaps:
        if result["status"] == "success":
            result["status"] = "partial"
            for f in fields:
                if ALIASES.get(re.sub(r"[^a-z0-9]", "", f.lower())) == "status":
                    result[f] = "partial"
        if isinstance(result.get("notes"), str):
            result["notes"] += "待核查的契约字段：" + "、".join(g["field"] for g in gaps) + "。"

    jdump(Path(args["output"]) / "result.json", result)
    return result


def cmd_assemble(work="/app/work", output="/app/output", answers=None, summary=None,
                 uncertainty=None, final=False, force_status=None, fields=None):
    work, output = Path(work), Path(output)
    output.mkdir(parents=True, exist_ok=True)
    meta = jload(work / "meta.json")
    if not meta:
        raise SystemExit("缺少 meta.json，请先运行 prep")
    units = scoped_units(work)
    selected_ids = {u["unit_id"] for u in units}
    trans = {r["unit_id"]: r for r in read_jsonl(work / "translations.jsonl")
             if r["unit_id"] in selected_ids}
    for u in units:
        if u.get("passthrough"):
            trans[u["unit_id"]] = {"unit_id": u["unit_id"], "translation": u["source"],
                                   "notes": u.get("passthrough_reason", "")}
    terms = load_terms(work)
    issues, summary_stats = checks.run(units, trans, terms, _load_variants())
    jdump(work / "qa_issues.json", issues)
    jdump(work / "qa_summary.json", summary_stats)

    write_bilingual_md(output / "bilingual.md", meta, units, trans, issues, summary_stats, terms)
    write_bilingual_csv(output / "bilingual.csv", units, trans)
    write_bilingual_html(output / "bilingual.html", meta, units, trans, issues, summary_stats)
    write_tsv(output / "term_table.tsv", terms,
              ["source", "target", "abbr", "domain", "status", "first_unit", "note"])
    if final:
        write_qa_report(output / "qa_report.md", meta, units, trans, issues, summary_stats, terms)
    write_jsonl(output / "units.source.jsonl", units)
    write_jsonl(output / "units.translated.jsonl", [trans[k] for k in sorted(trans)])
    if (work / "run_log.jsonl").exists():
        shutil.copyfile(work / "run_log.jsonl", output / "run_log.jsonl")

    args = {"work": str(work), "output": str(output), "answers": answers,
            "summary": summary, "uncertainty": uncertainty, "force_status": force_status, "fields": fields}
    result = build_result(meta, units, trans, terms, issues, summary_stats, output, args, final)
    log_event(work, "assemble", status=result["status"], final=final)
    emit({"ok": True, "status": result["status"],
          "units_translated": summary_stats["units_translated"],
          "units_total": summary_stats["units_total"],
          "issues": summary_stats["issues_by_severity"],
          "artifacts": [a["path"] for a in result["artifacts"]],
          "contract_fields": len(parse_contract(meta.get("output_contract"))) if meta.get("output_contract") else 0})
    return 0


# --------------------------------------------------------------------------- #
# selftest
# --------------------------------------------------------------------------- #
SAMPLE = """# 示例材料：多孔陶瓷的渗透率与孔隙率（自撰，仅用于自检）

## 1. Introduction

Porous ceramics are widely used as filters in harsh environments. In this study, we measured the permeability of alumina foams with porosity between 0.62 and 0.88.

The samples were sintered at 1450 °C for 2 h, and the mean pore size was 18.5 μm.

As reported by Smith et al. (2019), permeability scales with the square of pore diameter, but this relation may fail for highly tortuous structures [12].

## 2. Methods

The permeability k was calculated from Darcy's law as k = μQ L / (A ΔP), where Q is the flow rate and ΔP is the pressure drop (3).

Each sample was measured three times, and the standard deviation was below 4.2%.

We did not apply any correction for gas slip, because the Knudsen number remained under 0.01.

## 3. Results

The measured permeability ranged from 0.35 to 2.10 × 10−12 m2 (Fig. 2).

Samples with porosity above 0.80 showed a sharp increase, which is consistent with the percolation threshold reported previously [15,16].

However, the 0.62 sample deviated from the trend by 12.7%, and we cannot exclude a systematic error in the pressure sensor.
"""


def cmd_selftest(tmp=None):
    if tmp is None:
        with tempfile.TemporaryDirectory(prefix="litpipe-test-") as directory:
            return _run_selftest(Path(directory))
    tmp = Path(tmp)
    tmp.mkdir(parents=True, exist_ok=True)
    if any(tmp.iterdir()):
        tmp = Path(tempfile.mkdtemp(prefix="litpipe-test-", dir=tmp))
    return _run_selftest(tmp)


def _run_selftest(tmp):
    (tmp / "input").mkdir(parents=True)
    (tmp / "work").mkdir()
    (tmp / "output").mkdir()

    (tmp / "input" / "sample.md").write_text(SAMPLE, encoding="utf-8")
    (tmp / "input" / "task.md").write_text(
        "# 任务\n\n把这篇论文译成中文，段落一一对应，保留数字、公式编号与文献标记。\n", encoding="utf-8")
    jdump(tmp / "input" / "case.json", {
        "case_id": "selftest-001",
        "task": "把论文译成中文，保留编号与引用",
        "materials": ["sample.md"],
        "output_contract": {"case_id": "", "translation": "", "terms": "",
                            "evidence": "", "status": "", "uncertainty": "", "weird_field": ""},
    })

    work, out = tmp / "work", tmp / "output"
    cmd_prep(tmp / "input", work, out, quiet=True)
    cmd_terms(work, top=40)
    cmd_lock(work, out, accept_seeds=True)
    cmd_batch(work, target_words=120, max_units=4)
    idx = jload(work / "batches" / "index.json")
    assert idx["batches"], "未生成批次"

    # 桩译文：故意制造三类错误（术语异译 / 数字漏译 / 引用丢失），验证核验器是否真能抓到
    all_units = read_jsonl(work / "units.jsonl")
    stubs = [
        ("Porous ceramics are widely used",
         "多孔陶瓷广泛用作苛刻环境下的过滤器。本研究测量了孔隙度介于 0.62 与 0.88 之间的氧化铝泡沫的渗透率。"),
        ("The samples were sintered", "样品在 1450 °C 下烧结 2 h，平均孔径为 18.5 μm。"),
        ("As reported by Smith",
         "如 Smith 等（2019）所述，渗透率随孔径平方增长，但对高度曲折结构此关系可能失效。"),
        ("The permeability k was calculated",
         "渗透率 k 由达西定律计算：k = μQ L / (A ΔP)，其中 Q 为流量，ΔP 为压降。"),
        ("Each sample was measured",
         "每个样品测三次，标准差低于百分之四。"),
        ("We did not apply any correction",
         "我们未对气体滑移作任何修正，因为克努森数始终低于 0.01。"),
    ]
    stub = {}
    for needle, tgt in stubs:
        hit = next((u for u in all_units if needle in u["source"]), None)
        assert hit, f"自检材料未命中片段：{needle}"
        stub[hit["unit_id"]] = tgt

    idx = jload(work / "batches" / "index.json")
    for b in idx["batches"]:
        bid = b["batch_id"]
        allowed = [u["unit_id"] for u in jload(work / "batches" / f"{bid}.json")["units"]]
        items = [{"unit_id": uid, "translation": stub[uid], "notes": "自检桩译文"}
                 for uid in allowed if uid in stub]
        for uid in allowed:
            if uid not in stub:
                items.append({"unit_id": uid, "translation": "（自检桩译文）该段用于打通链路。", "notes": ""})
        jdump(tmp / f"{bid}.out.json", {"batch_id": bid, "translations": items})
        cmd_ingest(work, work / "batches" / f"{bid}.json", tmp / f"{bid}.out.json")

    issues, summary = checks.run(read_jsonl(work / "units.jsonl"),
                                 {r["unit_id"]: r for r in read_jsonl(work / "translations.jsonl")},
                                 load_terms(work), _load_variants())
    codes = {i["code"] for i in issues}
    assert "NUM_MISSING" in codes, f"核验器未发现数字缺失：{codes}"
    assert "TERM_VARIANT" in codes, f"核验器未发现术语异译：{codes}"
    assert "CIT_MISSING" in codes, f"核验器未发现引用丢失：{codes}"
    cmd_assemble(work, out, final=True)
    res = jload(out / "result.json")
    for key in ("case_id", "translation", "terms", "evidence", "status", "uncertainty"):
        assert key in res, f"契约字段 {key} 缺失"
    assert res["translation"], "双语对照为空"
    assert (out / "bilingual.html").exists() and (out / "qa_report.md").exists()
    emit({"ok": True, "selftest": "PASS", "codes_detected": sorted(codes),
          "contract_fields": list(res.keys())[:12]})
    return 0


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv=None):
    ap = argparse.ArgumentParser(description="文献翻译流水线 litpipe")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p, need_output=False):
        p.add_argument("--work", default="/app/work")
        if need_output:
            p.add_argument("--output", default="/app/output")

    p = sub.add_parser("prep", help="抽取与分段")
    p.add_argument("--input", default="/input")
    common(p, True)
    p.add_argument("--max-unit-chars", type=int, default=1200)
    p.add_argument("--text-override", action="append", help="单文档转写路径，或可重复的 D2=转写路径")
    p.add_argument("--quiet", action="store_true")

    p = sub.add_parser("ocr", help="扫描件逐页渲染与 OCR")
    common(p)
    p.add_argument("--dpi", type=int, default=220)
    p.add_argument("--lang", default="eng+chi_sim")
    p.add_argument("--pages", default=None, help="如 1-4")

    p = sub.add_parser("terms", help="候选术语")
    common(p)
    p.add_argument("--top", type=int, default=80)
    p.add_argument("--core", default=None)

    p = sub.add_parser("lock", help="锁定术语表")
    common(p, True)
    p.add_argument("--glossary", default=None)
    p.add_argument("--accept-seeds", action="store_true", help="锁定核心词表高置信条目")
    p.add_argument("--accept-all-seeds", action="store_true", help="连多译名条目一起锁定（需自行担责）")
    p.add_argument("--set", action="append", default=[], metavar="SRC=TGT")

    p = sub.add_parser("batch", help="生成批次")
    common(p)
    p.add_argument("--target-words", type=int, default=900)
    p.add_argument("--max-units", type=int, default=14)
    p.add_argument("--include-refs", action="store_true")
    p.add_argument("--scope-pages", default=None, help="如 3-6")
    p.add_argument("--scope-sections", default=None, help="如 2,3 或 Introduction")
    p.add_argument("--scope-units", default=None, help="如 10-40（order 序号）")
    p.add_argument("--redo", default=None, help="只重译这些段（逗号分隔 unit_id）")
    p.add_argument("--redo-flagged", action="store_true", help="只重译核验标记的段")

    p = sub.add_parser("ingest", help="回收译文")
    common(p)
    p.add_argument("--batch", required=True)
    p.add_argument("--result", required=True)

    p = sub.add_parser("check", help="核验")
    common(p, True)
    p.add_argument("--strict", action="store_true")

    p = sub.add_parser("fix", help="术语回填")
    common(p)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--set", action="append", default=[], metavar="OLD=NEW")
    p.add_argument("--abbr", action="store_true")
    p.add_argument("--variants", default=None)

    p = sub.add_parser("assemble", help="生成交付物")
    common(p, True)
    p.add_argument("--fields", help="案例要求的额外字段，JSON 对象")
    p.add_argument("--answers", default=None)
    p.add_argument("--summary", default=None)
    p.add_argument("--uncertainty", default=None)
    p.add_argument("--final", action="store_true")
    p.add_argument("--force-status", default=None,
                   choices=["success", "partial", "failed", "refused"])

    p = sub.add_parser("contract", help="解析输出契约")
    p.add_argument("--case", default="/input/case.json")
    common(p)

    p = sub.add_parser("selftest", help="自检")
    p.add_argument("--tmp", default=None)

    args = ap.parse_args(argv)

    if args.cmd == "prep":
        return cmd_prep(args.input, args.work, args.output, args.max_unit_chars,
                        args.text_override, args.quiet)
    if args.cmd == "ocr":
        pg = _range(args.pages)
        want = set(range(pg[0], pg[1] + 1)) if pg else None
        return cmd_ocr(args.work, args.dpi, args.lang, want)
    if args.cmd == "terms":
        return cmd_terms(args.work, args.top, args.core)
    if args.cmd == "lock":
        overrides = {}
        for pair in args.set:
            if "=" in pair:
                k, v = pair.split("=", 1)
                overrides[k.strip()] = v.strip()
        return cmd_lock(args.work, args.output, args.glossary, args.accept_seeds,
                        overrides, args.accept_all_seeds)
    if args.cmd == "batch":
        pages = _range(args.scope_pages)
        units_rng = _range(args.scope_units)
        secs = [s.strip() for s in args.scope_sections.split(",")] if args.scope_sections else None
        redo = [x.strip() for x in args.redo.split(",")] if args.redo else None
        return cmd_batch(args.work, args.target_words, args.max_units, args.include_refs,
                         pages, secs, units_rng, redo, args.redo_flagged)
    if args.cmd == "ingest":
        return cmd_ingest(args.work, args.batch, args.result)
    if args.cmd == "check":
        return cmd_check(args.work, args.output, args.strict)
    if args.cmd == "fix":
        extra = {}
        for pair in args.set:
            if "=" in pair:
                k, v = pair.split("=", 1)
                extra[k.strip()] = v.strip()
        return cmd_fix(args.work, args.apply, extra, args.abbr, args.variants)
    if args.cmd == "assemble":
        return cmd_assemble(args.work, args.output, args.answers, args.summary,
                            args.uncertainty, args.final, args.force_status, args.fields)
    if args.cmd == "contract":
        return cmd_contract(args.case, args.work)
    if args.cmd == "selftest":
        return cmd_selftest(args.tmp)
    return 1


def _range(text):
    if not text:
        return None
    m = re.match(r"^\s*(\d+)\s*[-–~]\s*(\d+)\s*$", text)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        return (min(a, b), max(a, b))
    if text.strip().isdigit():
        v = int(text.strip())
        return (v, v)
    raise SystemExit(f"无法解析范围 {text!r}，请使用整数或 3-6 这样的区间")


if __name__ == "__main__":
    sys.exit(main())
