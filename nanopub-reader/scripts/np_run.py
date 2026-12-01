"""np_run: one command, whole pipeline, honest status.

    python scripts/np_run.py --case /input/case.json --claims claims.draft.json \
        --outdir /app/output --workdir /app/work

Stage 1 and 2 (extract, candidates) always run. Stage 3 (bind) needs a claims
draft; without one the run stops at `needs_claims` and prints the worklist to
read, which is the intended hand-off to the reader. A missing claims file is a
protocol state, not an error to paper over.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import np_common as C

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)


def find_material(case, base=None):
    """Any PDF/TXT path mentioned anywhere in case.json, plus the conventional
    /input/ locations. Returns a list, most likely first."""
    found, seen = [], set()

    def walk(node, key=""):
        if isinstance(node, dict):
            for k, v in node.items():
                if k not in {"task", "task_file", "output_contract", "output_schema"}:
                    walk(v, k)
        elif isinstance(node, list):
            for v in node:
                walk(v, key)
        elif isinstance(node, str):
            low = node.lower()
            if os.path.basename(low) == "task.md":
                return
            if low.endswith((".pdf", ".txt", ".md")) and len(node) < 400:
                if os.path.isabs(node):
                    cands = [node]
                else:
                    roots = [base, os.getcwd(),
                             os.path.dirname(os.path.abspath(base)) if base else None]
                    cands = [os.path.join(r, node) for r in roots if r]
                cand = next((c for c in cands if c and os.path.exists(c)),
                            cands[0] if cands else node)
                key_path = os.path.normcase(os.path.realpath(cand))
                if key_path not in seen:
                    seen.add(key_path)
                    found.append({"path": cand, "key": key})

    for key in ("material", "materials", "source", "sources", "input_files", "artifacts"):
        if key in case:
            walk(case[key])
    if not found:
        walk({k: v for k, v in case.items()
              if k not in {"task", "output_contract", "instruction", "output_schema"}})
    if not found:
        root = Path(base or "/input")
        for path in sorted(root.rglob("*")):
            if path.is_file() and path.name.casefold() != "task.md" and path.suffix.casefold() in {".pdf", ".txt", ".md"}:
                found.append({"path": str(path), "key": "discovered"})
    existing = [f for f in found if os.path.exists(f["path"])]
    return existing + [f for f in found if f not in existing]


def case_meta(case):
    def dig(node, keys, want=None):
        if isinstance(node, dict):
            for k, v in node.items():
                if k.lower() in keys and (want is None or isinstance(v, want)):
                    return v
                got = dig(v, keys, want)
                if got is not None:
                    return got
        elif isinstance(node, list):
            for v in node:
                got = dig(v, keys, want)
                if got is not None:
                    return got
        return None

    contract = dig(case, {"output_contract", "outputcontract", "output_schema"},
                   (dict, list))
    if contract is None:
        contract = dig(case, {"required_fields", "fields"}, (dict, list))
    return {
        "case_id": case.get("case_id", case.get("caseId", case.get("id"))) or dig(case, {"case_id", "caseid"}, (str, int)),
        "task": dig(case, {"task", "instruction", "prompt", "question"}, (str, int)),
        "output_contract": contract,
    }


def run(cmd, log):
    t0 = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env={**os.environ, "PYTHONUTF8": "1"})
    dt = round(time.time() - t0, 2)
    log.append({"cmd": " ".join(cmd), "exit": p.returncode, "seconds": dt,
                "stdout": p.stdout.strip()[:4000],
                "stderr": p.stderr.strip()[:4000]})
    print(f"  [{p.returncode}] {' '.join(os.path.basename(c) for c in cmd[:2])} "
          f"({dt}s) {p.stdout.strip().splitlines()[-1] if p.stdout.strip() else ''}")
    return p.returncode


def run_collection(args, candidates, meta):
    """Index each supplied document, then combine only source-qualified drafts."""
    from np_export import to_jsonld, to_trig
    work, out = Path(args.workdir), Path(args.outdir)
    draft_path = Path(args.claims) if args.claims else work / "claims.draft.json"
    draft_error = None
    try:
        draft = C.load_json(draft_path) if draft_path.is_file() else {}
        rows = draft.get("claims", []) if isinstance(draft, dict) else draft
        if not isinstance(rows, list):
            raise ValueError("Draft must contain a claims array.")
    except (OSError, ValueError) as exc:
        draft_error = str(exc)
        rows = []
    for artifact in ("nanopubs.trig", "nanopubs.jsonld"):
        (out / artifact).unlink(missing_ok=True)
    result = {"case_id": meta["case_id"], "task": meta["task"], "status": "partial",
              "status_reason": "Indexing sources", "sources": [], "claims": [],
              "nanopublications": [], "evidence": [], "change_records": [],
              "uncertainty": [], "quality": {"issues": [], "conflicts": []},
              "boundaries": {"supported": [], "weak_or_unsupported": [], "unresolved": []},
              "artifacts": {}, "run": {"method": C.METHOD_VERSION}}
    inventory = []
    pending = set()
    for index, item in enumerate(candidates, 1):
        source_id = f"D{index}"
        location = Path(item["path"])
        source_work, source_out = work / source_id, out / source_id
        source_work.mkdir(exist_ok=True)
        source_out.mkdir(exist_ok=True)
        inventory.append({"source_id": source_id, "path": str(location),
                          "doc": str(source_work / "doc.json"),
                          "candidates": str(source_work / "candidates.jsonl")})
        pending.add(source_id)
    C.save_json(work / "source_index.json", inventory)
    C.save_json(out / "result.json", result)
    source_ids = {entry["source_id"] for entry in inventory}
    for entry in inventory:
        source_id = entry["source_id"]
        source_work, source_out = work / source_id, out / source_id
        matching = [dict(row) for row in rows if isinstance(row, dict) and row.get("source_id") == source_id]
        normalized = source_work / "qualified-draft.json"
        normalized.unlink(missing_ok=True)
        command = [sys.executable, __file__, "--pdf", entry["path"],
                   "--workdir", str(source_work), "--outdir", str(source_out), "--top", "0"]
        if matching:
            for index, row in enumerate(matching, 1):
                row["claim_id"] = source_id + "-" + str(row.get("claim_id") or index)
            C.save_json(normalized, {"claims": matching})
            command.extend(["--claims", str(normalized)])
        (source_out / "result.json").unlink(missing_ok=True)
        run(command, [])
        part_path = source_out / "result.json"
        if not part_path.is_file():
            result["uncertainty"].append(f"{source_id}: extraction or export failed")
            continue
        part = C.load_json(part_path)
        material = dict(part.get("material", {}), source_id=source_id, path=entry["path"])
        result["sources"].append(material)
        if part["status"] == "success":
            pending.remove(source_id)
        for key in ("claims", "nanopublications", "evidence", "change_records"):
            result[key].extend(dict(row, source_id=source_id) for row in part.get(key, []))
        for key in ("issues", "conflicts"):
            result["quality"][key].extend(dict(row, source_id=source_id) for row in part.get("quality", {}).get(key, []))
        for key in result["boundaries"]:
            result["boundaries"][key].extend(part.get("boundaries", {}).get(key, []))
        result["uncertainty"].extend(f"{source_id}: {note}" for note in part.get("uncertainty", []))
        C.save_json(out / "result.json", result)
    if draft_error:
        result["uncertainty"].append("Unreadable claims draft: " + draft_error)
    unknown = [i for i, row in enumerate(rows, 1) if not isinstance(row, dict)
               or row.get("source_id") not in source_ids]
    if unknown:
        result["uncertainty"].append(f"Draft rows without a valid source_id: {unknown}")
    result["status"] = "success" if not pending and not unknown else "partial"
    result["status_reason"] = ("All supplied sources processed" if result["status"] == "success"
                               else "Sources or claims still need review: " + ", ".join(sorted(pending)))
    result["summary"] = {"sources": len(result["sources"]), "claims": len(result["claims"]),
                         "nanopublications": len(result["nanopublications"])}
    if result["claims"]:
        (out / "nanopubs.trig").write_text(to_trig(result["nanopublications"]), encoding="utf8")
        C.save_json(out / "nanopubs.jsonld", to_jsonld(result["nanopublications"], {}))
        result["artifacts"] = {"nanopubs_trig": "nanopubs.trig", "nanopubs_jsonld": "nanopubs.jsonld"}
    finish_result(args, meta, result)
    C.save_json(out / "result.json", result)
    return 0 if draft_path.is_file() else 2


def finish_result(args, meta, result):
    extra = {}
    if args.fields:
        try:
            extra = C.load_json(args.fields)
            if not isinstance(extra, dict):
                raise ValueError("--fields must contain a JSON object")
        except (OSError, ValueError) as exc:
            extra = {}
            if result["status"] == "success":
                result["status"] = "partial"
            message = "Case field values could not be read: " + str(exc)
            result["uncertainty"].append(message)
            result["status_reason"] += ". " + message
    apply_contract(meta, result, extra)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Run the nanopub pipeline end to end")
    ap.add_argument("--pdf", default=None, help="material path (overrides case.json)")
    ap.add_argument("--case", default=None, help="case.json from the platform")
    ap.add_argument("--claims", default=None, help="claims draft written by the reader")
    ap.add_argument("--fields", help="JSON object of additional contract fields authored from this case")
    ap.add_argument("--workdir", default="/app/work")
    ap.add_argument("--outdir", default="/app/output")
    ap.add_argument("--top", type=int, default=40,
                    help="how many candidates to print as the reading worklist")
    args = ap.parse_args(argv)

    started = time.time()
    log, notes = [], []
    os.makedirs(args.workdir, exist_ok=True)
    os.makedirs(args.outdir, exist_ok=True)

    case = {}
    case_error = None
    if args.case:
        try:
            case = C.load_json(args.case)
            if not isinstance(case, dict):
                raise ValueError("case.json must contain an object")
        except (OSError, ValueError) as exc:
            case, case_error = {}, str(exc)
    meta = case_meta(case)
    base = os.path.dirname(os.path.abspath(args.case)) if args.case else None

    def stop(reason, code, material=None):
        # Harbor retains binary artifacts even when result.json reports a failure.
        # Retire only outputs owned by this exporter in the selected case directory.
        output = Path(args.outdir)
        for name in ("claims.json", "claims.csv", "nanopubs.jsonld", "nanopubs.trig",
                     "figures/claim_support.png"):
            (output / name).unlink(missing_ok=True)
        for image in (output / "figures" / "evidence").glob("*.png"):
            image.unlink()
        stopped = {"case_id": meta["case_id"], "task": meta["task"],
                   "status": "partial" if code == 2 else "stuck", "status_reason": reason,
                   "material": material or {"filename": "", "sha256": None, "pages": None,
                                            "text_layer": {"present": False, "quality": "none"}},
                   "summary": {"claims": 0, "nanopublications": 0},
                   "claims": [], "nanopublications": [],
                   "boundaries": {"supported": [], "weak_or_unsupported": [],
                                  "not_reported": [], "unresolved": [reason]},
                   "uncertainty": [reason], "artifacts": {},
                   "run": {"tool": C.TOOL_NAME, "version": C.TOOL_VERSION,
                           "method": C.METHOD_VERSION, "schema": C.SCHEMA_VERSION,
                           "generated_at": C.now_utc(), "log": log, "notes": notes}}
        apply_contract(meta, stopped)
        C.save_json(os.path.join(args.outdir, "result.json"), stopped)
        C.save_json(os.path.join(args.outdir, "run.log"), {"log": log, "notes": notes})
        print("[np_run] " + reason, file=sys.stderr)
        return code

    if case_error:
        return stop("Cannot read case: " + case_error, 3)
    pdf = args.pdf
    if not pdf:
        cands = find_material(case, base)
        if cands:
            if len(cands) > 1:
                return run_collection(args, cands, meta)
            pdf = cands[0]["path"]
    if not pdf or not os.path.exists(pdf):
        return stop("no readable material path in case.json or /input", 3)

    doc_path = os.path.join(args.workdir, "doc.json")
    cand_path = os.path.join(args.workdir, "candidates.jsonl")
    draft_path = args.claims or os.path.join(args.workdir, "claims.draft.json")
    bound_path = os.path.join(args.workdir, "claims.bound.json")
    valid_path = os.path.join(args.workdir, "claims.validated.json")
    issues_path = os.path.join(args.workdir, "issues.json")

    print(f"[np_run] material={pdf}")
    extract = [sys.executable, os.path.join(HERE, "np_extract.py"), "--pdf", pdf, "--out", doc_path]
    rc = run(extract, log)
    if rc or not os.path.isfile(doc_path):
        return stop("material is unreadable or has no extractable text; inspect the extraction log", 3)
    doc = C.load_json(doc_path)
    material = {**doc["source"], "text_layer": doc["text_layer"]}
    candidates = [sys.executable, os.path.join(HERE, "np_candidates.py"),
                  "--doc", doc_path, "--out", cand_path, "--atomize"]
    if run(candidates, log):
        return stop("candidate generation failed; inspect the run log", 3, material)
    if not os.path.isfile(draft_path):
        _print_worklist(cand_path, args.top)
        return stop("read " + cand_path + " and author an evidence-bound draft, then rerun with --claims", 2, material)

    export = [sys.executable, os.path.join(HERE, "np_export.py"),
              "--validated", valid_path, "--doc", doc_path, "--outdir", args.outdir]
    if args.case:
        export.extend(["--case", args.case])
    stages = [
        [sys.executable, os.path.join(HERE, "np_bind.py"), "--doc", doc_path,
         "--claims", draft_path, "--out", bound_path, "--report", os.path.join(args.workdir, "bind_report.json")],
        [sys.executable, os.path.join(HERE, "np_validate.py"), "--bound", bound_path,
         "--out", valid_path, "--issues", issues_path],
        export,
    ]
    for stage in stages:
        if run(stage, log):
            return stop(os.path.basename(stage[1]) + " failed; inspect the run log", 3, material)

    result_path = os.path.join(args.outdir, "result.json")
    result = C.load_json(result_path)
    result["run"]["seconds"] = round(time.time() - started, 2)
    result["run"]["log"] = log
    result["run"]["notes"] = notes + result["run"].get("notes", [])
    if meta["task"]:
        result["task"] = meta["task"]
    if meta["case_id"] is not None:
        result["case_id"] = meta["case_id"]
    result["sources"] = [result["material"]]
    result["evidence"] = [{"claim_id": claim["claim_id"], **span}
                          for claim in result["claims"] for span in claim.get("evidence", [])]
    result["change_records"] = result["quality"].get("dropped_duplicates", [])
    finish_result(args, meta, result)
    C.save_json(result_path, result)
    with open(os.path.join(args.outdir, "run.log"), "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"log": log, "notes": notes}, ensure_ascii=False, indent=1))
    print(f"[np_run] status={result['status']} ({result['run']['seconds']}s) "
          f"-> {result_path}")
    return 0 if result["status"] in {"success", "partial"} else 3


def contract_names(spec):
    if isinstance(spec, dict):
        if isinstance(spec.get("properties"), dict):
            return list(dict.fromkeys([*spec["properties"], *spec.get("required", [])]))
        for key in ("required_fields", "required", "fields"):
            if isinstance(spec.get(key), list):
                return contract_names(spec[key])
        return list(spec)
    if isinstance(spec, list):
        names = []
        for field in spec:
            if isinstance(field, str):
                names.append(field)
            elif isinstance(field, dict):
                name = field.get("name") or field.get("field") or field.get("key")
                if isinstance(name, str):
                    names.append(name)
        return names
    return []


def apply_contract(meta, result, extra=None):
    spec = meta.get("output_contract")
    names = contract_names(spec)
    supplied = extra or {}
    for name in names:
        if name in supplied and name not in {"case_id", "status", "claims", "evidence", "nanopublications", "sources"}:
            result[name] = supplied[name]
        else:
            result.setdefault(name, None)
    missing = [name for name in names if result.get(name) is None]
    result["output_contract"] = {"declared_by_platform": spec,
                                 "fulfilled": {n: {"present": result.get(n) is not None} for n in names}}
    if missing and result["status"] == "success":
        result["status"] = "partial"
    if missing:
        result["status_reason"] += ". Missing case fields: " + ", ".join(missing)
        result["uncertainty"].append("Missing case fields: " + ", ".join(missing))


def _print_worklist(path, top):
    rows = [json.loads(l) for l in open(path, encoding="utf-8")]
    print("\n  score  anchor                 section      cue                 text")
    for r in rows[:top]:
        cue = r["relations"][0]["relation"] if r["relations"] else "-"
        print(f"  {r['score']:5.1f}  {r['anchor']:<22} {r['section']:<12} "
              f"{cue:<19} {r['text'][:80]}")


if __name__ == "__main__":
    raise SystemExit(main())
