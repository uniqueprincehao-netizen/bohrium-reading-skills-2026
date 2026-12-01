#!/usr/bin/env python3
"""ingest.py — 读取用例输入，抽取材料纯文本，搭建工作目录骨架。

用法:
  python3 ingest.py [--case /input/case.json] [--work /app/work] [--out /app/output]
                    [--input-dir /input] [--lang auto|zh|en] [--force]

产物:
  work/manifest.json          用例摘要、材料清单、写作计划(plan)、抽取质量
  work/text/<slug>.txt        每份材料的纯文本（截断上限 200k 字符）
  work/evidence_ledger.json   骨架（已存在则不覆盖）
  work/citation_ledger.json   骨架
  work/gap_derivation.json    骨架
  work/contribution_binding.json 骨架
  work/comparison_matrix.md   模板
  work/draft.md               骨架（已存在则不覆盖）

只依赖标准库；PDF 抽取按 pymupdf → pypdf → pdftotext → 裸流解压 顺序降级。
"""
from __future__ import annotations

from evidence import contract_names
import argparse
import io
import json
import os
import re
import sys
import zlib
from datetime import datetime, timezone
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = SKILL_ROOT / "templates"
TEXT_LIMIT = 200_000
SCAN_CHARS_PER_PAGE = 50

TEXT_EXT = {".txt", ".md", ".markdown", ".rst", ".csv", ".tsv", ".json", ".yaml", ".yml", ".html", ".htm"}
DOC_EXT = {".docx", ".doc", ".pdf", ".tex"}


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def load_json(path: Path):
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except json.JSONDecodeError as e:
        return {"_parse_error": str(e), "_raw_path": str(path)}


def resolve_case(arg: str | None, input_dir: Path) -> tuple[Path | None, list[Path]]:
    """定位 case.json 与候选输入目录。"""
    cands = []
    if arg:
        cands.append(Path(arg))
    cands += [input_dir / "case.json", Path("/input/case.json"), Path("./input/case.json")]
    for c in cands:
        if c and c.is_file():
            return c.resolve(), [c.resolve().parent]
    return None, [d for d in (input_dir, Path("/input"), Path("./input")) if d.is_dir()]


# ---------------------------------------------------------------- extraction
def _try_pymupdf(data: bytes) -> tuple[str, int] | None:
    try:
        import pymupdf  # type: ignore
    except Exception:
        try:
            import fitz as pymupdf  # type: ignore
        except Exception:
            return None
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
        pages = [p.get_text("text") or "" for p in doc]
        return "\n\n".join(pages), len(pages)
    except Exception:
        return None


def _try_pypdf(data: bytes) -> tuple[str, int] | None:
    try:
        from pypdf import PdfReader  # type: ignore
    except Exception:
        return None
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [(p.extract_text() or "") for p in reader.pages]
        return "\n\n".join(pages), len(pages)
    except Exception:
        return None


def _try_pdftotext(path: Path) -> tuple[str, int] | None:
    import shutil
    import subprocess

    exe = shutil.which("pdftotext")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "-layout", str(path), "-"], capture_output=True, timeout=120)
        if out.returncode != 0:
            return None
        txt = out.stdout.decode("utf-8", "replace")
        pages = txt.count("\f") or max(1, txt.count("\n\n") // 40)
        return txt.replace("\f", "\n\n"), pages
    except Exception:
        return None


def _try_crude_pdf(data: bytes) -> tuple[str, int] | None:
    """裸 FlateDecode 流里抠 ( ) 字符串，仅作最后兜底。"""
    chunks = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        raw = m.group(1)
        try:
            raw = zlib.decompress(raw)
        except Exception:
            continue
        for s in re.finditer(rb"\((?:\\.|[^\\()])*\)", raw):
            piece = s.group(0)[1:-1]
            piece = piece.replace(b"\\(", b"(").replace(b"\\)", b")").replace(b"\\\\", b"\\")
            try:
                chunks.append(piece.decode("latin-1"))
            except Exception:
                pass
    txt = " ".join(chunks)
    return (txt, 0) if len(txt) > 200 else None


def _docx_text(path: Path) -> str:
    import zipfile

    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
        xml = re.sub(r"</w:p>", "\n", xml)
        xml = re.sub(r"<w:tab[^>]*/>", "\t", xml)
        return re.sub(r"<[^>]+>", "", xml)
    except Exception:
        return ""


def extract(path: Path) -> dict:
    """返回 {text, pages, method, needs_ocr, note}"""
    ext = path.suffix.lower()
    info = {"text": "", "pages": 0, "method": "none", "needs_ocr": False, "note": ""}
    try:
        if ext in TEXT_EXT:
            info["text"] = path.read_text(encoding="utf-8", errors="replace")
            info["method"] = "plain"
        elif ext == ".pdf":
            data = path.read_bytes()
            got = _try_pymupdf(data) or _try_pypdf(data) or _try_pdftotext(path) or _try_crude_pdf(data)
            if got:
                info["text"], info["pages"] = got
                info["method"] = "pdf"
            else:
                info["note"] = "no PDF extractor available; install pymupdf/pypdf or pdftotext"
        elif ext in {".docx", ".doc"}:
            info["text"] = _docx_text(path)
            info["method"] = "docx"
        else:
            try:
                info["text"] = path.read_text(encoding="utf-8")
                info["method"] = "plain"
            except UnicodeDecodeError:
                info["text"] = path.read_bytes().decode("latin-1", "replace")
                info["method"] = "binary-fallback"
    except Exception as e:  # pragma: no cover
        info["note"] = f"extract failed: {e}"

    text = info["text"] or ""
    if len(text) > TEXT_LIMIT:
        info["text"] = text[:TEXT_LIMIT]
        info["note"] = (info["note"] + "; truncated to 200k chars").strip("; ")
    pages = info["pages"] or max(1, len(text) // 3000)
    if ext == ".pdf" and len(text) / max(1, pages) < SCAN_CHARS_PER_PAGE:
        info["needs_ocr"] = True
    return info


# ---------------------------------------------------------------- plan
def guess_lang(case: dict, texts: list[str]) -> str:
    lang = str(case.get("language") or case.get("lang") or "").lower()
    if lang.startswith("zh") or lang.startswith("cn"):
        return "zh"
    if lang.startswith("en"):
        return "en"
    blob = " ".join(texts)[:20000]
    cjk = len(re.findall(r"[\u4e00-\u9fff]", blob))
    return "zh" if cjk > len(blob) * 0.08 else "en"


def guess_style(case: dict, blob: str) -> str:
    s = str(case.get("citation_style") or case.get("style") or "").lower()
    if s:
        if "number" in s or "numeric" in s or "ieee" in s or "gbt" in s or "7714" in s:
            return "numeric"
        if "author" in s or "apa" in s or "harvard" in s:
            return "author-year"
    if re.search(r"\[\d{1,3}\]", blob):
        return "numeric"
    return "author-year"


def guess_genre(case: dict, blob: str) -> str:
    g = str(case.get("genre") or case.get("type") or "").lower()
    if g:
        return g
    low = blob.lower()
    if "letter" in low[:4000] or "correspondence" in low[:4000]:
        return "letter"
    if "thesis" in low[:4000] or "dissertation" in low[:4000]:
        return "thesis chapter"
    return "research article"


WORD_TARGETS = {
    "letter": (450, 350),
    "research article": (800, 700),
    "thesis chapter": (1500, 1200),
    "review": (1200, 1500),
}


def build_plan(case: dict, texts: list[str]) -> dict:
    blob = "\n".join(texts)[:60000]
    lang = guess_lang(case, texts)
    genre = guess_genre(case, blob)
    intro, rw = WORD_TARGETS.get(genre, WORD_TARGETS["research article"])
    def length(key, fallback):
        value = case.get(key)
        if type(value) is int and value > 0:
            return value
        if isinstance(value, str):
            match = re.fullmatch(r"\s*(\d+)\s*(?:words?|字|词)?\s*", value, re.I)
            if match and int(match[1]) > 0:
                return int(match[1])
        return fallback

    plan = {
        "venue": case.get("venue") or case.get("journal") or "unknown",
        "genre": genre,
        "language": lang,
        "citation_style": guess_style(case, blob),
        "intro_words": length("intro_words", intro),
        "related_work_words": length("related_work_words", rw),
        "must_cover": case.get("must_cover") or [],
        "audience": case.get("audience") or ("同领域读者" if lang == "zh" else "same-field readers"),
        "forbidden": case.get("forbidden") or [],
        "unit": "字" if lang == "zh" else "words",
    }
    return plan


# ---------------------------------------------------------------- scaffold
SKELETONS = {
    "evidence_ledger.json": {
        "case_id": "",
        "note": "正文所有数字/事实的唯一来源。每条必须有 locator 能指回材料。",
        "entries": [],
    },
    "citation_ledger.json": {
        "case_id": "",
        "note": "正文只允许引用这里的 key。verified: fulltext|abstract|metadata|unverified",
        "entries": [],
    },
    "gap_derivation.json": {
        "case_id": "",
        "from_works": [],
        "shared_limitation": "",
        "evidence_of_limitation": "",
        "why_it_matters": "",
        "our_move": "",
        "falsifiable_claim": "",
        "strength": "author_judgment",
        "rendered_sentence": "",
        "interface_term": "",
    },
    "contribution_binding.json": {"case_id": "", "contributions": []},
}


def scaffold(work: Path, case_id: str, force: bool) -> list[str]:
    made = []
    (work / "text").mkdir(parents=True, exist_ok=True)
    for name, body in SKELETONS.items():
        p = work / name
        if force or not p.exists():
            body = dict(body)
            body["case_id"] = case_id
            p.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")
            made.append(name)
    for name, dst in (("comparison_matrix.md", "comparison_matrix.md"), ("draft_skeleton.md", "draft.md")):
        p = work / dst
        src = TEMPLATES / name
        if (force or not p.exists()) and src.exists():
            p.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
            made.append(dst)
    return made


# ---------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser(description="ingest case input into a work directory")
    ap.add_argument("--case", default=None)
    ap.add_argument("--work", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--lang", default="auto", choices=["auto", "zh", "en"])
    ap.add_argument("--force", action="store_true", help="overwrite existing skeletons")
    ap.add_argument("--max-materials", type=int, default=12)
    args = ap.parse_args()

    input_dir = Path(args.input_dir)
    work = Path(args.work or ("/app/work" if Path("/app").exists() else "./work"))
    out = Path(args.out or ("/app/output" if Path("/app").exists() else "./output"))
    work.mkdir(parents=True, exist_ok=True)
    (work / "text").mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)

    case_path, dirs = resolve_case(args.case, input_dir)
    case = load_json(case_path) if case_path else None
    if not isinstance(case, dict):
        case = {"_parse_error": "case.json must contain an object"} if case is not None else {}
    case_id = str(case.get("case_id") or case.get("id") or (case_path.parent.name if case_path else "unknown-case"))

    # 材料发现：case 里显式列出的 + 输入目录里的文件
    candidates: list[Path] = []
    for key in ("materials", "files", "datasets", "resources", "attachments"):
        v = case.get(key)
        if isinstance(v, list):
            for item in v:
                if isinstance(item, str):
                    candidates.append(Path(item))
                elif isinstance(item, dict):
                    for k in ("path", "file", "local_path", "name"):
                        if item.get(k):
                            candidates.append(Path(item[k]))
    if case_path:
        case_path = case_path.resolve()
    skip_names = {"case.json", "task.md", "TASK.md", "README.md", "manifest.json"}
    for d in dirs:
        try:
            for p in sorted(d.rglob("*")):
                if p.is_file() and p.stat().st_size > 0:
                    candidates.append(p.resolve())
        except Exception:
            pass

    seen, materials, texts = set(), [], []
    for p in candidates:
        try:
            rp = p if p.is_absolute() else (dirs[0] / p if dirs else p)
            rp = rp.resolve()
        except Exception:
            continue
        if not rp.is_file() or str(rp) in seen:
            continue
        if rp.name in skip_names or rp.suffix.lower() in {".py", ".pyc"}:
            continue
        if rp.stat().st_size == 0:
            continue
        seen.add(str(rp))
        info = extract(rp)
        rec = {
            "path": str(rp),
            "name": rp.name,
            "kind": rp.suffix.lower().lstrip(".") or "unknown",
            "bytes": rp.stat().st_size,
            "chars": len(info["text"]),
            "pages": info["pages"],
            "method": info["method"],
            "needs_ocr": info["needs_ocr"],
            "note": info["note"],
        }
        slug = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff._-]+", "_", rp.stem)[:60] or f"m{len(materials)}"
        if info["text"]:
            tp = work / "text" / f"{len(materials)+1:02d}-{slug}.txt"
            tp.write_text(info["text"], encoding="utf-8")
            rec["text_path"] = str(tp)
            texts.append(info["text"])
            rec["role"] = "material"
        materials.append(rec)
        if len(materials) >= args.max_materials:
            break

    task_md = None
    for d in dirs:
        for name in ("task.md", "TASK.md", "README.md"):
            if (d / name).is_file():
                task_md = (d / name)
                break
        if task_md:
            break
    task_text = ""
    if task_md:
        task_text = task_md.read_text(encoding="utf-8", errors="replace")[:20000]
        if not texts:
            texts.append(task_text)

    plan = build_plan(case, texts)
    if args.lang != "auto":
        plan["language"] = args.lang

    contract = case.get("output_contract") or case.get("outputs_contract") or case.get("expected_outputs") or {}
    made = scaffold(work, case_id, args.force)

    uncertainties = []
    if case.get("_parse_error"):
        uncertainties.append({"item": "case.json", "assumption": case["_parse_error"],
                              "impact": "无法从案例读取交付约束"})
    if case_path is None:
        uncertainties.append({"item": "case.json 未找到", "assumption": "按 task.md 与目录材料推断任务",
                              "impact": "output_contract 字段可能缺失"})
    if not materials:
        uncertainties.append({"item": "无可读材料", "assumption": "无法建证据台账",
                              "impact": "不能产出正文，只能给出任务解读"})
    if plan["venue"] == "unknown":
        uncertainties.append({"item": "目标期刊/会议未知", "assumption": f"按 {plan['genre']} 默认篇幅与 author-year 格式",
                              "impact": "格式与篇幅需人工确认"})
    if any(m.get("needs_ocr") for m in materials):
        uncertainties.append({"item": "存在扫描页", "assumption": "仅使用可抽取文本页",
                              "impact": "证据覆盖不完整，需 OCR 后补"})
    for m in materials:
        if m.get("note"):
            uncertainties.append({"item": f"{m['name']}: {m['note']}", "assumption": "按可用部分处理",
                                  "impact": "该材料信息可能不完整"})

    manifest = {
        "generated_at": now(),
        "case_id": case_id,
        "case_path": str(case_path) if case_path else None,
        "task_path": str(task_md) if task_md else None,
        "task_excerpt": re.sub(r"\s+", " ", task_text)[:1500],
        "case_title": case.get("title") or case.get("title_zh") or "",
        "output_contract": contract,
        "output_contract_fields": contract_names(contract),
        "plan": plan,
        "materials": materials,
        "texts_chars": sum(len(t) for t in texts),
        "scaffolded": made,
        "uncertainties": uncertainties,
        "skill_root": str(SKILL_ROOT),
    }
    (work / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    result_path = out / "result.json"
    if not result_path.exists():
        partial = dict.fromkeys(contract_names(contract))
        partial.update(case_id=case_id, status="partial", sources=materials,
                       uncertainties=[*uncertainties, {"item": "草稿与证据台账待完成"}])
        result_path.write_text(json.dumps(partial, ensure_ascii=False, indent=2), encoding="utf8")

    # 控制台摘要
    print(f"[ingest] case_id     : {case_id}")
    print(f"[ingest] case.json  : {case_path or 'NOT FOUND'}")
    print(f"[ingest] work        : {work}")
    print(f"[ingest] language    : {plan['language']}  genre: {plan['genre']}  style: {plan['citation_style']}")
    print(f"[ingest] targets     : intro {plan['intro_words']} / related work {plan['related_work_words']} {plan['unit']}")
    print(f"[ingest] materials   : {len(materials)}")
    for m in materials:
        flag = " [OCR!]" if m.get("needs_ocr") else ""
        print(f"          - {m['name']:<40} {m['chars']:>7} chars  {m['method']:<14}{flag}")
    print(f"[ingest] scaffolded  : {', '.join(made) if made else '(kept existing)'}")
    if uncertainties:
        print(f"[ingest] uncertainties: {len(uncertainties)} (见 manifest.json)")
    if not materials:
        print("[ingest] WARN 没有抽到可读材料，先解决输入再写正文", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
