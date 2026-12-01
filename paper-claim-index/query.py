"""Resolve evidence-backed entity alignments and execute graph queries."""
from source import digest
from collections import deque


def align_entities(nodes, rows):
    decisions, gaps = [], []
    groups = {key: {key} for key in nodes}
    seen = set()
    for row in rows:
        try:
            pairs = row["pair"]
            ids = [digest(paper + "\n" + label)[:18] for paper, label in pairs]
            decision = row["decision"]
            reason = row["reason"]
            if (len(ids) != 2 or any(key not in nodes for key in ids)
                    or nodes[ids[0]]["paper"] == nodes[ids[1]]["paper"]
                    or decision not in {"same_concept", "distinct"} or not reason.strip()):
                raise ValueError("incomplete alignment")
        except (KeyError, ValueError, TypeError, AttributeError):
            gaps.append(f"Unverified alignment: {row!r}")
            continue
        signature = (frozenset(ids), decision)
        if signature not in seen:
            seen.add(signature)
            decisions.append(dict(row, ids=ids, evidence=[nodes[key]["evidence"] for key in ids]))
    distinct = [set(row["ids"]) for row in decisions if row["decision"] == "distinct"]
    for row in decisions:
        if row["decision"] != "same_concept":
            continue
        left, right = row["ids"]
        merged = groups[left] | groups[right]
        if any(pair <= merged for pair in distinct):
            row["status"] = "conflict"
            gaps.append({"issue": "alignment_conflict", "pair": row["pair"],
                         "reason": "Equivalence would join entities declared distinct."})
            continue
        row["status"] = "accepted"
        for key in merged:
            groups[key] = merged
    return decisions, sorted({tuple(sorted(v)) for v in groups.values()}), gaps


def execute_queries(nodes, edges, alignments, groups, questions):
    equivalents = {key: set(group) for group in groups for key in group}
    distinct = [set(row["ids"]) for row in alignments if row["decision"] == "distinct"]

    def resolve(label, paper):
        if not isinstance(label, str) or not label.strip():
            return set(), []
        seeds = {k for k, n in nodes.items() if
                 (n["label"].casefold() == label.strip().casefold() or k == label)
                 and (not paper or n["paper"] == paper)}
        resolved = set().union(*(equivalents[k] for k in seeds))
        if any(pair <= resolved for pair in distinct) or (len(seeds) > 1 and len({tuple(sorted(equivalents[k])) for k in seeds}) > 1):
            return set(), [nodes[k] for k in sorted(resolved)]
        return resolved, []

    answers, gaps = [], []
    for index, q in enumerate(questions, 1):
        if not isinstance(q, dict) or not isinstance(q.get("question"), str):
            gaps.append(f"Query {index}: missing question")
            continue
        kind = q.get("type", "neighbors")
        start, amb = resolve(q.get("term"), q.get("seed_paper"))
        end, amb_end = resolve(q.get("target"), q.get("target_paper"))
        candidate_edges = [e for e in edges.values()
                           if (not q.get("predicate") or q["predicate"] == e["predicate"])
                           and (not q.get("paper") or q["paper"] == e["evidence"]["paper"])
                           and (not q.get("condition") or str(q["condition"]).casefold() in e["condition"].casefold())
                           and (not q.get("assertion_kind") or q["assertion_kind"] == e["assertion_kind"])]
        selected = []
        status = "no_match"
        details = {}
        if amb or (kind == "path" and amb_end):
            status = "ambiguous"
            details["candidates"] = amb + amb_end
        elif kind not in {"path", "neighbors", "compare"} or not isinstance(q.get("term"), str) or not q["term"].strip():
            status = "invalid_query"
        elif kind == "path":
            depth = q.get("max_depth", 4)
            if type(depth) is not int or depth < 1 or depth > 8 or not q.get("target"):
                status = "invalid_query"
            else:
                selected = directed_path(candidate_edges, start, end, equivalents, depth)
                if selected:
                    details["path_edge_ids"] = [e["id"] for e in selected]
        elif kind in {"neighbors", "compare"}:
            direction = q.get("direction", "both")
            if direction not in {"in", "out", "both"}:
                gaps.append(f"Query {index}: direction must be in, out or both")
                answers.append(dict(q, status="invalid_query", results=[], evidence=[],
                                    subgraph={"nodes": [], "edges": []}))
                continue
            selected = [e for e in candidate_edges if
                        (direction != "in" and e["subject"] in start)
                        or (direction != "out" and e["object"] in start)]
            if kind == "compare":
                details["by_paper"] = {paper: [e for e in selected if e["evidence"]["paper"] == paper]
                                       for paper in sorted({e["evidence"]["paper"] for e in selected})}
                details["independent_sources"] = len(details["by_paper"])
                if len(details["by_paper"]) < 2:
                    status = "insufficient_sources"
        else:
            status = "invalid_query"
        if selected and status == "no_match":
            status = "answered"
        if status in {"ambiguous", "invalid_query", "insufficient_sources"}:
            gaps.append(f"Query {index}: {status}")
        ids = {key for e in selected for key in (e["subject"], e["object"])}
        answers.append({**q, **details, "results": selected, "status": status,
                        "evidence": [e["evidence"] for e in selected],
                        "subgraph": {"nodes": [nodes[k] for k in sorted(ids)], "edges": selected}})
    return answers, gaps


def directed_path(edges, start, end, equivalents, depth):
    by_subject = {}
    for edge in edges:
        by_subject.setdefault(edge["subject"], []).append(edge)
    queue = deque((key, []) for key in sorted(start))
    explored = set(start)
    while queue:
        key, path = queue.popleft()
        if len(path) >= depth:
            continue
        for edge in (edge for node in sorted(equivalents[key]) for edge in by_subject.get(node, [])):
            next_ids = equivalents[edge["object"]]
            if next_ids & end:
                return path + [edge]
            for next_id in sorted(next_ids - explored):
                explored.add(next_id)
                queue.append((next_id, path + [edge]))
    return []
