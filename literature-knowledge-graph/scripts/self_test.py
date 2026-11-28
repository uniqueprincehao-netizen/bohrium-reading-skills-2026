#!/usr/bin/env python3
"""End-to-end and negative self-test on the bundled SYNTHETIC two-paper example.

Run: python3 scripts/self_test.py
Exit code 0 means every check passed. Nothing here touches formal cases.
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KG = ROOT / "scripts" / "kg.py"
CHECKS: list[str] = []


def ok(name: str, condition: bool, detail: str = "") -> None:
    CHECKS.append(name)
    if not condition:
        raise AssertionError(f"FAILED: {name} {detail}")
    print(f"PASS  {name}")


def run(*args: str) -> dict:
    proc = subprocess.run([sys.executable, str(KG), *args], capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        raise AssertionError(f"Command failed ({proc.returncode}): {args}\n{proc.stdout}\n{proc.stderr}")
    start = proc.stdout.find("{")
    try:
        return json.loads(proc.stdout[start:])
    except json.JSONDecodeError:
        # Multi-step commands print several JSON documents; outputs are read from disk.
        return {}


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def by_name(graph: dict, name: str) -> dict:
    hits = [n for n in graph["nodes"] if n["canonical_name"] == name]
    assert len(hits) == 1, (name, [n["node_id"] for n in hits])
    return hits[0]


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="litgraph-selftest-"))
    inp, work, out = tmp / "input", tmp / "work", tmp / "output"
    try:
        shutil.copytree(ROOT / "examples" / "input", inp)
        common = ["--input", str(inp), "--work", str(work), "--out", str(out)]
        run("inspect", *common)
        corpus = load(work / "corpus.json")
        ok("two independent sources with own metadata", [s["doi"] for s in corpus["sources"]] == ["10.0000/synthetic.paper.a", "10.0000/synthetic.paper.b"])
        ok("root metadata not copied to second paper", corpus["sources"][1]["authors"] == ["Synthetic Author B"])
        ok("JATS paragraph ids preserved", [p["paragraph_id"] for p in corpus["sources"][0]["paragraphs"]] == [f"a-p{i}" for i in range(1, 7)])
        for name in ("extractions.json", "alignment.json", "queries.json"):
            shutil.copy(ROOT / "examples" / "worked_output" / "work" / name, work / name)
        run("all", *common)
        graph = load(out / "graph.json")
        ok("general GO concept merged across papers", by_name(graph, "graphene oxide")["sources"] == ["paper-a", "paper-b"])
        ok("metric concept merged", by_name(graph, "Li+ adsorption capacity")["sources"] == ["paper-a", "paper-b"])
        ok("same-alias physical samples kept distinct", by_name(graph, "GO-M1")["sources"] == ["paper-a"] and by_name(graph, "GO-M2")["sources"] == ["paper-b"])
        ok("same-abbreviation methods kept distinct", by_name(graph, "lithium-selective extraction")["node_id"] != by_name(graph, "lithium sorption experiment")["node_id"])
        ok("GO and rGO not merged", by_name(graph, "graphene oxide")["node_id"] != by_name(graph, "reduced graphene oxide")["node_id"])
        values = sorted((e["source_id"], e["value"]["number"], e["conditions"]) for e in graph["edges"] if e["predicate"] == "reports_value")
        ok("values stay source- and condition-specific", values == [("paper-a", 28.4, "pH 7; sample GO-M1"), ("paper-b", 31.1, "pH 5; sample GO-M2")], str(values))
        ok("every node has evidence", all(n["evidence"] for n in graph["nodes"]))
        ok("every edge has evidence from its own source", all(e["evidence"] and all(x["source_id"] == e["source_id"] for x in e["evidence"]) for e in graph["edges"]))
        ok("no locator claims a PDF page", all(x.get("locator_type") == "JATS_paragraph_ID" and "page" not in x for n in graph["nodes"] + graph["edges"] for x in n["evidence"]))
        queries = load(out / "query_results.json")["queries"]
        ok("at least three queries actually executed", len([q for q in queries if q["executed"]]) >= 3)
        q2 = next(q for q in queries if q["query_id"] == "q2")
        got = sorted((a["source_id"], a["value"]["number"]) for a in q2["result"]["source_assertions"])
        ok("compare_sources query returns both values separately", got == [("paper-a", 28.4), ("paper-b", 31.1)], str(got))
        ok("path query returns an evidenced path", next(q for q in queries if q["query_id"] == "q4")["status"] == "success")
        ok("unreported pH 9 is unresolved, not fabricated", next(q for q in queries if q["query_id"] == "q5")["status"] == "unresolved")
        ok("PNG is a real rendered preview", (out / "graph.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
        result = load(out / "result.json")
        ok("result keeps case_id and all contract fields", result["case_id"] == "synthetic-two-paper-v1" and all(k in result for k in load(inp / "case.json")["output_contract"]))

        # Incremental rebuild: old ids must survive and the new entity must be added.
        shutil.copy(out / "graph.json", work / "previous_graph.json")
        old_ids = {n["node_id"] for n in graph["nodes"]} | {e["edge_id"] for e in graph["edges"]}
        ext = load(work / "extractions.json")
        ext["documents"][0]["entities"].append({"local_id": "a-filter", "name": "vacuum filtration", "type": "Method", "aliases": [], "evidence": [{"source_id": "paper-a", "paragraph_id": "a-p2", "quote": "by vacuum filtration"}]})
        (work / "extractions.json").write_text(json.dumps(ext, ensure_ascii=False, indent=2), encoding="utf-8")
        run("build", *common)
        graph2 = load(out / "graph.json")
        new_ids = {n["node_id"] for n in graph2["nodes"]} | {e["edge_id"] for e in graph2["edges"]}
        ok("incremental update preserves every old id", old_ids <= new_ids)
        ok("incremental update adds the new node", by_name(graph2, "vacuum filtration")["node_id"] not in old_ids)

        # Alternate layout: only an aggregate material.json with unfamiliar item keys must still yield two sources.
        alt_in, alt_work = tmp / "alt-input", tmp / "alt-work"
        alt_in.mkdir()
        shutil.copy(inp / "case.json", alt_in / "case.json")
        primary, secondary = load(inp / "primary-material.json"), load(inp / "secondary-material.json")
        def relabel(source: dict) -> dict:
            out = copy.deepcopy(source)
            out["records"] = [{"pid": p["paragraph_id"], "content": p["text"]} for p in out.pop("paragraphs")]
            return out
        (alt_in / "material.json").write_text(json.dumps({"papers": [relabel(primary), relabel(secondary)]}, ensure_ascii=False), encoding="utf-8")
        run("inspect", "--input", str(alt_in), "--work", str(alt_work), "--out", str(tmp / "alt-out"))
        alt = load(alt_work / "corpus.json")
        ok("aggregate-only input with unfamiliar keys still yields two papers", len(alt["sources"]) == 2 and alt["sources"][0]["doi"] == "10.0000/synthetic.paper.a" and alt["sources"][1]["doi"] == "10.0000/synthetic.paper.b")
        ok("paragraph ids survive the aggregate fallback", alt["sources"][1]["paragraphs"][4]["paragraph_id"] == "b-p5" and "28.4" in alt["sources"][0]["paragraphs"][3]["text"])

        # Negative: a rewritten (non-contiguous) quote must be rejected.
        bad = tmp / "bad-work"
        shutil.copytree(work, bad)
        for stale in ("previous_graph.json",):
            (bad / stale).unlink()
        ext = load(bad / "extractions.json")
        ext["documents"][0]["entities"][0]["evidence"][0]["quote"] = "graphene oxide was invented by the model"
        (bad / "extractions.json").write_text(json.dumps(ext, ensure_ascii=False), encoding="utf-8")
        proc = subprocess.run([sys.executable, str(KG), "build", "--input", str(inp), "--work", str(bad), "--out", str(tmp / "bad-out")], capture_output=True, text=True, encoding="utf-8")
        report = load(tmp / "bad-out" / "validation_report.json")
        ok("non-original quote is rejected with quote_mismatch", proc.returncode == 2 and any(e["code"] == "quote_mismatch" for e in report["errors"]))
        ok("failed build is reported honestly as partial/error", load(tmp / "bad-out" / "graph.json")["status"] == "partial")
        original = load(work / "extractions.json")
        for doc in original["documents"]:
            for rel in doc.get("relations", []):
                if rel["predicate"] == "reports_value":
                    rel["value"]["number"] = 987654
        (bad / "extractions.json").write_text(json.dumps(original), encoding="utf-8")
        subprocess.run([sys.executable, str(KG), "build", "--input", str(inp), "--work", str(bad), "--out", str(tmp / "bad-out")], capture_output=True)
        report = load(tmp / "bad-out" / "validation_report.json")
        ok("wrong reported magnitude cannot enter the graph", any(e["code"] == "value_not_in_quote" for e in report["errors"]))
        print(f"\nALL {len(CHECKS)} CHECKS PASSED")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AssertionError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
