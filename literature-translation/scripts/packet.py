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
    pipe.cmd_prep(args.input, args.work, args.output, text_override=args.text_override)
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
    current_units = {u["unit_id"]: u["source"] for u in pipe.read_jsonl(args.work / "units.jsonl")}
    case_id = pipe.jload(args.work / "meta.json")["case_id"]
    compact = {}
    if args.replies:
        for row in pipe.read_jsonl(args.replies):
            key = (row["batch_sha256"], row["unit_id"])
            if key in compact or not isinstance(row.get("translation"), str):
                raise SystemExit(f"Duplicate or invalid reply: {key[1]}")
            compact[key] = row
    ready = []
    seen = set()
    for path in batches:
        master = pipe.jload(path)
        checksum = digest(path)
        draft = pipe.jload(args.work / "drafts" / path.name)
        if not isinstance(draft, dict) or draft.get("batch_sha256") != checksum:
            raise SystemExit(f"{path.name}: missing draft or changed source batch")
        expected = {u["unit_id"]: u["source"] for u in master["units"]}
        if master["case_id"] != case_id or any(current_units.get(uid) != source for uid, source in expected.items()):
            raise SystemExit(f"{path.name}: 原文已经更新，请在新的工作目录 prepare 并核对草稿。")
        rows = draft.get("units", [])
        if len(rows) != len(expected) or {r["unit_id"] for r in rows} != set(expected):
            raise SystemExit(f"{path.name}: restore all original unit IDs")
        for row in rows:
            uid = row["unit_id"]
            if row.get("source") != expected[uid]:
                raise SystemExit(f"{path.name}: source changed for {uid}")
            key = (checksum, uid)
            seen.add(key)
            reply = compact.get(key, row)
            translation = reply.get("translation", "")
            if not isinstance(translation, str):
                raise SystemExit(f"{path.name}: expected a translation string for {uid}")
            if translation.strip():
                ready.append({"unit_id": uid, "translation": translation.strip(),
                              "notes": str(reply.get("notes") or ""),
                              "source_hash": pipe.extract.sha256_text(expected[uid]),
                              "batch_id": master["batch_id"]})
    if compact.keys() - seen:
        raise SystemExit("Replies refer to an unknown or outdated batch or unit.")
    # Keep translations from other scoped batches. Blanking a current draft retracts it.
    active = {uid for _, uid in seen}
    dest = args.work / "translations.jsonl"
    prior = [r for r in pipe.read_jsonl(dest) if r["unit_id"] not in active]
    with TemporaryDirectory(dir=args.work) as tmp:
        staged = Path(tmp) / dest.name
        pipe.write_jsonl(staged, prior + ready)
        staged.replace(dest)
    return pipe.cmd_assemble(args.work, args.output, answers=args.answers, fields=args.fields, final=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "deliver"))
    parser.add_argument("--input", default="/input", type=Path)
    parser.add_argument("--work", default=Path("/app/work"), type=Path)
    parser.add_argument("--output", default=Path("/app/output"), type=Path)
    parser.add_argument("--text-override", action="append", help="OCR text, e.g. D2=page-text.md")
    parser.add_argument("--glossary", type=Path)
    parser.add_argument("--answers", type=Path)
    parser.add_argument("--fields", type=Path, help="JSON object of case-specific result fields")
    parser.add_argument("--replies", type=Path, help="UTF-8 JSONL keyed by batch_sha256 and unit_id")
    parser.add_argument("--pages", help="Page range, e.g. 2-5")
    parser.add_argument("--section", action="append")
    parser.add_argument("--include-refs", action="store_true")
    args = parser.parse_args()
    try:
        return prepare(args) if args.action == "prepare" else deliver(args)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"JSON 不完整或格式错误，修复草稿或字段文件后重试：{exc}") from None


if __name__ == "__main__":
    raise SystemExit(main())
