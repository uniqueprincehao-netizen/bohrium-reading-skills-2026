"""Prepare an editable translation packet and publish the verified bilingual deliverables."""
import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import litpipe as pipe


def digest(batch):
    return hashlib.sha256(batch.read_bytes()).hexdigest()


def prepare(args):
    if (args.work / "meta.json").exists():
        raise SystemExit("Use a fresh work directory for a new case; use deliver to resume.")
    pipe.cmd_prep(args.input, args.work, args.output)
    if not pipe.read_jsonl(args.work / "units.jsonl"):
        raise SystemExit("No readable units. Inspect result.json and use the OCR workflow.")
    pipe.cmd_terms(args.work)
    pipe.cmd_lock(args.work, args.output, glossary=args.glossary, accept_seeds=True)
    pipe.cmd_batch(args.work, include_refs=args.include_refs,
                   scope_pages=pipe._range(args.pages), scope_sections=args.section)
    for path in sorted((args.work / "batches").glob("B*.json")):
        batch = pipe.jload(path)
        packet = {"case_id": batch["case_id"], "batch_id": batch["batch_id"],
                  "batch_sha256": digest(path), "glossary": batch["glossary"],
                  "units": [dict(unit, translation="") for unit in batch["units"]]}
        pipe.jdump(args.work / "drafts" / path.name, packet)


def deliver(args):
    batches = sorted((args.work / "batches").glob("B[0-9]*.json"))
    if not (args.work / "meta.json").is_file():
        raise SystemExit("Run prepare before deliver.")
    ready = []
    for path in batches:
        master = pipe.jload(path)
        draft = pipe.jload(args.work / "drafts" / path.name)
        if not isinstance(draft, dict) or draft.get("batch_sha256") != digest(path):
            raise SystemExit(f"{path.name}: missing draft or changed source batch")
        expected = {u["unit_id"]: u["source"] for u in master["units"]}
        rows = draft.get("units", [])
        if len(rows) != len(expected) or {r["unit_id"] for r in rows} != set(expected):
            raise SystemExit(f"{path.name}: restore all original unit IDs")
        if any(expected[r["unit_id"]] != r.get("source") for r in rows):
            raise SystemExit(f"{path.name}: restore original source text")
        ready.append((path, [r for r in rows if str(r.get("translation") or "").strip()]))
    with TemporaryDirectory() as tmp:
        for path, rows in ready:
            if rows:
                result = Path(tmp) / path.name
                pipe.jdump(result, rows)
                pipe.cmd_ingest(args.work, path, result)
    return pipe.cmd_assemble(args.work, args.output, answers=args.answers, final=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "deliver"))
    parser.add_argument("--input", default="/input", type=Path)
    parser.add_argument("--work", default=Path("/app/work"), type=Path)
    parser.add_argument("--output", default=Path("/app/output"), type=Path)
    parser.add_argument("--glossary", type=Path)
    parser.add_argument("--answers", type=Path)
    parser.add_argument("--pages", help="Page range, e.g. 2-5")
    parser.add_argument("--section", action="append")
    parser.add_argument("--include-refs", action="store_true")
    args = parser.parse_args()
    return prepare(args) if args.action == "prepare" else deliver(args)


if __name__ == "__main__":
    raise SystemExit(main())
