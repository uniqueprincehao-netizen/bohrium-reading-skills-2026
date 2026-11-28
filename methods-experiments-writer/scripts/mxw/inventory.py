"""Material inventory: what we were given, and how much of it we can read."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from . import util
from .util import read_text

KIND_BY_EXT = {
    ".md": "manuscript", ".markdown": "manuscript", ".txt": "notes",
    ".rst": "manuscript", ".tex": "manuscript", ".docx": "manuscript",
    ".pdf": "paper",
    ".json": "config", ".yaml": "config", ".yml": "config", ".toml": "config",
    ".ini": "config", ".cfg": "config", ".conf": "config", ".env": "config",
    ".py": "code", ".ipynb": "code", ".js": "code", ".ts": "code", ".sh": "code",
    ".log": "log", ".out": "log", ".err": "log",
    ".csv": "table", ".tsv": "table", ".xlsx": "table", ".xls": "table",
    ".png": "figure", ".jpg": "figure", ".jpeg": "figure", ".svg": "figure",
}

VERSION_PAT = [
    re.compile(r"\b(?:torch|pytorch|tensorflow|transformers|jax|mindspore|paddle)"
               r"\s*[=<>~]{1,2}\s*([0-9][\w.\-+]*)", re.I),
    re.compile(r"\b(?:python|python3)\s*[= ]\s*([0-9]+\.[0-9]+(?:\.[0-9]+)?)", re.I),
    re.compile(r"\bCUDA(?:\s+Version)?\s*[:= ]\s*([0-9]+\.[0-9]+)", re.I),
]

DATASET_NAME_RE = re.compile(
    r"\b([A-Z][A-Za-z0-9\-]*(?:\s?[A-Z][A-Za-z0-9\-]*){0,3})\s*(?:dataset|benchmark|corpus)\b")
ZH_DATASET_RE = re.compile(r"([\u4e00-\u9fff]{2,12})(?:数据集|语料库|数据库)")


def classify(path):
    p = Path(path)
    ext = p.suffix.lower()
    name = p.name.lower()
    if re.search(r"requirement|environment|pip-?freeze|conda|constraints", name) \
            and ext in (".txt", ".yaml", ".yml", ".lock", ""):
        return "env"
    if ext == ".txt" and p.parent.name.lower() in ("log", "logs"):
        return "log"
    kind = KIND_BY_EXT.get(ext, "other")
    if kind == "config" and ext in (".json", ".yaml", ".yml") and "log" in name:
        kind = "log"
    if kind == "code" and "requirement" in name:
        kind = "env"
    if kind == "table" and ("param" in name or "config" in name):
        kind = "table"
    return kind


def pdf_to_text(path, cache_dir):
    """Try pdftotext, then a tiny built-in extractor; record failure honestly."""
    p = Path(path)
    out = Path(cache_dir) / (util.sha256_file(p) + ".pdf.txt")
    if out.exists():
        return read_text(out), "cache"
    exe = shutil.which("pdftotext")
    if exe:
        try:
            subprocess.run([exe, "-layout", str(p), str(out)],
                           check=True, timeout=120,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if out.exists():
                return read_text(out), "pdftotext"
        except Exception:
            pass
    # last resort: pull text objects out of the raw stream (works on many
    # uncompressed PDFs, fails loudly otherwise)
    try:
        raw = p.read_bytes()
        chunks = re.findall(rb"\((?:\\.|[^\\()]){2,}\)\s*Tj", raw)
        if chunks:
            txt = "\n".join(c[1:c.rfind(b")")].decode("latin-1", "replace") for c in chunks)
            return txt, "raw-stream"
    except Exception:
        pass
    return "", "unreadable"


def build_inventory(case, cache_dir):
    """Return a list of material records with readable text attached."""
    util.ensure_dir(cache_dir)
    records = []
    for path in case.materials:
        p = Path(path)
        rec = dict(
            path=str(p),
            rel=util.rel_to(p, case.root),
            name=p.name,
            kind=classify(p),
            bytes=p.stat().st_size if p.exists() else 0,
            sha256=util.sha256_file(p) if p.exists() else "",
            readable=0,
            text_chars=0,
            extractor="direct",
            version_hits=[],
            note="",
        )
        text = ""
        if rec["kind"] == "paper" or p.suffix.lower() == ".pdf":
            text, rec["extractor"] = pdf_to_text(p, cache_dir)
            if not text:
                rec["note"] = "PDF 无法抽取文本（可能为扫描件）；如需引用须 OCR 或人工核对。"
        elif p.suffix.lower() in (".docx", ".xlsx", ".xls"):
            text, rec["extractor"] = _office_to_text(p), "ooxml"
            if not text:
                rec["note"] = "Office 文件未抽取到文本；请另存为 md/csv 或人工核对。"
        elif p.suffix.lower() in util.TEXT_EXT:
            text = read_text(p, limit_chars=400_000)
        rec["text_chars"] = len(text)
        rec["readable"] = int(bool(text.strip()))
        for pat in VERSION_PAT:
            for m in pat.finditer(text):
                rec["version_hits"].append(m.group(0))
        if text:
            util.write_text(Path(cache_dir) / (rec["sha256"] + ".txt"), text)
        rec["_text"] = text
        records.append(rec)
    return records


def _office_to_text(path):
    """Minimal docx/xlsx text pull without external libs."""
    import zipfile
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            if any(n.startswith("word/") for n in names):
                xml = z.read("word/document.xml").decode("utf-8", "replace")
                xml = re.sub(r"</w:p>", "\n", xml)
                return re.sub(r"<[^>]+>", "", xml)
            if any(n.startswith("xl/") for n in names):
                shared = ""
                if "xl/sharedStrings.xml" in names:
                    sx = z.read("xl/sharedStrings.xml").decode("utf-8", "replace")
                    shared = "\n".join(re.findall(r"<t[^>]*>([^<]*)</t>", sx))
                return shared
    except Exception:
        return ""
    return ""


def candidate_datasets(records):
    """Names that look like a dataset, with the file they came from."""
    hits = []
    for rec in records:
        text = rec.get("_text") or ""
        for m in DATASET_NAME_RE.finditer(text):
            hits.append((m.group(1).strip(), rec["rel"], m.start()))
        for m in ZH_DATASET_RE.finditer(text):
            hits.append((m.group(1).strip(), rec["rel"], m.start()))
    seen, out = set(), []
    for name, src, pos in hits:
        key = name.lower()
        if key in seen or len(name) < 2:
            continue
        seen.add(key)
        out.append(dict(name=name, source=src, offset=pos))
    return out


def summarize(records):
    by_kind = {}
    for r in records:
        by_kind.setdefault(r["kind"], 0)
        by_kind[r["kind"]] += 1
    return dict(
        total=len(records),
        by_kind=by_kind,
        readable=sum(r["readable"] for r in records),
        unreadable=[r["rel"] for r in records if not r["readable"]],
        bytes=sum(r["bytes"] for r in records),
    )
