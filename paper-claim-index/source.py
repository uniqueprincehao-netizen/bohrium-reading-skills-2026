"""Read source paragraphs and retain their locations. Standard library, Python 3.9+."""
import hashlib
import json
import os
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf8", delete=False) as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(f.name, path)


def digest(text):
    return hashlib.sha256(text.encode("utf8")).hexdigest()


def paragraphs(path):
    path = Path(path)
    ext = path.suffix.lower()
    if ext in (".xml", ".docx"):
        if ext == ".docx":
            with ZipFile(path) as z:
                root = ET.fromstring(z.read("word/document.xml"))
        else:
            root = ET.parse(path).getroot()
        for e in root.iter():
            e.tag = e.tag.rsplit("}", 1)[-1]
        body = root.find(".//body")
        for i, node in enumerate((body if body is not None else root).iter("p"), 1):
            yield node.get("id") or node.get("{http://www.w3.org/XML/1998/namespace}id") or f"paragraph-{i}", "".join(node.itertext()).strip()
    elif ext == ".json":
        def walk(value, pointer):
            if isinstance(value, dict):
                for key in ("paragraphs", "sections", "body", "passages"):
                    if isinstance(value.get(key), (dict, list)):
                        rows = list(walk(value[key], f"{pointer}/{key}"))
                        if any(text.strip() for _, text in rows):
                            yield from rows
                            return
                text = next((value[k] for k in ("paragraph_text", "paragraph", "body", "text", "content")
                             if isinstance(value.get(k), str) and value[k].strip()), None)
                if text is not None:
                    yield str(value.get("paragraph_id") or value.get("jats_id") or value.get("id") or pointer or "/text"), text
                else:
                    for key, child in value.items():
                        if isinstance(child, (list, dict)):
                            yield from walk(child, f"{pointer}/{key}")
            elif isinstance(value, list):
                for index, child in enumerate(value):
                    if isinstance(child, str) and pointer.rsplit("/", 1)[-1] in ("paragraphs", "body", "passages"):
                        yield f"{pointer}/{index}", child
                    else:
                        yield from walk(child, f"{pointer}/{index}")
        yield from walk(read(path), "")
    else:
        if ext == ".pdf":
            try:
                raw = subprocess.run(["pdftotext", "-enc", "UTF-8", str(path), "-"],
                                     check=True, capture_output=True, timeout=90).stdout.decode("utf8")
            except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
                import pymupdf
                with pymupdf.open(path) as pdf:
                    raw = "\f".join(page.get_text(sort=True) for page in pdf)
        elif ext in (".md", ".txt"):
            raw = path.read_text(encoding="utf-8-sig")
        else:
            raise ValueError(f"Unsupported format: {ext}")
        for page, text in enumerate(raw.split("\f"), 1):
            for i, block in enumerate(re.split(r"\n\s*\n", text.strip()), 1):
                if block.strip():
                    yield (f"p{page} ¶{i}" if ext == ".pdf" else f"¶{i}"), block.strip()


def source_records(root, case):
    """Index file declarations with metadata, independent of the CLI's source aliases."""
    records = {}

    def collect(value):
        if isinstance(value, list):
            for item in value:
                collect(item)
        elif isinstance(value, dict):
            name = next((value[key] for key in ("local_path", "path", "file", "filename")
                         if isinstance(value.get(key), str) and value[key]), None)
            if name:
                path = (root / name).resolve()
                records.setdefault(path, {}).update({k: v for k, v in value.items() if v not in (None, "")})
            else:
                for child in value.values():
                    if isinstance(child, (dict, list)):
                        collect(child)

    for key in ("papers", "materials", "files", "sources", "inputs"):
        collect(case.get(key))
    manifest = root / "corpus-manifest.json"
    if manifest.is_file():
        raw = read(manifest)
        collect(raw.get("sources", raw.get("documents", raw)) if isinstance(raw, dict) else raw)
    return records


def discover(root, case):
    """Collect declared sources in manifest order; use on-disk discovery as fallback."""
    suffixes = {".pdf", ".json", ".xml", ".docx", ".txt", ".md"}
    paths = {}

    def visit(value, source_id=None):
        if isinstance(value, str) and len(value) < 500 and "\n" not in value:
            path = root / value
            if path.suffix.lower() in suffixes and path.name not in {"case.json", "task.md", "corpus-manifest.json"}:
                paths.setdefault(value, source_id)
        elif isinstance(value, list):
            for item in value:
                visit(item)
        elif isinstance(value, dict):
            path = next((value[k] for k in ("local_path", "path", "file", "filename")
                         if isinstance(value.get(k), str)), None)
            if path:
                visit(path, value.get("source_id") or value.get("paper_id") or value.get("id") or source_id)
            else:
                for item in value.values():
                    visit(item)

    manifest = root / "corpus-manifest.json"
    if manifest.is_file():
        raw = read(manifest)
        visit(raw.get("sources", raw.get("documents", raw)) if isinstance(raw, dict) else raw)
    for key in ("papers", "materials", "files", "sources", "inputs"):
        visit(case.get(key))
    if not paths:
        for path in sorted(root.rglob("*")):
            if path.is_file():
                visit(path.relative_to(root).as_posix())
    specs, used, seen_paths = [], set(), set()
    records = source_records(root, case)
    for path, preferred in paths.items():
        identity = (root / path).resolve()
        if identity in seen_paths:
            continue
        seen_paths.add(identity)
        record = records.get(identity, {})
        preferred = record.get("source_id") or record.get("paper_id") or preferred
        sid = str(preferred or f"S{len(specs) + 1}")
        if sid in used or "=" in sid:
            sid = f"S{len(specs) + 1}"
            while sid in used:
                sid += "_"
        used.add(sid)
        specs.append(f"{sid}={path}")
    return specs


def contract(result, case, extra):
    spec = case.get("output_contract", {})
    if not isinstance(extra, dict):
        result["uncertainty"].append("fields must be a JSON object")
        result["status"] = "partial"
        extra = {}
    if isinstance(spec, dict):
        fields = spec.get("properties", spec.get("fields", spec))
    else:
        fields = spec
    if isinstance(spec, dict) and isinstance(spec.get("required"), list):
        if isinstance(fields, dict):
            fields = list(fields) if "properties" in spec or "fields" in spec else []
        fields = list(fields) + [k for k in spec["required"] if k not in fields]
    if not isinstance(fields, (list, dict)):
        fields = []
    for item in fields:
        key = item.get("name") or item.get("field") if isinstance(item, dict) else item
        if not isinstance(key, str) or key in result:
            continue
        result[key] = extra.get(key)
        if result[key] is None:
            result["uncertainty"].append(f"Field {key} has no supported value")
            result["status"] = "partial"
    return result
