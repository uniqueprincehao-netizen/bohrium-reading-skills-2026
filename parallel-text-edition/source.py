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


def pdf_pages(path):
    errors = []
    pages = []
    try:
        result = subprocess.run(["pdftotext", "-enc", "UTF-8", str(path), "-"],
                                check=True, capture_output=True, timeout=90)
        pages = result.stdout.decode("utf8").split("\f")
        if pages and not pages[-1].strip():
            pages.pop()
        if any(page.strip() for page in pages):
            return pages
    except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
        errors.append(str(exc))
    try:
        import pymupdf
        with pymupdf.open(path) as doc:
            return [page.get_text("text", sort=True) for page in doc]
    except Exception as exc:
        errors.append(str(exc))
    try:
        from pypdf import PdfReader
        return [page.extract_text() or "" for page in PdfReader(path).pages]
    except Exception as exc:
        errors.append(str(exc))
    if pages:
        return pages
    raise ValueError("Cannot read PDF: " + " | ".join(errors))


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
                text = next((value[k] for k in ("text", "paragraph_text", "paragraph", "content") if isinstance(value.get(k), str)), None)
                if text:
                    yield str(value.get("paragraph_id") or value.get("jats_id") or value.get("id") or pointer), text
                else:
                    for k, child in value.items():
                        if isinstance(child, (list, dict)):
                            yield from walk(child, f"{pointer}/{k}")
            elif isinstance(value, list):
                for i, child in enumerate(value):
                    if isinstance(child, str) and pointer.rsplit("/", 1)[-1] in ("paragraphs", "body"):
                        yield f"{pointer}/{i}", child
                    else:
                        yield from walk(child, f"{pointer}/{i}")
        yield from walk(read(path), "")
    else:
        if ext == ".pdf":
            pages = pdf_pages(path)
        elif ext in (".md", ".txt"):
            pages = path.read_text(encoding="utf-8-sig").split("\f")
        else:
            raise ValueError(f"Unsupported format: {ext}")
        for page, text in enumerate(pages, 1):
            if ext == ".pdf" and not text.strip():
                yield f"p{page}", ""
            for i, block in enumerate(re.split(r"\n\s*\n", text.strip()), 1):
                if block.strip():
                    yield (f"p{page} ¶{i}" if ext == ".pdf" else f"¶{i}"), block.strip()


def contract(result, case, extra):
    spec = case.get("output_contract", {})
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
