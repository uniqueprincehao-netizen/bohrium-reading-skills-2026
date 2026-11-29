#!/usr/bin/env python3
"""Evidence-bound, two-paper literature knowledge-graph workflow.

The Agent supplies semantic extractions and alignment decisions. This program
handles deterministic evidence checks, stable IDs, graph exports, real queries,
rendering, result-contract preservation, and independent verification.
Only the Python standard library is required.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import html
import json
import math
import re
import unicodedata
import struct
import sys
import zlib
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
import xml.etree.ElementTree as ET

ENTITY_TYPES = {
    "Researcher", "Material", "Sample", "Method", "Task", "Metric",
    "Conclusion", "Dataset", "Model", "Device", "Organism", "Condition", "Other",
}
PREDICATES = {
    "uses", "compares", "outperforms", "supports", "contradicts", "measures",
    "reports_value", "applied_to", "based_on", "causes", "associated_with",
}
ASSERTION_KINDS = {"author_result", "methods", "background_citation", "speculation"}
STRENGTHS = {"direct", "indirect", "uncertain"}
POLARITIES = {"positive", "negative", "neutral"}
COLORS = {
    "Researcher": "#8e44ad", "Material": "#2471a3", "Sample": "#117a65",
    "Method": "#b9770e", "Task": "#ba4a00", "Metric": "#c0392b",
    "Conclusion": "#7d3c98", "Dataset": "#2874a6", "Model": "#1d8348",
    "Device": "#616a6b", "Organism": "#7b7d7d", "Condition": "#9a7d0a",
    "Other": "#707b7c",
}


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def load_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        if default is not None:
            return copy.deepcopy(default)
        raise FileNotFoundError(str(path))
    with path.open("r", encoding="utf-8-sig") as f:
        return json.load(f)


def dump_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write("\n")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)


def norm_ws(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def norm_name(value: Any) -> str:
    value = norm_ws(value).casefold()
    value = re.sub(r"[\s_\-–—/\\]+", "", value)
    return re.sub(r"[^\w+α-ωΑ-Ω]+", "", value, flags=re.UNICODE)


def flatten_text(value: Any) -> str:
    if isinstance(value, str):
        return norm_ws(value)
    if isinstance(value, list):
        return norm_ws(" ".join(flatten_text(x) for x in value))
    if isinstance(value, dict):
        for key in ("text", "content", "value", "paragraph"):
            if key in value:
                return flatten_text(value[key])
        return norm_ws(" ".join(flatten_text(v) for v in value.values()))
    return norm_ws(value)


def evidence_key(ev: Dict[str, Any]) -> Tuple[str, str, str]:
    return (str(ev.get("source_id", "")), str(ev.get("paragraph_id", "")), norm_ws(ev.get("quote", "")))


def dedupe_evidence(items: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out, seen = [], set()
    for item in items:
        key = evidence_key(item)
        if key not in seen:
            seen.add(key)
            out.append(dict(item))
    return out


def paragraph_index(corpus: Dict[str, Any]) -> Dict[Tuple[str, str], str]:
    index = {}
    for source in corpus.get("sources", []):
        for p in source.get("paragraphs", []):
            index[(source["source_id"], str(p["paragraph_id"]))] = p.get("text", "")
    return index


def validate_evidence(items: Any, index: Dict[Tuple[str, str], str], owner: str,
                      errors: List[Dict[str, Any]], expected_source: Optional[str] = None) -> List[Dict[str, Any]]:
    valid = []
    if not isinstance(items, list) or not items:
        errors.append({"code": "evidence_missing", "owner": owner, "message": "At least one evidence object is required."})
        return valid
    for pos, ev in enumerate(items):
        if not isinstance(ev, dict):
            errors.append({"code": "evidence_shape", "owner": owner, "message": f"Evidence {pos} is not an object."})
            continue
        sid, pid, quote = str(ev.get("source_id", "")), str(ev.get("paragraph_id", "")), norm_ws(ev.get("quote"))
        key = (sid, pid)
        if expected_source and sid != expected_source:
            errors.append({"code": "cross_source_assertion", "owner": owner, "message": f"Expected source {expected_source}, got {sid}."})
            continue
        if key not in index:
            errors.append({"code": "paragraph_unknown", "owner": owner, "message": f"Unknown source/paragraph: {sid}/{pid}."})
            continue
        if not quote:
            errors.append({"code": "quote_empty", "owner": owner, "message": "Quote is empty."})
            continue
        paragraph = index[key]
        pattern = r"\s+".join(re.escape(part) for part in quote.split())
        match = re.search(pattern, paragraph, flags=re.UNICODE)
        if not match:
            errors.append({"code": "quote_mismatch", "owner": owner, "message": f"Quote is not a continuous substring of {sid}/{pid}: {quote[:120]}"})
            continue
        clean = dict(ev)
        clean["quote"] = match.group(0)
        clean["locator_type"] = "generated_paragraph_ID" if pid.startswith("generated-") else "JATS_paragraph_ID"
        valid.append(clean)
    return valid


def manifest_sources(input_dir: Path) -> Dict[str, Dict[str, Any]]:
    path = input_dir / "corpus-manifest.json"
    if not path.exists():
        return {}
    raw = load_json(path, {})
    entries = raw if isinstance(raw, list) else raw.get("sources", raw.get("documents", []))
    result = {}
    if isinstance(entries, dict):
        entries = list(entries.values())
    for i, entry in enumerate(entries or []):
        if isinstance(entry, dict):
            sid = str(entry.get("source_id") or entry.get("id") or ("paper-a" if i == 0 else "paper-b" if i == 1 else f"paper-{i+1}"))
            result[sid] = entry
    return result


ID_KEYS = {"paragraph_id", "jats_id", "pid", "id"}
TEXT_KEYS = {"text", "content", "paragraph", "value"}


def paragraph_like(node: Any) -> bool:
    return isinstance(node, dict) and bool(ID_KEYS & node.keys()) and bool(TEXT_KEYS & node.keys())


def find_paragraph_containers(value: Any, out: List[Tuple[Dict[str, Any], List[Any]]]) -> None:
    """Recursively locate objects that own a list of paragraph-like items in aggregate files."""
    if isinstance(value, dict):
        if not paragraph_like(value):
            for key, child in value.items():
                named_text_block = bool(re.search(r"paragraph|body|content|text|records|sections", key, re.I))
                if isinstance(child, list) and child and (
                    any(paragraph_like(x) for x in child)
                    or (named_text_block and all(isinstance(x, str) for x in child))
                ):
                    out.append((value, child))
            for child in value.values():
                find_paragraph_containers(child, out)
    elif isinstance(value, list):
        for child in value:
            find_paragraph_containers(child, out)


def paragraphs_from_items(items: List[Any]) -> List[Dict[str, Any]]:
    paragraphs = []
    for i, item in enumerate(items):
        if isinstance(item, str):
            paragraphs.append({"paragraph_id": f"generated-p{i+1:04d}", "section": "not reported", "text": norm_ws(item), "generated_locator": True})
            continue
        if not isinstance(item, dict):
            continue
        text = flatten_text(item.get("text", item.get("content", item.get("paragraph", item.get("value", "")))))
        if not text:
            continue
        pid = item.get("paragraph_id", item.get("jats_id", item.get("pid", item.get("id"))))
        generated = not bool(pid)
        paragraphs.append({
            "paragraph_id": str(pid or f"generated-p{i+1:04d}"),
            "section": norm_ws(item.get("section", item.get("section_title", "not reported"))),
            "text": text,
            **({"generated_locator": True} if generated else {}),
        })
    return paragraphs


def paragraphs_from_json(raw: Dict[str, Any]) -> List[Dict[str, Any]]:
    candidates = raw.get("paragraphs") or raw.get("body_paragraphs") or raw.get("content_paragraphs")
    if candidates is None and isinstance(raw.get("body"), list):
        candidates = raw["body"]
    if candidates is None and isinstance(raw.get("document"), dict):
        return paragraphs_from_json(raw["document"])
    if candidates is not None:
        return paragraphs_from_items(candidates)
    # Unknown layout: search for any dict carrying id-like and text-like fields.
    found: List[Dict[str, Any]] = []
    def walk(node: Any) -> None:
        if isinstance(node, dict):
            id_keys = {"paragraph_id", "jats_id", "pid", "id"}
            text_keys = {"text", "content", "paragraph", "value"}
            if (id_keys & node.keys()) and (text_keys & node.keys()) and isinstance(node.get("text", node.get("content", node.get("paragraph", node.get("value")))), str):
                found.append(node)
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)
    walk(raw)
    return paragraphs_from_items(found)


def source_from_container(path: Path, ordinal: int, case: Dict[str, Any], manifest: Dict[str, Dict[str, Any]], raw: Dict[str, Any], items: List[Any]) -> Dict[str, Any]:
    sid = str(raw.get("source_id") or raw.get("id") or ("paper-a" if ordinal == 0 else "paper-b" if ordinal == 1 else f"paper-{ordinal+1}"))
    meta = manifest.get(sid, {})
    case_value = lambda key: case.get(key) if ordinal == 0 else None
    return {
        "source_id": sid,
        "doi": raw.get("doi", meta.get("doi", case_value("doi"))),
        "title": raw.get("title", meta.get("title", case_value("title"))),
        "authors": raw.get("authors", meta.get("authors", case_value("authors") or [])),
        "license": raw.get("license", meta.get("license", "not reported")),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "path": path.name,
        "paragraphs": paragraphs_from_items(items),
        "synthetic_example": bool(raw.get("synthetic_example", False)),
    }


def source_from_json(path: Path, ordinal: int, case: Dict[str, Any], manifest: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    raw = load_json(path)
    return source_from_container(path, ordinal, case, manifest, raw, paragraphs_from_json(raw))


def source_from_xml(path: Path, ordinal: int, case: Dict[str, Any], manifest: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    root = ET.parse(path).getroot()
    for element in root.iter():
        element.tag = element.tag.rsplit("}", 1)[-1]
    parent_map = {child: parent for parent in root.iter() for child in parent}
    sid = "paper-a" if ordinal == 0 else "paper-b" if ordinal == 1 else f"paper-{ordinal+1}"
    meta = manifest.get(sid, {})
    def first(xpath: str) -> str:
        node = root.find(xpath)
        return norm_ws("".join(node.itertext())) if node is not None else ""
    paragraphs = []
    for i, node in enumerate(root.findall(".//body//p")):
        text = norm_ws("".join(node.itertext()))
        if not text:
            continue
        pid = node.get("id") or node.get("{http://www.w3.org/XML/1998/namespace}id")
        section = "not reported"
        parent = parent_map.get(node)
        while parent is not None:
            if parent.tag.rsplit("}", 1)[-1] == "sec":
                title = parent.find("title")
                if title is not None:
                    section = norm_ws("".join(title.itertext()))
                    break
            parent = parent_map.get(parent)
        paragraphs.append({"paragraph_id": str(pid or f"generated-p{i+1:04d}"), "section": section, "text": text, **({"generated_locator": True} if not pid else {})})
    return {
        "source_id": sid,
        "doi": first(".//article-id[@pub-id-type='doi']") or meta.get("doi") or (case.get("doi") if ordinal == 0 else None),
        "title": first(".//article-title") or meta.get("title") or (case.get("title") if ordinal == 0 else None),
        "authors": meta.get("authors", case.get("authors", []) if ordinal == 0 else []),
        "license": meta.get("license", "not reported"),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "path": path.name,
        "paragraphs": paragraphs,
    }


def command_inspect(args: argparse.Namespace) -> int:
    input_dir, work = Path(args.input), Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    case = load_json(input_dir / "case.json", {})
    manifest = manifest_sources(input_dir)
    paths = {}
    inventory = []
    uncertainties = list(case.get("uncertainties", [])) if isinstance(case.get("uncertainties"), list) else []
    for sid, entry in manifest.items():
        rel = entry.get("path")
        if not isinstance(rel, str):
            continue
        path = input_dir / rel
        if not path.resolve().is_relative_to(input_dir.resolve()):
            continue
        if not path.is_file():
            inventory.append({"path": rel, "source_id": sid, "status": "missing"})
        elif path.suffix.lower() in (".xml", ".json") and path.name != "material.json":
            paths[path] = sid
    for pattern in ("primary-material.json", "secondary-material.json", "*material*.json", "*.xml"):
        for path in sorted(input_dir.glob(pattern)):
            if path.name != "material.json":
                paths.setdefault(path, None)

    sources = []
    def add_source(source, rel):
        source["path"] = rel
        doi = norm_ws(source.get("doi")).lower().removeprefix("https://doi.org/").removeprefix("doi:").strip()
        for idx, other in enumerate(sources):
            other_doi = norm_ws(other.get("doi")).lower().removeprefix("https://doi.org/").removeprefix("doi:").strip()
            same_id = source["source_id"] == other["source_id"]
            if same_id and doi and other_doi and doi != other_doi:
                uncertainties.append({"path": rel, "status": "source_id_conflict", "source_id": source["source_id"]})
                occupied = {s["source_id"] for s in sources}
                candidate = source["source_id"]
                suffix = 2
                while candidate in occupied:
                    candidate = f'{source["source_id"]}-{suffix}'
                    suffix += 1
                source["source_id"] = candidate
                same_id = False
            if same_id or (doi and doi == other_doi):
                if not other["paragraphs"] and source["paragraphs"]:
                    source["source_id"] = other["source_id"]
                    sources[idx] = source
                inventory.append({"path": rel, "source_id": other["source_id"], "status": "alternate_format"})
                return
        sources.append(source)
        inventory.append({"path": rel, "source_id": source["source_id"], "status": "read"})

    for ordinal, (path, sid) in enumerate(paths.items()):
        rel = path.relative_to(input_dir).as_posix()
        # Root metadata describes the primary paper only. Bind manifest data by file.
        primary = path.name == "primary-material.json" or (ordinal == 0 and path.name != "secondary-material.json")
        context = case if primary else {}
        try:
            file_meta = manifest.get(sid, {})
            fallback_id = "paper-a" if ordinal == 0 else "paper-b" if ordinal == 1 else f"paper-{ordinal+1}"
            local_manifest = {fallback_id: file_meta}
            if path.suffix.lower() == ".xml":
                source = source_from_xml(path, ordinal, context, local_manifest)
            else:
                source = source_from_json(path, ordinal, context, {**local_manifest, **({sid: file_meta} if sid else {})})
            if sid:
                source["source_id"] = sid
            add_source(source, rel)
        except (ET.ParseError, UnicodeError, ValueError, TypeError, AttributeError) as exc:
            issue = {"path": rel, "status": "unparsed", "message": str(exc)}
            inventory.append(issue)
            uncertainties.append(issue)
    aggregate = input_dir / "material.json"
    if aggregate.is_file():
        containers = []
        try:
            find_paragraph_containers(load_json(aggregate), containers)
        except (UnicodeError, ValueError) as exc:
            uncertainties.append({"path": aggregate.name, "status": "unparsed", "message": str(exc)})
        for idx, (raw, items) in enumerate(containers):
            if sources and not (raw.get("source_id") or raw.get("id") or raw.get("doi")) and paths:
                uncertainties.append({"path": aggregate.name, "status": "unresolved_identity"})
                continue
            add_source(source_from_container(aggregate, idx, case, manifest, raw, items), aggregate.name)
    for source in sources:
        if not source["paragraphs"]:
            uncertainties.append({"source_id": source["source_id"], "status": "unparsed", "message": "No body paragraphs could be extracted from the actual material."})
        for p in source["paragraphs"]:
            if p.get("generated_locator"):
                uncertainties.append({"source_id": source["source_id"], "paragraph_id": p["paragraph_id"], "status": "generated_locator", "message": "The source had no JATS ID; this is explicitly a generated locator, not a PDF page."})
    for pdf in input_dir.glob("*.pdf"):
        uncertainties.append({"path": pdf.name, "status": "pdf_not_parsed_by_stdlib", "message": "Use the runtime PDF text/OCR tool and supply actual extracted paragraphs; do not invent page numbers."})
    if len(sources) < 2:
        uncertainties.append({"status": "material_missing", "message": "Fewer than two independent papers were found; cross-paper alignment is partial or impossible."})
    usable = sum(bool(s["paragraphs"]) for s in sources)
    status = "inspected" if usable >= 2 else "partial"
    corpus = {"status": status, "files": inventory, "schema_version": "literature-corpus/1.0", "case_id": case.get("case_id"), "sources": sources, "uncertainties": uncertainties, "created_at": now()}
    dump_json(work / "corpus.json", corpus)
    template = {"documents": [{"source_id": s["source_id"], "entities": [], "relations": []} for s in sources], "uncertainties": uncertainties}
    dump_json(work / "extraction_template.json", template)
    dump_json(work / "alignment_template.json", {"decisions": []})
    dump_json(work / "queries_template.json", {"queries": [
        {"query_id": "q1", "query_type": "entity_evidence", "question": "Replace with a real question", "target": "ENTITY_NAME"},
        {"query_id": "q2", "query_type": "compare_sources", "question": "Replace with a cross-paper question", "target": "ENTITY_NAME"},
        {"query_id": "q3", "query_type": "unresolved", "question": "Replace with a boundary question", "target": "ENTITY_NAME", "conditions": "UNREPORTED_CONDITION"},
    ]})
    print(json.dumps({"status": status, "files": inventory, "case_id": case.get("case_id"), "sources": [{"source_id": s["source_id"], "paragraphs": len(s["paragraphs"]), "doi": s["doi"]} for s in sources], "uncertainties": len(uncertainties), "corpus": str(work / 'corpus.json')}, ensure_ascii=False, indent=2))
    return 0


class UnionFind:
    def __init__(self, items: Iterable[str]):
        self.parent = {x: x for x in items}
    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        if self.parent[x] != x:
            self.parent[x] = self.find(self.parent[x])
        return self.parent[x]
    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def next_id(prefix: str, used: set[str]) -> str:
    n = 1
    while f"{prefix}{n:06d}" in used:
        n += 1
    value = f"{prefix}{n:06d}"
    used.add(value)
    return value


def export_graphml(path: Path, graph: Dict[str, Any]) -> None:
    root = ET.Element("graphml", xmlns="http://graphml.graphdrawing.org/xmlns")
    for key, domain in {"canonical_name": "node", "entity_type": "node", "evidence_json": "all",
                        "predicate": "edge", "source_id": "edge", "conditions": "edge", "value_json": "edge",
                        "assertion_kind": "edge", "evidence_strength": "edge", "polarity": "edge"}.items():
        ET.SubElement(root, "key", {"id": key, "for": domain, "attr.name": key, "attr.type": "string"})
    g = ET.SubElement(root, "graph", id="literature_graph", edgedefault="directed")
    for node in graph.get("nodes", []):
        n = ET.SubElement(g, "node", id=node["node_id"])
        for key in ("canonical_name", "entity_type"):
            ET.SubElement(n, "data", key=key).text = str(node.get(key, ""))
        ET.SubElement(n, "data", key="evidence_json").text = json.dumps(node.get("evidence", []), ensure_ascii=False)
    for edge in graph.get("edges", []):
        e = ET.SubElement(g, "edge", id=edge["edge_id"], source=edge["subject_id"], target=edge["object_id"])
        for key in ("predicate", "source_id", "conditions", "assertion_kind", "evidence_strength", "polarity"):
            ET.SubElement(e, "data", key=key).text = str(edge.get(key, ""))
        ET.SubElement(e, "data", key="value_json").text = json.dumps(edge.get("value"), ensure_ascii=False)
        ET.SubElement(e, "data", key="evidence_json").text = json.dumps(edge.get("evidence", []), ensure_ascii=False)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def export_jsonld(path: Path, graph: Dict[str, Any]) -> None:
    from urllib.parse import quote
    scope = quote(str(graph.get("case_id") or "corpus"), safe="")
    iri = lambda local: f"urn:literature-graph:{scope}:{quote(str(local), safe='')}"
    records = []
    for node in graph.get("nodes", []):
        records.append({**node, "@id": iri(node["node_id"]), "@type": "Entity"})
    for edge in graph.get("edges", []):
        records.append({**edge, "@id": iri(edge["edge_id"]), "@type": "Relation",
                        "subject": {"@id": iri(edge["subject_id"])},
                        "object": {"@id": iri(edge["object_id"])}})
    data = {"@context": {"@vocab": "urn:literature-graph:vocab:"}, "@graph": records}
    dump_json(path, data)


def export_markdown(path: Path, graph: Dict[str, Any]) -> None:
    lines = ["# 文献知识图谱（可读导出）", "", "定位均为 JATS 段落 ID，不是 PDF 页码。", "", "## 节点", "", "| ID | 类型 | 规范名 | 来源 | 原文证据 |", "|---|---|---|---|---|"]
    for n in graph.get("nodes", []):
        ev = "<br>".join(f"{e['source_id']}/{e['paragraph_id']}: {e['quote']}" for e in n.get("evidence", []))
        lines.append(f"| {n['node_id']} | {n['entity_type']} | {n['canonical_name']} | {', '.join(n.get('sources', []))} | {ev} |")
    lines += ["", "## 关系", "", "| ID | 主语 | 谓词 | 宾语 | 来源 | 条件 | 值 | 证据 |", "|---|---|---|---|---|---|---|---|"]
    names = {n["node_id"]: n["canonical_name"] for n in graph.get("nodes", [])}
    for e in graph.get("edges", []):
        ev = "<br>".join(f"{x['source_id']}/{x['paragraph_id']}: {x['quote']}" for x in e.get("evidence", []))
        value = json.dumps(e.get("value"), ensure_ascii=False)
        lines.append(f"| {e['edge_id']} | {names.get(e['subject_id'], e['subject_id'])} | {e['predicate']} | {names.get(e['object_id'], e['object_id'])} | {e['source_id']} | {e.get('conditions','')} | {value} | {ev} |")
    lines += ["", "## 对齐与冲突", "", "```json", json.dumps({"decisions": graph.get("alignment_decisions", []), "conflicts": graph.get("conflicts", [])}, ensure_ascii=False, indent=2), "```", ""]
    write_text(path, "\n".join(lines))


def value_supported(value, evidence):
    """Match a source-reported quantity as a token; preserve unit case (mW vs MW)."""
    if isinstance(value, dict):
        number = value.get("number", value.get("value"))
        unit = str(value.get("unit") or "")
    else:
        number, unit = value, ""
    if number is None or str(number).strip() == "":
        return False
    raw = str(number).strip()
    number_pattern = re.escape(raw)
    if re.fullmatch(r"[+-]?\d+(?:\.0+)?", raw):
        number_pattern = re.escape(str(int(raw.split(".")[0]))) + r"(?:\.0+)?"
    norm = lambda s: unicodedata.normalize("NFKC", str(s)).replace("−", "-").replace("μ", "µ")
    unit = norm(unit)
    unit_pattern = r"(?:%|percent\b|per cent\b)" if unit == "%" else re.escape(unit)
    pattern = rf"(?<![\w.+\-]){number_pattern}(?!\d|\.\d)\s*{unit_pattern}(?![\w/])"
    return any(re.search(pattern, norm(e["quote"])) for e in evidence)


def command_build(args: argparse.Namespace) -> int:
    input_dir, work, out = Path(args.input), Path(args.work), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    case = load_json(input_dir / "case.json", {})
    corpus = load_json(work / "corpus.json")
    extractions = load_json(work / "extractions.json")
    alignment = load_json(work / "alignment.json", {"decisions": []})
    previous = load_json(work / "previous_graph.json", {"nodes": [], "edges": []})
    index = paragraph_index(corpus)
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    entities: Dict[str, Dict[str, Any]] = {}
    relations: List[Dict[str, Any]] = []
    source_ids = {s["source_id"] for s in corpus.get("sources", [])}
    readable = {s["source_id"] for s in corpus.get("sources", []) if s["paragraphs"]}
    if len(readable) < 2:
        errors.append({"code": "cross_paper_material_missing", "owner": "corpus",
                       "message": "Fewer than two independently identifiable papers contain readable paragraphs."})
    represented = {d.get("source_id") for d in extractions.get("documents", []) if d.get("entities")}
    for sid in sorted(readable - represented):
        errors.append({"code": "extraction_missing", "owner": sid, "message": "No entities supplied for this source."})
    for doc in extractions.get("documents", []):
        sid = doc.get("source_id")
        if sid not in source_ids:
            errors.append({"code": "source_unknown", "owner": str(sid), "message": "Extraction source is absent from corpus."})
            continue
        for ent in doc.get("entities", []):
            lid = str(ent.get("local_id", ""))
            if not lid or lid in entities:
                errors.append({"code": "local_id_invalid", "owner": lid or sid, "message": "local_id is empty or duplicated."})
                continue
            error_count = len(errors)
            if ent.get("type") not in ENTITY_TYPES:
                errors.append({"code": "entity_type_invalid", "owner": lid, "message": str(ent.get("type"))})
            ev = validate_evidence(ent.get("evidence"), index, lid, errors, sid)
            if not ev or len(errors) != error_count:
                continue
            clean = dict(ent, source_id=sid, evidence=ev)
            entities[lid] = clean
        for ri, rel in enumerate(doc.get("relations", [])):
            owner = f"{sid}:relation-{ri+1}"
            before = len(errors)
            if rel.get("predicate") not in PREDICATES:
                errors.append({"code": "predicate_invalid", "owner": owner, "message": str(rel.get("predicate"))})
            if rel.get("assertion_kind", "author_result") not in ASSERTION_KINDS:
                errors.append({"code": "assertion_kind_invalid", "owner": owner, "message": str(rel.get("assertion_kind"))})
            if rel.get("evidence_strength", "direct") not in STRENGTHS:
                errors.append({"code": "strength_invalid", "owner": owner, "message": str(rel.get("evidence_strength"))})
            if rel.get("polarity", "positive") not in POLARITIES:
                errors.append({"code": "polarity_invalid", "owner": owner, "message": str(rel.get("polarity"))})
            if rel.get("subject_local_id") not in entities or rel.get("object_local_id") not in entities:
                errors.append({"code": "relation_endpoint_unknown", "owner": owner, "message": "Subject or object local_id is not an extracted entity."})
            ev = validate_evidence(rel.get("evidence"), index, owner, errors, sid)
            local_ids = [rel.get("subject_local_id"), rel.get("object_local_id")]
            if any(lid in entities and entities[lid]["source_id"] != sid for lid in local_ids):
                errors.append({"code": "relation_endpoint_source", "owner": owner,
                               "message": "Use this paper's local entities before cross-paper alignment."})
            if rel.get("predicate") == "reports_value" and not value_supported(rel.get("value"), ev):
                errors.append({"code": "value_not_in_quote", "owner": owner,
                               "message": "The stated measurement and unit must occur together in a cited passage."})
            if len(errors) > before:
                continue
            relations.append(dict(rel, source_id=sid, evidence=ev, extraction_owner=owner))
    uf = UnionFind(entities)
    valid_decisions = []
    for di, decision in enumerate(alignment.get("decisions", [])):
        ids = decision.get("local_ids", [])
        owner = f"alignment-{di+1}"
        if decision.get("decision") not in {"merge", "keep_distinct"} or len(ids) < 2 or any(x not in entities for x in ids):
            errors.append({"code": "alignment_invalid", "owner": owner, "message": "Decision needs merge/keep_distinct and at least two known local_ids."})
            continue
        ev = validate_evidence(decision.get("evidence"), index, owner, errors)
        clean = dict(decision, evidence=ev, decision_id=f"A{di+1:06d}")
        supplied_sources = {entry["source_id"] for entry in ev}
        if not {entities[lid]["source_id"] for lid in ids} <= supplied_sources or not norm_ws(decision.get("rationale")):
            errors.append({"code": "alignment_evidence_incomplete", "owner": owner,
                           "message": "Each contributing source and an explicit rationale are required."})
            continue
        if decision.get("decision") == "merge":
            types = {entities[x].get("type") for x in ids}
            if len(types) != 1:
                errors.append({"code": "merge_type_conflict", "owner": owner, "message": f"Cannot merge different entity types: {sorted(types)}"})
                continue
            for x in ids[1:]:
                uf.union(ids[0], x)
        valid_decisions.append(clean)
    groups: Dict[str, List[str]] = defaultdict(list)
    for lid in entities:
        groups[uf.find(lid)].append(lid)
    canonical_override = {}
    for d in valid_decisions:
        if d["decision"] == "merge" and d.get("canonical_name"):
            canonical_override[uf.find(d["local_ids"][0])] = d["canonical_name"]
    old_nodes = list(previous.get("nodes", []))
    used_node_ids = {n.get("node_id") for n in old_nodes}
    nodes, local_to_node = [], {}
    for root in sorted(groups):
        members = sorted(groups[root])
        old = next((n for n in old_nodes if set(members) & set(n.get("local_ids", []))), None)
        node_id = old.get("node_id") if old else next_id("E", used_node_ids)
        if old:
            used_node_ids.add(node_id)
        first = entities[members[0]]
        evidence, mentions, aliases = [], [], set()
        for lid in members:
            ent = entities[lid]
            evidence.extend(ent["evidence"])
            aliases.add(ent.get("name", ""))
            aliases.update(ent.get("aliases", []))
            mentions.append({"source_id": ent["source_id"], "local_id": lid, "surface_form": ent.get("name"), "aliases": ent.get("aliases", []), "evidence": ent["evidence"]})
        node = {
            "node_id": node_id,
            "canonical_name": canonical_override.get(root, first.get("name")),
            "entity_type": first.get("type"),
            "aliases": sorted(x for x in aliases if norm_ws(x)),
            "local_ids": members,
            "sources": sorted({entities[x]["source_id"] for x in members}),
            "source_mentions": mentions,
            "evidence": dedupe_evidence(evidence),
            "provenance": "explicit_agent_extraction_and_alignment",
        }
        nodes.append(node)
        for lid in members:
            local_to_node[lid] = node_id
    old_edges = list(previous.get("edges", []))
    used_edge_ids = {e.get("edge_id") for e in old_edges}
    def edge_fingerprint(e: Dict[str, Any]) -> str:
        raw = [e.get("local_subject_id"), e.get("predicate"), e.get("local_object_id"), e.get("source_id"), norm_ws(e.get("conditions")), json.dumps(e.get("value"), sort_keys=True, ensure_ascii=False), sorted(evidence_key(x) for x in e.get("evidence", []))]
        return hashlib.sha256(json.dumps(raw, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    old_edge_map = {edge_fingerprint(e): e for e in old_edges}
    edges = []
    for rel in relations:
        sl, ol = rel.get("subject_local_id"), rel.get("object_local_id")
        if sl not in local_to_node or ol not in local_to_node or not rel.get("evidence"):
            continue
        clean = {
            "local_subject_id": sl, "local_object_id": ol,
            "subject_id": local_to_node[sl], "predicate": rel["predicate"], "object_id": local_to_node[ol],
            "source_id": rel["source_id"], "paragraph_ids": sorted({x["paragraph_id"] for x in rel["evidence"]}),
            "conditions": norm_ws(rel.get("conditions")) or "not reported",
            "value": rel.get("value"), "assertion_kind": rel.get("assertion_kind", "author_result"),
            "evidence_strength": rel.get("evidence_strength", "direct"), "polarity": rel.get("polarity", "positive"),
            "evidence": rel["evidence"],
        }
        old = old_edge_map.get(edge_fingerprint(clean))
        clean["edge_id"] = old.get("edge_id") if old else next_id("R", used_edge_ids)
        if old:
            used_edge_ids.add(clean["edge_id"])
        if clean["conditions"] == "not reported":
            warnings.append({"code": "conditions_not_reported", "owner": clean["edge_id"], "message": "Conditions are not reported; do not infer defaults."})
        edges.append(clean)
    conflicts = []
    by_triple = defaultdict(list)
    for edge in edges:
        key = (edge["subject_id"], edge["predicate"], edge["object_id"], norm_name(edge["conditions"]))
        by_triple[key].append(edge)
    for key, members in by_triple.items():
        values = {json.dumps(e.get("value"), sort_keys=True, ensure_ascii=False) for e in members}
        polarities = {e["polarity"] for e in members}
        if len(members) > 1 and (len(values) > 1 or len(polarities) > 1):
            conflicts.append({"conflict_type": "incompatible_assertions", "edge_ids": [e["edge_id"] for e in members], "conditions": members[0]["conditions"], "status": "preserved_both_sides"})
    for d in valid_decisions:
        if d["decision"] == "keep_distinct":
            conflicts.append({"conflict_type": "keep_distinct", "decision_id": d["decision_id"], "local_ids": d["local_ids"], "rationale": d.get("rationale"), "evidence": d["evidence"]})
    old_node_ids = {n.get("node_id") for n in old_nodes}
    old_edge_ids = {e.get("edge_id") for e in old_edges}
    new_node_ids = {n["node_id"] for n in nodes}
    new_edge_ids = {e["edge_id"] for e in edges}
    change_records = [
        {"change_type": "nodes_preserved", "count": len(old_node_ids & new_node_ids), "ids": sorted(old_node_ids & new_node_ids)},
        {"change_type": "edges_preserved", "count": len(old_edge_ids & new_edge_ids), "ids": sorted(old_edge_ids & new_edge_ids)},
        {"change_type": "nodes_added", "count": len(new_node_ids - old_node_ids), "ids": sorted(new_node_ids - old_node_ids)},
        {"change_type": "edges_added", "count": len(new_edge_ids - old_edge_ids), "ids": sorted(new_edge_ids - old_edge_ids)},
        {"change_type": "merge_decisions", "count": sum(d["decision"] == "merge" for d in valid_decisions)},
        {"change_type": "conflicts_preserved", "count": len(conflicts)},
    ]
    missing_old = sorted((old_node_ids - new_node_ids) | (old_edge_ids - new_edge_ids))
    if missing_old:
        errors.append({"code": "incremental_id_lost", "owner": "build", "message": f"Previous IDs missing after rebuild: {missing_old}"})
    uncertainties = list(corpus.get("uncertainties", [])) + list(extractions.get("uncertainties", [])) + [{"code": e["code"], "owner": e["owner"], "message": e["message"]} for e in errors] + [{"code": w["code"], "owner": w["owner"], "message": w["message"]} for w in warnings]
    sources = [{k: v for k, v in s.items() if k != "paragraphs"} for s in corpus.get("sources", [])]
    graph = {"schema_version": "evidence-bound-literature-graph/1.0", "case_id": case.get("case_id"), "created_at": now(), "sources": sources, "nodes": nodes, "edges": edges, "alignment_decisions": valid_decisions, "conflicts": conflicts, "uncertainties": uncertainties, "change_records": change_records, "status": "partial" if errors else "success"}
    dump_json(out / "graph.json", graph)
    export_graphml(out / "graph.graphml", graph)
    export_jsonld(out / "graph.jsonld", graph)
    export_markdown(out / "graph.md", graph)
    dump_json(out / "alignment_decisions.json", {"decisions": valid_decisions, "synthetic_example": bool(extractions.get("synthetic_example"))})
    report = {"status": "error" if errors else "success", "errors": errors, "warnings": warnings, "counts": {"sources": len(sources), "nodes": len(nodes), "edges": len(edges), "alignment_decisions": len(valid_decisions), "conflicts": len(conflicts)}, "checked_at": now()}
    dump_json(out / "validation_report.json", report)
    write_text(out / "change_log.md", "# 变更记录\n\n```json\n" + json.dumps(change_records, ensure_ascii=False, indent=2) + "\n```\n")
    write_text(out / "uncertainties.md", "# 不确定性与未报告项\n\n" + ("\n".join(f"- **{u.get('code', u.get('status', 'uncertain'))}** ({u.get('source_id', u.get('owner', 'corpus'))}): {u.get('message', u.get('topic', u.get('quote', '')))}" for u in uncertainties) or "- 无") + "\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 2 if errors else 0


def resolve_node(graph: Dict[str, Any], value: Any) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
    text = norm_ws(value)
    nodes = graph.get("nodes", [])
    exact_id = [n for n in nodes if n["node_id"] == text]
    if exact_id:
        return exact_id[0], []
    needle = norm_name(text)
    matches = []
    for n in nodes:
        names = [n.get("canonical_name", "")] + n.get("aliases", [])
        names += [m.get("surface_form", "") for m in n.get("source_mentions", [])]
        if any(norm_name(name) == needle for name in names):
            matches.append(n)
    return (matches[0], []) if len(matches) == 1 else (None, matches)


def make_subgraph(graph: Dict[str, Any], node_ids: set[str], edge_ids: set[str]) -> Dict[str, Any]:
    return {"nodes": [n for n in graph.get("nodes", []) if n["node_id"] in node_ids], "edges": [e for e in graph.get("edges", []) if e["edge_id"] in edge_ids]}


def command_query(args: argparse.Namespace) -> int:
    work, out = Path(args.work), Path(args.out)
    graph = load_json(out / "graph.json")
    specs = load_json(work / "queries.json").get("queries", [])
    nodes = {n["node_id"]: n for n in graph.get("nodes", [])}
    edges = {e["edge_id"]: e for e in graph.get("edges", [])}
    results = []
    for qi, spec in enumerate(specs):
        qid = str(spec.get("query_id") or f"q{qi+1}")
        qtype = spec.get("query_type")
        base = {"query_id": qid, "query_type": qtype, "question": spec.get("question", ""), "executed": True, "status": "success", "result": None, "result_subgraph": {"nodes": [], "edges": []}, "evidence": [], "uncertainties": []}
        matched_nodes: List[Dict[str, Any]] = []
        matched_edges: List[Dict[str, Any]] = []
        if qtype in {"entity_evidence", "compare_sources", "unresolved"}:
            node, ambiguous = resolve_node(graph, spec.get("target"))
            if not node:
                base["status"] = "ambiguous" if ambiguous else "no_result"
                base["uncertainties"] = [{"message": "Target is ambiguous; candidates require disambiguation." if ambiguous else "Target is not present in the graph.", "candidates": [{"node_id": n["node_id"], "canonical_name": n["canonical_name"]} for n in ambiguous]}]
                results.append(base)
                continue
            matched_nodes = [node]
            connected = [e for e in graph.get("edges", []) if node["node_id"] in {e["subject_id"], e["object_id"]}]
            if qtype == "entity_evidence":
                base["result"] = {"node": node, "connected_edge_ids": [e["edge_id"] for e in connected]}
            elif qtype == "compare_sources":
                relevant = [e for e in connected if e["predicate"] in {"reports_value", "measures", "supports", "contradicts"}]
                groups = []
                for e in relevant:
                    groups.append({"source_id": e["source_id"], "edge_id": e["edge_id"], "subject_id": e["subject_id"], "predicate": e["predicate"], "object_id": e["object_id"], "conditions": e["conditions"], "value": e.get("value"), "assertion_kind": e["assertion_kind"], "evidence": e["evidence"]})
                matched_edges = relevant
                base["result"] = {"target_node_id": node["node_id"], "source_assertions": groups, "synthesis": "Assertions remain source- and condition-specific; no cross-paper numerical aggregation is performed."}
                if not groups:
                    base["status"] = "no_result"
            else:
                condition = norm_name(spec.get("conditions"))
                relevant = [e for e in connected if condition and condition in norm_name(e.get("conditions"))]
                uncertainties = [u for u in graph.get("uncertainties", []) if condition and condition in norm_name(json.dumps(u, ensure_ascii=False))]
                if relevant:
                    matched_edges = relevant
                    base["result"] = {"matching_assertions": relevant}
                else:
                    base["status"] = "unresolved"
                    base["result"] = {"answer": "not reported / cannot be determined under the requested condition", "matching_uncertainties": uncertainties}
                    base["uncertainties"] = uncertainties or [{"message": "No assertion with the requested condition is present; absence from this graph is not proof of nonexistence."}]
        elif qtype == "relations":
            direction = spec.get("direction", "out")
            subject = spec.get("subject")
            target = spec.get("target")
            sn = sa = None
            tn = ta = None
            if subject:
                sn, sa = resolve_node(graph, subject)
            if target:
                tn, ta = resolve_node(graph, target)
            if (subject and not sn) or (target and not tn):
                base["status"] = "ambiguous" if sa or ta else "no_result"
                base["uncertainties"] = [{"candidates": [n["node_id"] for n in (sa or ta)]}]
            else:
                for e in graph.get("edges", []):
                    if spec.get("predicate") and e["predicate"] != spec["predicate"]:
                        continue
                    ok = True
                    if sn:
                        ok = e["subject_id"] == sn["node_id"] if direction == "out" else e["object_id"] == sn["node_id"] if direction == "in" else sn["node_id"] in {e["subject_id"], e["object_id"]}
                    if tn:
                        ok = ok and tn["node_id"] in {e["subject_id"], e["object_id"]}
                    if ok:
                        matched_edges.append(e)
                matched_nodes = [nodes[x] for x in {v for e in matched_edges for v in (e["subject_id"], e["object_id"])}]
                base["result"] = {"edge_ids": [e["edge_id"] for e in matched_edges], "relations": matched_edges}
                if not matched_edges:
                    base["status"] = "no_result"
        elif qtype == "path":
            source, amb_s = resolve_node(graph, spec.get("source"))
            target, amb_t = resolve_node(graph, spec.get("target"))
            if not source or not target:
                base["status"] = "ambiguous" if amb_s or amb_t else "no_result"
                base["uncertainties"] = [{"message": "Path endpoint missing or ambiguous.", "source_candidates": [n["node_id"] for n in amb_s], "target_candidates": [n["node_id"] for n in amb_t]}]
            else:
                adjacency = defaultdict(list)
                for e in graph.get("edges", []):
                    adjacency[e["subject_id"]].append((e["object_id"], e["edge_id"]))
                    adjacency[e["object_id"]].append((e["subject_id"], e["edge_id"]))
                queue = deque([source["node_id"]])
                prev = {source["node_id"]: None}
                found = False
                while queue and not found:
                    cur = queue.popleft()
                    for nxt, eid in sorted(adjacency[cur]):
                        if nxt in prev:
                            continue
                        prev[nxt] = (cur, eid)
                        if nxt == target["node_id"]:
                            found = True
                            break
                        depth = 0
                        p = nxt
                        while prev.get(p):
                            depth += 1
                            p = prev[p][0]
                        if depth < min(int(spec.get("max_depth", 4)), 6):
                            queue.append(nxt)
                if target["node_id"] not in prev:
                    base["status"] = "no_result"
                    base["result"] = {"path": []}
                else:
                    path_nodes, path_edges, cur = [], [], target["node_id"]
                    while cur is not None:
                        path_nodes.append(cur)
                        if prev[cur] is not None:
                            path_edges.append(prev[cur][1])
                            cur = prev[cur][0]
                        else:
                            cur = None
                    path_nodes.reverse(); path_edges.reverse()
                    matched_nodes = [nodes[x] for x in path_nodes]
                    matched_edges = [edges[x] for x in path_edges]
                    base["result"] = {"node_path": path_nodes, "edge_path": path_edges, "interpretation": "This is an evidenced graph path, not an additional causal claim."}
        elif qtype == "conflicts":
            conflicts = graph.get("conflicts", [])
            edge_ids = {x for c in conflicts for x in c.get("edge_ids", [])}
            matched_edges = [edges[x] for x in edge_ids if x in edges]
            matched_nodes = [nodes[x] for x in {v for e in matched_edges for v in (e["subject_id"], e["object_id"])}]
            base["result"] = {"conflicts": conflicts}
            if not conflicts:
                base["status"] = "no_result"
        else:
            base["executed"] = False
            base["status"] = "invalid_query"
            base["uncertainties"] = [{"message": f"Unsupported query_type: {qtype}"}]
        node_ids = {n["node_id"] for n in matched_nodes} | {v for e in matched_edges for v in (e["subject_id"], e["object_id"])}
        edge_ids = {e["edge_id"] for e in matched_edges}
        base["result_subgraph"] = make_subgraph(graph, node_ids, edge_ids)
        evidence = []
        for n in matched_nodes:
            evidence.extend(n.get("evidence", []))
        for e in matched_edges:
            evidence.extend(e.get("evidence", []))
        base["evidence"] = dedupe_evidence(evidence)
        results.append(base)
    payload = {"schema_version": "executed-literature-queries/1.0", "case_id": graph.get("case_id"), "executed_at": now(), "queries": results, "count": len(results), "synthetic_example": bool(load_json(work / "queries.json").get("synthetic_example"))}
    dump_json(out / "query_results.json", payload)
    print(json.dumps({"queries_executed": sum(r["executed"] for r in results), "statuses": [r["status"] for r in results], "output": str(out / 'query_results.json')}, ensure_ascii=False, indent=2))
    return 0 if len(results) >= 3 else 2


def layout_graph(graph: Dict[str, Any], width: int = 1400, height: int = 900) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    nodes = list(graph.get("nodes", []))[:40]
    ids = {n["node_id"] for n in nodes}
    cx, cy, radius = width / 2, height / 2 + 20, min(width, height) * 0.36
    positions = {}
    for i, node in enumerate(nodes):
        angle = -math.pi / 2 + 2 * math.pi * i / max(1, len(nodes))
        positions[node["node_id"]] = (cx + radius * math.cos(angle), cy + radius * math.sin(angle))
    return nodes, [e for e in graph.get("edges", []) if e["subject_id"] in ids and e["object_id"] in ids], positions


def png_chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack("!I", len(data)) + kind + data + struct.pack("!I", zlib.crc32(kind + data) & 0xffffffff)


def fallback_png(path: Path, graph: Dict[str, Any], nodes: List[Dict[str, Any]], edges: List[Dict[str, Any]], pos: Dict[str, Tuple[float, float]], width: int, height: int) -> None:
    pixels = bytearray([255]) * (width * height * 3)
    def pixel(x: int, y: int, color: Tuple[int, int, int]) -> None:
        if 0 <= x < width and 0 <= y < height:
            i = (y * width + x) * 3
            pixels[i:i+3] = bytes(color)
    def line(x0: int, y0: int, x1: int, y1: int, color: Tuple[int, int, int]) -> None:
        dx, sx, dy, sy = abs(x1-x0), 1 if x0 < x1 else -1, -abs(y1-y0), 1 if y0 < y1 else -1
        err = dx + dy
        while True:
            pixel(x0, y0, color)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy: err += dy; x0 += sx
            if e2 <= dx: err += dx; y0 += sy
    def rect(x0: int, y0: int, x1: int, y1: int, color: Tuple[int, int, int]) -> None:
        for y in range(max(0, y0), min(height, y1)):
            for x in range(max(0, x0), min(width, x1)):
                pixel(x, y, color)
    for e in edges:
        x0, y0 = pos[e["subject_id"]]; x1, y1 = pos[e["object_id"]]
        line(int(x0), int(y0), int(x1), int(y1), (130, 140, 150))
    for n in nodes:
        x, y = pos[n["node_id"]]
        color = COLORS.get(n["entity_type"], "#707b7c").lstrip("#")
        rgb = tuple(int(color[i:i+2], 16) for i in (0, 2, 4))
        rect(int(x-40), int(y-14), int(x+40), int(y+14), rgb)
        for d in range(-40, 41):
            pixel(int(x+d), int(y-14), (30, 30, 30)); pixel(int(x+d), int(y+13), (30, 30, 30))
    raw = b"".join(b"\x00" + bytes(pixels[y*width*3:(y+1)*width*3]) for y in range(height))
    data = b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", struct.pack("!2I5B", width, height, 8, 2, 0, 0, 0)) + png_chunk(b"IDAT", zlib.compress(raw, 6)) + png_chunk(b"IEND", b"")
    path.write_bytes(data)


def command_render(args: argparse.Namespace) -> int:
    out = Path(args.out)
    graph = load_json(out / "graph.json")
    width, height = 1400, 900
    nodes, edges, pos = layout_graph(graph, width, height)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">', '<defs><marker id="arrow" markerWidth="10" markerHeight="10" refX="9" refY="3" orient="auto"><path d="M0,0 L0,6 L9,3 z" fill="#65727e"/></marker></defs>', '<rect width="100%" height="100%" fill="#ffffff"/>', '<text x="30" y="38" font-family="Arial,sans-serif" font-size="24" fill="#17202a">Evidence-bound literature knowledge graph</text>', '<text x="30" y="62" font-family="Arial,sans-serif" font-size="13" fill="#566573">Directed relations; every node and edge is traceable in graph.json. JATS IDs are not PDF pages.</text>']
    for e in edges:
        x0, y0 = pos[e["subject_id"]]; x1, y1 = pos[e["object_id"]]
        parts.append(f'<line x1="{x0:.1f}" y1="{y0:.1f}" x2="{x1:.1f}" y2="{y1:.1f}" stroke="#85929e" stroke-width="1.4" marker-end="url(#arrow)"><title>{html.escape(e["edge_id"] + " " + e["predicate"] + " | " + e["source_id"] + " | " + e["conditions"])}</title></line>')
        mx, my = (x0+x1)/2, (y0+y1)/2
        parts.append(f'<text x="{mx:.1f}" y="{my:.1f}" font-family="Arial,sans-serif" font-size="10" fill="#7b241c">{html.escape(e["predicate"])}</text>')
    for n in nodes:
        x, y = pos[n["node_id"]]
        label = n["canonical_name"]
        label = label if len(label) <= 22 else label[:21] + "…"
        color = COLORS.get(n["entity_type"], COLORS["Other"])
        parts.append(f'<g><rect x="{x-65:.1f}" y="{y-24:.1f}" width="130" height="48" rx="8" fill="{color}" stroke="#1b2631"/><text x="{x:.1f}" y="{y-3:.1f}" text-anchor="middle" font-family="Arial,sans-serif" font-size="11" fill="#ffffff">{html.escape(label)}</text><text x="{x:.1f}" y="{y+14:.1f}" text-anchor="middle" font-family="monospace" font-size="10" fill="#ffffff">{n["node_id"]}</text><title>{html.escape(n["entity_type"] + " | " + ", ".join(n.get("sources", [])))}</title></g>')
    parts.append('</svg>')
    write_text(out / "graph.svg", "\n".join(parts))
    rendered_with = "stdlib"
    try:
        from PIL import Image, ImageDraw
        image = Image.new("RGB", (width, height), "white")
        draw = ImageDraw.Draw(image)
        draw.text((30, 20), "Evidence-bound literature knowledge graph", fill="#17202a")
        for e in edges:
            p0, p1 = pos[e["subject_id"]], pos[e["object_id"]]
            draw.line([p0, p1], fill="#85929e", width=2)
            ang = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
            tip = (p1[0] - 70 * math.cos(ang), p1[1] - 24 * math.sin(ang))
            left = (tip[0] - 12 * math.cos(ang - 0.4), tip[1] - 12 * math.sin(ang - 0.4))
            right = (tip[0] - 12 * math.cos(ang + 0.4), tip[1] - 12 * math.sin(ang + 0.4))
            draw.polygon([tip, left, right], fill="#85929e")
            mx = (p0[0] + p1[0]) / 2
            my = (p0[1] + p1[1]) / 2
            draw.text((mx, my), e["predicate"], fill="#7b241c")
        for n in nodes:
            x, y = pos[n["node_id"]]
            draw.rounded_rectangle((x - 65, y - 24, x + 65, y + 24), radius=8, fill=COLORS.get(n["entity_type"], COLORS["Other"]), outline="#1b2631")
            draw.text((x - 58, y - 18), n["node_id"], fill="white")
            draw.text((x - 58, y + 2), n["canonical_name"][:20], fill="white")
        image.save(out / "graph.png", format="PNG")
        rendered_with = "Pillow"
    except ImportError:
        fallback_png(out / "graph.png", graph, nodes, edges, pos, width, height)
    dump_json(out / "render_report.json", {"status": "success", "svg": "graph.svg", "png": "graph.png", "png_renderer": rendered_with, "nodes_rendered": len(nodes), "edges_rendered": len(edges), "truncated": len(graph.get("nodes", [])) > len(nodes)})
    print(json.dumps({"status": "rendered", "png_renderer": rendered_with, "nodes": len(nodes), "edges": len(edges)}, ensure_ascii=False))
    return 0


def contract_fields(contract: Any) -> Dict[str, Any]:
    if isinstance(contract, list):
        return {str(x.get("name")) if isinstance(x, dict) else str(x): x for x in contract}
    if not isinstance(contract, dict):
        return {}
    if isinstance(contract.get("properties"), dict):
        return dict(contract["properties"])
    for key in ("fields", "outputs"):
        if isinstance(contract.get(key), (dict, list)):
            return contract_fields(contract[key])
    if isinstance(contract.get("required"), list) and len(contract) <= 3:
        return {str(x): {} for x in contract["required"]}
    ignored = {"title", "description", "type", "$schema", "additionalProperties"}
    return {str(k): v for k, v in contract.items() if k not in ignored}


def empty_for_schema(schema: Any) -> Any:
    if isinstance(schema, dict):
        typ = schema.get("type")
        if typ == "array": return []
        if typ == "object": return {}
        if typ == "boolean": return False
        if typ == "number": return None
        if typ == "string": return ""
    text = str(schema).casefold()
    if "array" in text or "列表" in text or "数组" in text: return []
    if "object" in text or "对象" in text or "映射" in text: return {}
    return None


def command_result(args: argparse.Namespace) -> int:
    input_dir, work, out = Path(args.input), Path(args.work), Path(args.out)
    case = load_json(input_dir / "case.json", {})
    graph = load_json(out / "graph.json")
    query_payload = load_json(out / "query_results.json", {"queries": []})
    validation = load_json(out / "validation_report.json", {"status": "missing", "errors": []})
    independent_path = out / "independent_verification.json"
    if independent_path.exists():
        validation["independent"] = load_json(independent_path)
    queries = query_payload.get("queries", [])
    status = "success" if graph.get("status") == "success" and validation.get("status") == "success" and len(queries) >= 3 and all(q.get("executed") for q in queries) else "partial"
    outputs = sorted(p.name for p in out.iterdir() if p.is_file())
    result = {
        "case_id": case.get("case_id"), "status": status, "run_status": status,
        "sources": graph.get("sources", []), "graph": graph, "knowledge_graph": graph,
        "evidence": dedupe_evidence(e for item in graph.get("nodes", []) + graph.get("edges", []) for e in item.get("evidence", [])),
        "entities": graph.get("nodes", []), "nodes": graph.get("nodes", []),
        "relations": graph.get("edges", []), "edges": graph.get("edges", []),
        "alignment_decisions": graph.get("alignment_decisions", []), "conflicts": graph.get("conflicts", []),
        "queries": queries, "query_results": queries,
        "uncertainties": graph.get("uncertainties", []), "change_records": graph.get("change_records", []),
        "validation": validation, "outputs": outputs,
        "answer": "Built an evidence-bound graph with source-specific assertions, explicit cross-paper alignment, and actually executed queries.",
        "synthetic_example": bool(case.get("synthetic_example", False)),
    }
    missing = []
    for key, schema in contract_fields(case.get("output_contract", {})).items():
        if key in result:
            continue
        normalized = re.sub(r"[^a-z0-9]+", "_", key.casefold()).strip("_")
        aliases = {
            "graph": "graph", "knowledge_graph": "knowledge_graph", "kg": "graph",
            "nodes": "nodes", "entities": "entities", "entity_list": "entities",
            "edges": "edges", "relations": "relations", "relationships": "relations",
            "query": "queries", "queries": "queries", "query_results": "query_results",
            "alignment": "alignment_decisions", "entity_alignment": "alignment_decisions",
            "merge_decisions": "alignment_decisions", "source": "sources", "provenance": "sources",
            "evidence": "sources", "uncertainty": "uncertainties", "limitations": "uncertainties",
            "changes": "change_records", "change_log": "change_records", "verification": "validation",
            "run_status": "run_status", "result": "answer", "artifacts": "outputs",
        }
        target = aliases.get(normalized)
        if target and target in result:
            result[key] = result[target]
        else:
            result[key] = empty_for_schema(schema)
            missing.append(key)
    if missing:
        result["uncertainties"] = list(result["uncertainties"]) + [{"code": "contract_field_unmapped", "fields": missing, "message": "These original contract fields were preserved with empty values because no honest value was available."}]
        result["status"] = result["run_status"] = "partial"
    result["outputs"] = sorted(set(outputs + ["result.json"]))
    dump_json(out / "result.json", result)
    print(json.dumps({"status": result["status"], "case_id": result["case_id"], "contract_fields": len(contract_fields(case.get("output_contract", {}))), "unmapped_fields": missing, "result": str(out / 'result.json')}, ensure_ascii=False, indent=2))
    return 0


def command_verify(args: argparse.Namespace) -> int:
    input_dir, work, out = Path(args.input), Path(args.work), Path(args.out)
    case = load_json(input_dir / "case.json", {})
    corpus = load_json(work / "corpus.json")
    graph = load_json(out / "graph.json")
    index = paragraph_index(corpus)
    errors: List[str] = []
    warnings: List[str] = []
    for n in graph.get("nodes", []):
        ev = validate_evidence(n.get("evidence"), index, n["node_id"], [], None)
        if not ev or len(ev) != len(n.get("evidence", [])):
            errors.append(f"Node {n['node_id']} has no valid evidence.")
    for e in graph.get("edges", []):
        ev = validate_evidence(e.get("evidence"), index, e["edge_id"], [], e.get("source_id"))
        if not ev or len(ev) != len(e.get("evidence", [])):
            errors.append(f"Edge {e['edge_id']} has no valid source-specific evidence.")
        if e.get("subject_id") not in {n["node_id"] for n in graph.get("nodes", [])} or e.get("object_id") not in {n["node_id"] for n in graph.get("nodes", [])}:
            errors.append(f"Edge {e['edge_id']} has a missing endpoint.")
    query_payload = load_json(out / "query_results.json", {"queries": []})
    queries = query_payload.get("queries", [])
    if len(queries) < 3 or any(not q.get("executed") for q in queries):
        errors.append("Fewer than three queries were actually executed.")
    if not any(q.get("query_type") == "compare_sources" for q in queries):
        warnings.append("No compare_sources query was found.")
    try:
        load_json(out / "graph.jsonld")
        ET.parse(out / "graph.graphml")
        ET.parse(out / "graph.svg")
    except Exception as exc:
        errors.append(f"Editable graph export cannot be parsed: {exc}")
    png = out / "graph.png"
    if not png.exists() or not png.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"):
        errors.append("graph.png is absent or not a real PNG.")
    previous_path = work / "previous_graph.json"
    if previous_path.exists():
        previous = load_json(previous_path)
        new_node_ids = {n["node_id"] for n in graph.get("nodes", [])}
        new_edge_ids = {e["edge_id"] for e in graph.get("edges", [])}
        for n in previous.get("nodes", []):
            if n["node_id"] not in new_node_ids:
                errors.append(f"Previous node ID lost: {n['node_id']}")
        for e in previous.get("edges", []):
            if e["edge_id"] not in new_edge_ids:
                errors.append(f"Previous edge ID lost: {e['edge_id']}")
    result_path = out / "result.json"
    if result_path.exists():
        result = load_json(result_path)
        if result.get("case_id") != case.get("case_id"):
            errors.append("result.json case_id differs from case.json.")
        for key in contract_fields(case.get("output_contract", {})):
            if key not in result:
                errors.append(f"Original output_contract field missing: {key}")
    report = {"status": "success" if not errors else "error", "errors": errors, "warnings": warnings, "checks": {"evidence_nodes": len(graph.get("nodes", [])), "evidence_edges": len(graph.get("edges", [])), "executed_queries": len(queries), "jsonld": True, "graphml": True, "svg": True, "png_signature": True, "incremental_previous_graph_checked": previous_path.exists()}, "checked_at": now()}
    dump_json(out / "independent_verification.json", report)
    if result_path.exists():
        result = load_json(result_path)
        result.setdefault("validation", {})["independent"] = report
        if errors:
            result["status"] = result["run_status"] = "partial"
        dump_json(result_path, result)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 2 if errors else 0


def command_start(args: argparse.Namespace) -> int:
    """Inventory the papers and leave a case-specific checkpoint before extraction."""
    command_inspect(args)
    work, out = Path(args.work), Path(args.out)
    corpus = load_json(work / "corpus.json")
    passages = work / "passages.jsonl"
    with passages.open("w", encoding="utf-8") as stream:
        for source in corpus["sources"]:
            for paragraph in source["paragraphs"]:
                row = dict(paragraph, source_id=source["source_id"], source_file=source["path"])
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    target = out / "result.json"
    if target.exists() and load_json(target).get("case_id") == corpus["case_id"]:
        return 0
    case = load_json(Path(args.input) / "case.json", {})
    result = {k: empty_for_schema(v) for k, v in contract_fields(case.get("output_contract", {})).items()}
    sources = [{k: v for k, v in source.items() if k != "paragraphs"} for source in corpus["sources"]]
    result.update(case_id=corpus["case_id"], status="partial", sources=sources,
                  evidence=[], change_records=[], uncertainties=corpus["uncertainties"] + [
                      {"stage": "extraction", "message": "Corpus indexed; entity, relation and query results are pending."}])
    dump_json(target, result)
    return 0


def command_all(args: argparse.Namespace) -> int:
    rc = command_build(args)
    command_query(args)
    command_render(args)
    command_result(args)
    verify_rc = command_verify(args)
    return rc or verify_rc


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("start", "inspect", "build", "query", "render", "result", "verify", "all"):
        sp = sub.add_parser(name)
        sp.add_argument("--input", default="/input")
        sp.add_argument("--work", default="/app/work")
        sp.add_argument("--out", default="/app/output")
        sp.set_defaults(func=globals()[f"command_{name}"])
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = parser().parse_args(argv)
    try:
        return int(args.func(args))
    except (FileNotFoundError, json.JSONDecodeError, ET.ParseError, KeyError, TypeError, ValueError) as exc:
        print(json.dumps({"status": "failed", "error_type": type(exc).__name__, "message": str(exc), "action": "Inspect the named actual input/intermediate file, preserve an honest partial result, and rerun."}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
