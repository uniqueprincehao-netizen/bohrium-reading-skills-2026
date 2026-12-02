"""Build and query a paper-local claim index from a citable passage collection."""
import argparse
import hashlib
import re
import subprocess
import xml.etree.ElementTree as ET
from zipfile import BadZipFile
from pathlib import Path
from source import contract, digest, discover, is_auxiliary, manifest_entries, paragraphs, read, save, source_records
from query import execute_queries, align_entities


def collect(args, case):
    catalog = {}
    manifest, issues = manifest_entries(args.input)
    records = source_records(args.input, case, manifest)
    use_discovery = not args.paper
    specs = discover(args.input, case, manifest, records) if use_discovery else args.paper
    seen_ids = set()
    indexed_versions = {}
    source_versions = []
    alternates = []
    for spec in specs:
        sid, sep, name = spec.partition("=")
        if not sep or not sid or not name or sid in seen_ids:
            raise ValueError("Each --paper requires a distinct SOURCE=relative/path")
        seen_ids.add(sid)
        path = args.input / name
        meta = records.get(path.resolve(), {})
        doi = str(meta.get("doi") or "").casefold().strip().removeprefix("https://doi.org/").removeprefix("doi:")
        record = {**meta, "source_id": sid, "path": name, "observed_sha256": None}
        if use_discovery and is_auxiliary(path):
            source_versions.append({**record, "status": "auxiliary"})
            continue
        entries = {}
        try:
            file_hash = hashlib.sha256(path.read_bytes()).hexdigest()
            record["observed_sha256"] = file_hash
            expected = str(meta.get("sha256") or "").removeprefix("sha256:").lower()
            if expected and file_hash != expected:
                issues.append(f"{name}: SHA-256 differs from the source manifest")
            for locator, text in paragraphs(path):
                if not text.strip():
                    continue
                if locator in entries:
                    issues.append(f"{sid}: repeated locator {locator}; review source")
                    continue
                entries[locator] = text
        except (OSError, ValueError, RuntimeError, ImportError, subprocess.SubprocessError,
                ET.ParseError, BadZipFile) as exc:
            issues.append(f"{name}: {exc}")
        if not entries:
            issues.append(f"{sid}: no readable paragraphs")
            source_versions.append({**record, "status": "unreadable"})
            continue
        identity = ("doi", doi) if doi else ("sha256", file_hash)
        if file_hash in indexed_versions:
            alternates.append(({**record, "status": "duplicate_file"}, indexed_versions[file_hash]))
            continue
        indexed_versions[file_hash] = identity
        length = sum(map(len, entries.values()))
        if identity in catalog:
            old_record, _, old_length = catalog[identity]
            if length <= old_length:
                alternates.append(({**record, "status": "alternate"}, identity))
                continue
            alternates.append(({**old_record, "status": "alternate"}, identity))
        catalog[identity] = (record, entries, length)
    source_versions.extend({**record, "selected_source_id": catalog[identity][0]["source_id"]}
                           for record, identity in alternates)
    files = [record for record, _, _ in catalog.values()]
    catalog = {record["source_id"]: entries for record, entries, _ in catalog.values()}
    if len(catalog) < 2:
        issues.append("Cross-paper comparison needs two independently identifiable papers")
    save(args.work / "passages.json", {"case_id": case["case_id"], "files": files, "corpus": catalog, "issues": issues, "source_versions": source_versions})
    if not (args.work / "claims.json").exists():
        save(args.work / "claims.json", {"claims": [], "alignments": [], "questions": [], "fields": {}})


def compile_graph(args, case):
    book = read(args.work / "passages.json")
    if book["case_id"] != case["case_id"]:
        raise ValueError("Case changed; index this case in its own work directory")
    draft_path = args.work / "claims.json"
    gaps = list(book["issues"])
    try:
        draft = read(draft_path)
        if not isinstance(draft, dict):
            raise ValueError("Claims draft must be a JSON object.")
    except (OSError, ValueError) as exc:
        gaps.append(f"Cannot read claims draft: {exc}")
        draft = {}
    for name in ("claims", "alignments", "questions"):
        if name in draft and not isinstance(draft[name], list):
            gaps.append(f"{name} must be an array")
            draft[name] = []
    nodes, edges = {}, {}
    source_map = {item["source_id"]: item for item in book["files"]}
    changed = set()
    for sid, meta in source_map.items():
        path = args.input / meta["path"]
        try:
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            actual = None
        if actual != meta["observed_sha256"]:
            changed.add(sid)
            gaps.append(f"{sid}: source changed after collection; rerun collect")
    for index, row in enumerate(draft.get("claims", []), 1):
        try:
            sid, loc, quote, left, predicate, right = [
                row[k].strip() for k in ("paper", "location", "quote", "subject", "predicate", "object")
            ]
        except (KeyError, TypeError, AttributeError):
            gaps.append(f"Claim {index}: malformed assertion")
            continue
        if sid in changed:
            continue
        passage = book["corpus"].get(sid, {}).get(loc, "")
        start = row.get("char_start", passage.find(quote))
        if (not quote or type(start) is not int or start < 0
                or passage[start:start + len(quote)] != quote):
            gaps.append(f"{sid}/{loc}: quote unavailable in passage")
            continue
        if "char_start" not in row and passage.find(quote, start + 1) >= 0:
            gaps.append(f"{sid}/{loc}: repeated quote; supply char_start")
            continue
        if not all((left, right, predicate)):
            gaps.append(f"{sid}/{loc}: incomplete assertion")
            continue
        surfaces = [str(row.get(k + "_surface") or label) for k, label in (("subject", left), ("object", right))]
        quote_words = " ".join(quote.casefold().split())
        if any(not re.search(r"(?<!\w)" + re.escape(" ".join(name.casefold().split())) + r"(?!\w)", quote_words)
               for name in surfaces):
            gaps.append(f"{sid}/{loc}: quote does not name both relation endpoints; supply their source wording")
            continue
        meta = source_map[sid]
        evidence = {"paper": sid, "source_id": sid, "location": loc, "quote": quote,
                    "char_start": start, "char_end": start + len(quote),
                    "subject_surface": surfaces[0], "object_surface": surfaces[1],
                    "source_path": meta["path"], "source_sha256": meta["observed_sha256"]}
        if Path(meta["path"]).suffix.lower() in {".json", ".xml"} and not loc.startswith("/"):
            evidence["paragraph_id"] = loc
        context = str(row.get("condition") or "")
        # Keep source values and units on the recorded assertion. A query compares
        # paper-local assertions and never converts or aggregates their numbers.
        value = row.get("value")
        unit = str(row.get("unit") or "")
        if value is not None:
            unit_pattern = r"\s*" + re.escape(unit) + r"(?![\w/])" if unit else ""
            pattern = rf"(?<![\w.\-+]){re.escape(str(value))}(?!\d|\.\d){unit_pattern}"
            if not re.search(pattern, quote):
                gaps.append(f"{sid}/{loc}: value and unit do not appear together in the quote")
                continue
        elif unit:
            gaps.append(f"{sid}/{loc}: structured unit requires an accompanying value")
            continue
        kind = row.get("assertion_kind", "unspecified")
        if kind not in ("observation", "reported", "hypothesis", "unspecified"):
            gaps.append(f"{sid}/{loc}: unrecognized assertion_kind")
            continue
        keys = []
        for side, label in (("subject", left), ("object", right)):
            key = digest(sid + "\n" + label)[:18]
            node = nodes.setdefault(key, {"id": key, "paper": sid, "label": label,
                                         "entity_type": row.get(side + "_type", "unspecified"),
                                         "evidence": []})
            if evidence not in node["evidence"]:
                node["evidence"].append(evidence)
            keys.append(key)
        eid = digest("\n".join([sid, loc, left, predicate, right, context, quote]))[:20]
        edges[eid] = {"id": eid, "subject": keys[0], "predicate": predicate, "object": keys[1],
                      "condition": context, "assertion_kind": kind, "value": value,
                      "unit": unit or None, "evidence": evidence}
    aliases, groups, alignment_gaps = align_entities(nodes, draft.get("alignments", []))
    gaps.extend(alignment_gaps)
    answers, query_gaps = execute_queries(nodes, edges, aliases, groups, draft.get("questions", []))
    gaps.extend(query_gaps)
    if len(answers) < 3:
        gaps.append("Fewer than three queries executed")
    conflicts = [row for row in aliases if row.get("status") == "conflict"]
    represented = {e["evidence"]["paper"] for e in edges.values()}
    for sid in book["corpus"]:
        if sid not in represented:
            gaps.append(f"{sid}: no grounded assertions")
    previous = read(args.out / "result.json") if (args.out / "result.json").exists() else {}
    old_ids = {r["id"] for r in previous.get("relations", [])} if previous.get("case_id") == case["case_id"] else set()
    changes = list(previous.get("change_records", [])) if previous.get("case_id") == case["case_id"] else []
    if old_ids != set(edges):
        changes.append({"added": sorted(edges.keys()-old_ids), "removed": sorted(old_ids-edges.keys())})
    graph = {"nodes": list(nodes.values()), "edges": list(edges.values()), "alignments": aliases,
             "concept_groups": [sorted(group) for group in groups if len(group) > 1], "conflicts": conflicts}
    result = {"case_id": case["case_id"], "status": "partial" if gaps else "success", "sources": book["files"],
              "graph": graph, "entities": graph["nodes"], "relations": graph["edges"], "queries": answers,
              "alignment_decisions": aliases, "uncertainty": gaps, "evidence": [e["evidence"] for e in edges.values()],
              "change_records": changes}
    result["query_results"] = answers
    result["source_versions"] = book.get("source_versions", [])
    result["conflicts"] = conflicts
    result["artifacts"] = {"graph": "graph.json", "query_results": "queries.json"}
    result = contract(result, case, draft.get("fields", {}))
    save(args.out / "queries.json", answers)
    save(args.out / "graph.json", graph)
    save(args.out / "result.json", result)
    print(result["status"], len(nodes), "nodes", len(edges), "edges", len(answers), "queries")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["collect", "build"])
    p.add_argument("--input", type=Path, default=Path("/input"))
    p.add_argument("--work", type=Path, default=Path("/app/work"))
    p.add_argument("--out", type=Path, default=Path("/app/output"))
    p.add_argument("--paper", action="append", default=[])
    a = p.parse_args()
    try:
        c = read(a.input / "case.json")
        if not isinstance(c, dict):
            raise ValueError("case.json must contain an object")
    except (OSError, ValueError) as exc:
        save(a.out / "result.json", {"case_id": None, "status": "failed",
                                    "sources": [], "uncertainty": [str(exc)]})
        raise SystemExit(2)
    c.setdefault("case_id", c.get("caseId") or c.get("id") or a.input.resolve().name)
    if a.action == "build" and not (a.work / "passages.json").is_file():
        save(a.out / "result.json", contract({"case_id": c["case_id"], "status": "partial",
             "sources": [], "uncertainty": ["Run collect before building the graph."]}, c, {}))
        raise SystemExit(2)
    if a.action == "collect":
        collect(a, c)
    compile_graph(a, c)
