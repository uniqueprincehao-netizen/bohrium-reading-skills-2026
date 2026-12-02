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


def manifest_entries(root):
    manifest = root / "corpus-manifest.json"
    if not manifest.is_file():
        return [], []
    try:
        raw = read(manifest)
    except (OSError, ValueError) as exc:
        return [], [f"Cannot read corpus-manifest.json: {exc}"]
    if isinstance(raw, dict):
        return raw.get("sources", raw.get("documents", raw.get("papers", raw))), []
    if isinstance(raw, list):
        return raw, []
    return [], ["Corpus manifest must be a JSON object or array"]


def is_auxiliary(path):
    if path.name == "material.json":
        return any((path.parent / name).is_file() for name in
                   ("primary-material.json", "secondary-material.json"))
    return path.name == "secondary-publisher.xml" and (path.parent / "secondary-material.json").is_file()


def source_records(root, case, manifest):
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
    collect(manifest)
    return records


def discover(root, case, manifest, records):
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

    visit(manifest)
    for name in ("primary-material.json", "secondary-material.json"):
        if (root / name).is_file():
            visit(name)
    for key in ("papers", "materials", "files", "sources", "inputs"):
        visit(case.get(key))
    if not paths:
        for path in sorted(root.rglob("*")):
            if path.is_file():
                visit(path.relative_to(root).as_posix())
    specs, used, seen_paths = [], set(), set()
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
        extra = {}
    if isinstance(spec, dict):
        fields = spec.get("properties", spec.get("fields", spec))
        required = spec.get("required", [])
    else:
        fields, required = spec, []
    requests = {}
    if isinstance(fields, dict):
        requests.update({k: v for k, v in fields.items() if k not in {"required", "type", "$schema", "description"}})
    elif isinstance(fields, list):
        for item in fields:
            name = (item.get("name") or item.get("field")) if isinstance(item, dict) else item
            if isinstance(name, str):
                requests[name] = item
    if isinstance(required, list):
        for name in required:
            if isinstance(name, str):
                requests.setdefault(name, None)
    types = {"object": dict, "array": list, "string": str, "integer": int,
             "number": (int, float), "boolean": bool}
    result.setdefault("status_reason", "Graph and queries generated")
    for name, declaration in requests.items():
        kind = declaration.get("type") if isinstance(declaration, dict) else None
        value = result.get(name, extra.get(name))
        if name == "artifacts" and kind == "array" and isinstance(value, dict):
            value = list(value.values())
        expected = types.get(kind) if isinstance(kind, str) else None
        if value is None or (expected and (not isinstance(value, expected)
                or (isinstance(value, bool) and kind in ("integer", "number")))):
            result["uncertainty"].append(f"Field {name} has no supported value of the requested type")
            value = None
        if value is not None or name not in result:
            result[name] = value
    if result["uncertainty"] and result["status"] != "failed":
        result["status"] = "partial"
        result["status_reason"] = "Graph output has unresolved items. See uncertainty."
    return result
