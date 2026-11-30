"""Build and query a paper-local claim index from a citable passage collection."""
import argparse
import hashlib
from pathlib import Path
from source import contract, digest, paragraphs, read, save


def collect(args, case):
    catalog = {}
    files, issues = [], []
    manifest_path = args.input / "corpus-manifest.json"
    manifest = read(manifest_path) if manifest_path.is_file() else []
    entries = manifest.get("sources", manifest.get("documents", [])) if isinstance(manifest, dict) else manifest
    if isinstance(entries, dict):
        entries = list(entries.values())
    by_name = {entry.get("path"): entry for entry in entries if isinstance(entry, dict)}
    used_dois, used_content = set(), set()
    for spec in args.paper:
        sid, sep, name = spec.partition("=")
        if not sep or not name or sid in catalog:
            raise ValueError("Each --paper requires a distinct SOURCE=relative/path")
        meta = by_name.get(name, {})
        doi = str(meta.get("doi") or "").casefold().strip().removeprefix("https://doi.org/").removeprefix("doi:")
        path = args.input / name
        file_hash = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        if (doi and doi in used_dois) or (file_hash and file_hash in used_content):
            issues.append(f"{name}: alternate version of an already indexed paper")
            continue
        files.append({**meta, "source_id": sid, "path": name, "observed_sha256": file_hash})
        catalog[sid] = {}
        try:
            for loc, text in paragraphs(args.input / name):
                if not text.strip():
                    continue
                if loc in catalog[sid]:
                    issues.append(f"{sid}: repeated locator {loc}; review source")
                    continue
                catalog[sid][loc] = text
        except Exception as exc:
            issues.append(f"{name}: {exc}")
        if not catalog[sid]:
            issues.append(f"{sid}: no readable paragraphs")
        else:
            if doi:
                used_dois.add(doi)
            if file_hash:
                used_content.add(file_hash)
        expected = str(meta.get("sha256") or "").removeprefix("sha256:").lower()
        if expected and file_hash and file_hash != expected:
            issues.append(f"{name}: SHA-256 differs from the source manifest")
    if len([s for s in catalog.values() if s]) < 2:
        issues.append("Cross-paper comparison needs two independently identifiable papers")
    save(args.work / "passages.json", {"case_id": case["case_id"], "files": files, "corpus": catalog, "issues": issues})
    if not (args.work / "claims.json").exists():
        save(args.work / "claims.json", {"claims": [], "alignments": [], "questions": [], "fields": {}})


def compile_graph(args, case):
    book = read(args.work / "passages.json")
    if book["case_id"] != case["case_id"]:
        raise ValueError("Case changed; index this case in its own work directory")
    draft = read(args.work / "claims.json")
    nodes, edges, aliases, answers = {}, {}, [], []
    gaps = list(book["issues"])
    for row in draft["claims"]:
        sid, loc, quote = row["paper"], row["location"], row["quote"]
        passage = book["corpus"].get(sid, {}).get(loc, "")
        if not quote.strip() or quote not in passage:
            gaps.append(f"{sid}/{loc}: quote unavailable in passage")
            continue
        left, right, predicate = (row[k].strip() for k in ("subject", "object", "predicate"))
        if not (left and right and predicate):
            gaps.append(f"{sid}/{loc}: incomplete assertion")
            continue
        evidence = {"paper": sid, "location": loc, "quote": quote}
        keys = []
        for label in (left, right):
            key = digest(sid + "\n" + label)[:18]
            node = nodes.setdefault(key, {"id": key, "paper": sid, "label": label, "evidence": []})
            if evidence not in node["evidence"]:
                node["evidence"].append(evidence)
            keys.append(key)
        context = row.get("condition", "")
        eid = digest("\n".join([sid, loc, left, predicate, right, context, quote]))[:20]
        edges[eid] = {"id": eid, "subject": keys[0], "predicate": predicate, "object": keys[1],
                      "condition": context, "evidence": evidence}
    for row in draft.get("alignments", []):
        ids = [digest(paper + "\n" + label)[:18] for paper, label in row["pair"]]
        if (len(ids) != 2 or any(i not in nodes for i in ids) or nodes[ids[0]]["paper"] == nodes[ids[1]]["paper"]
                or row["decision"] not in ("same_concept", "distinct") or not row.get("reason", "").strip()):
            gaps.append("Unverified alignment: " + str(row.get("pair")))
            continue
        aliases.append(dict(row, ids=ids, evidence=[nodes[i]["evidence"] for i in ids]))
    for q in draft.get("questions", []):
        hits = {i for i, n in nodes.items() if n["label"].casefold() == q["term"].casefold()
                and (not q.get("seed_paper") or n["paper"] == q["seed_paper"])}
        if any(a["decision"] == "distinct" and set(a["ids"]) <= hits for a in aliases):
            answers.append(dict(q, results=[], status="ambiguous",
                                candidates=[nodes[i] for i in sorted(hits)]))
            gaps.append(f"Query needs a source-qualified entity: {q['term']}")
            continue
        # Traverse only explicit concept-equivalence decisions, preserving each source's claim.
        frontier = list(hits)
        while frontier:
            current = frontier.pop()
            for a in aliases:
                if current in a["ids"] and a["decision"] == "same_concept":
                    for i in a["ids"]:
                        if i not in hits:
                            hits.add(i)
                            frontier.append(i)
        selected = [e for e in edges.values() if hits.intersection([e["subject"], e["object"]])
                    and (not q.get("predicate") or q["predicate"] == e["predicate"])
                    and (not q.get("paper") or q["paper"] == e["evidence"]["paper"])]
        node_ids = {node_id for edge in selected for node_id in (edge["subject"], edge["object"])}
        answers.append(dict(q, results=selected, status="answered" if selected else "no_match",
                            subgraph={"nodes": [nodes[i] for i in sorted(node_ids)], "edges": selected}))
    if len(answers) < 3:
        gaps.append("Fewer than three queries executed")
    represented = {e["evidence"]["paper"] for e in edges.values()}
    for sid in book["corpus"]:
        if sid not in represented:
            gaps.append(f"{sid}: no grounded assertions")
    previous = read(args.out / "result.json") if (args.out / "result.json").exists() else {}
    old_ids = {r["id"] for r in previous.get("relations", [])} if previous.get("case_id") == case["case_id"] else set()
    changes = list(previous.get("change_records", [])) if previous.get("case_id") == case["case_id"] else []
    if old_ids != set(edges):
        changes.append({"added": sorted(edges.keys()-old_ids), "removed": sorted(old_ids-edges.keys())})
    graph = {"nodes": list(nodes.values()), "edges": list(edges.values()), "alignments": aliases}
    result = {"case_id": case["case_id"], "status": "partial" if gaps else "success", "sources": book["files"],
              "graph": graph, "entities": graph["nodes"], "relations": graph["edges"], "queries": answers,
              "alignment_decisions": aliases, "uncertainty": gaps, "evidence": [e["evidence"] for e in edges.values()],
              "change_records": changes}
    result["query_results"] = answers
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
    c = read(a.input / "case.json")
    if a.action == "collect":
        if not a.paper:
            p.error("Supply one --paper SOURCE=path for each distinct paper")
        collect(a, c)
    compile_graph(a, c)
