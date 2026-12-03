"""Read the actual inputs and preserve document and paragraph locations."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from subprocess import CalledProcessError, TimeoutExpired, run
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile
import html
import re

EXTENSIONS = {".txt", ".md", ".pdf", ".xml", ".docx", ".html", ".htm", ".json"}
INPUT_KEYS = ("materials", "material", "sources", "source", "files", "inputs",
              "paper", "document", "input_files", "source_path", "paper_path")
PATH_KEYS = ("path", "local_path", "file", "filename", "name")


def source_paths(root, case):
    listed = {}
    missing = []
    def visit(value):
        if isinstance(value, str) and len(value) < 500 and "\n" not in value:
            path = (root / value).resolve()
            if not path.is_relative_to(root) or path.suffix.lower() not in EXTENSIONS:
                return
            if path.is_file():
                listed[path] = None
            else:
                missing.append(value)
        elif isinstance(value, list):
            for item in value:
                visit(item)
        elif isinstance(value, dict):
            direct = next((value[k] for k in PATH_KEYS
                           if isinstance(value.get(k), str) and Path(value[k]).suffix.lower() in EXTENSIONS), None)
            if direct:
                visit(direct)
            else:
                for k, item in value.items():
                    if k in INPUT_KEYS or isinstance(item, (dict, list)):
                        visit(item)
            if not direct:
                for k, item in value.items():
                    if k not in INPUT_KEYS and isinstance(item, str) and k not in {"title", "name", "description"}:
                        visit(item)
    for k in INPUT_KEYS:
        visit(case.get(k))
    blocked = {"case.json", "task.md", "corpus-manifest.json", "manifest.json", "glossary.json"}
    for path in list(listed):
        if path.name.lower() in blocked:
            listed.pop(path)
    if not listed:
        for path in sorted(root.rglob("*")):
            if (path.is_file() and path.suffix.lower() in EXTENSIONS
                    and path.name.lower() not in blocked and not path.stem.lower().startswith("readme")
                    and path.resolve().is_relative_to(root)):
                listed[path.resolve()] = None
    return list(listed), list(dict.fromkeys(missing))


def clean(text):
    return " ".join(text.replace("\u00ad", "").split())


def text_blocks(text):
    for i, paragraph in enumerate(re.split(r"\n\s*\n", text.strip()), 1):
        if paragraph.strip():
            yield f"p{i}", None, clean(paragraph)


def pdf_blocks(path, notes):
    try:
        import pymupdf
    except ImportError:
        result = run(["pdftotext", "-layout", str(path), "-"], capture_output=True, check=True, timeout=60)
        for i, page in enumerate(result.stdout.decode("utf-8").split("\f"), 1):
            if not page.strip():
                if i < len(result.stdout.split(b"\f")):
                    notes.append({"kind": "unreadable_page", "page": i})
                continue
            for key, _, text in text_blocks(page):
                yield f"page{i}-{key}", i, text
        return
    with pymupdf.open(path) as doc:
        for page in doc:
            number = page.number + 1
            blocks = [b for b in page.get_text("blocks", sort=True) if b[6] == 0 and b[4].strip()]
            if sum(len(b[4].strip()) for b in blocks) < 30:
                notes.append({"kind": "sparse_text_layer", "page": number})
            middle = page.rect.width / 2
            left = [b for b in blocks if b[2] < middle + 7]
            right = [b for b in blocks if b[0] > middle - 7 and b not in left]
            if len(left) >= 2 and len(right) >= 2 and max(b[3] for b in left) > min(b[1] for b in right):
                column = set(left + right)
                spans = [b for b in blocks if b not in column]
                paired = sorted(left, key=lambda b: b[1]) + sorted(right, key=lambda b: b[1])
                top = min(b[1] for b in paired)
                bottom = max(b[3] for b in paired)
                if not any(top < b[1] < bottom for b in spans):
                    blocks = [b for b in spans if b[1] <= top] + paired + [b for b in spans if b[1] > top]
            for j, block in enumerate(blocks, 1):
                yield f"page{number}-block{j}", number, clean(block[4])


def json_blocks(data, path=()):
    if isinstance(data, dict):
        for key in ("paragraphs", "sections", "body", "passages", "pages"):
            if isinstance(data.get(key), (dict, list)) and data[key]:
                yield from json_blocks(data[key], (*path, key))
                return
        value = next((data[k] for k in ("paragraph_text", "text", "content", "body", "paragraph")
                      if isinstance(data.get(k), str) and data[k].strip()), None)
        if value:
            ident = data.get("paragraph_id") or data.get("jats_id") or data.get("id")
            pointer = "/" + "/".join(str(k).replace("~", "~0").replace("/", "~1") for k in path)
            yield str(ident or pointer), None, clean(value)
        else:
            for k, v in data.items():
                if isinstance(v, (list, dict)):
                    yield from json_blocks(v, (*path, k))
    elif isinstance(data, list):
        for i, v in enumerate(data):
            yield from json_blocks(v, (*path, i))
    elif isinstance(data, str) and data.strip():
        yield "/" + "/".join(map(str, path)), None, clean(data)


def read_source(path, notes):
    extension = path.suffix.lower()
    if extension == ".pdf":
        yield from pdf_blocks(path, notes)
    elif extension in (".xml", ".docx"):
        if extension == ".docx":
            with ZipFile(path) as doc:
                root = ET.fromstring(doc.read("word/document.xml"))
            for i, p in enumerate(root.iterfind(".//{*}p"), 1):
                text = "".join(t.text or "" for t in p.iterfind(".//{*}t"))
                if text.strip():
                    yield f"p{i}", None, clean(text)
        else:
            root = ET.parse(path).getroot()
            for i, p in enumerate(root.iter(), 1):
                if p.tag.split("}")[-1] in ("article-title", "title", "p", "td", "th", "disp-formula"):
                    text = clean("".join(p.itertext()))
                    if text:
                        yield p.get("id") or f"xml-{i}", None, text
    else:
        text = path.read_text(encoding="utf-8-sig")
        if extension == ".json":
            import json
            yield from json_blocks(json.loads(text))
        else:
            if extension in (".htm", ".html"):
                text = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", "", text, flags=re.I | re.S)
                text = re.sub(r"</(p|tr|div|h[1-6]|figcaption|li)>", "\n\n", text, flags=re.I)
                text = html.unescape(re.sub(r"<[^>]*>", "", text))
            yield from text_blocks(text)


def collect(root, case):
    paths, missing = source_paths(root, case)
    issues = [{"kind": "declared_file_missing", "path": name} for name in missing]
    docs, units = [], []
    for index, path in enumerate(paths, 1):
        doc_id = f"D{index:02d}"
        name = path.relative_to(root).as_posix()
        doc = {"id": doc_id, "path": name, "sha256": sha256(path.read_bytes()).hexdigest()}
        doc_notes = []
        try:
            duplicates = defaultdict(int)
            for anchor, page, text in read_source(path, doc_notes):
                duplicates[anchor] += 1
                uid = f"{doc_id}:{anchor}"
                if duplicates[anchor] > 1:
                    uid += f"#{duplicates[anchor]}"
                if text:
                    units.append(dict(unit_id=uid, source_id=doc_id, path=name, page=page,
                                      anchor=anchor, source=text, source_sha256=sha256(text.encode()).hexdigest()))
        except (OSError, ValueError, KeyError, ImportError, RuntimeError,
                BadZipFile, ET.ParseError, CalledProcessError, TimeoutExpired) as exc:
            doc_notes.append({"kind": "unreadable_file", "reason": str(exc)})
        doc["units"] = sum(u["source_id"] == doc_id for u in units)
        if not doc["units"] and not doc_notes:
            doc_notes.append({"kind": "no_extractable_text"})
        docs.append(doc)
        issues.extend(dict(note, path=name) for note in doc_notes)
    if not docs:
        issues.append({"kind": "no_materials"})
    return docs, units, issues
