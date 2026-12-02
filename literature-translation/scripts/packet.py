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


def read_draft(path, checksum, expected):
    draft = pipe.jload(path)
    if not isinstance(draft, dict) or draft.get("batch_sha256") != checksum:
        raise ValueError("missing draft or changed source batch")
    rows = draft.get("units")
    if (not isinstance(rows, list) or len(rows) != len(expected)
            or any(not isinstance(r, dict) or not isinstance(r.get("unit_id"), str) for r in rows)
            or {r["unit_id"] for r in rows} != set(expected)):
        raise ValueError("restore all original unit IDs")
    for row in rows:
        uid = row["unit_id"]
        if row.get("source") != expected[uid]:
            raise ValueError(f"source changed for {uid}")
    return rows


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
    skipped = {}
    problems = []
    for path in batches:
        master = pipe.jload(path)
        checksum = digest(path)
        expected = {u["unit_id"]: u["source"] for u in master["units"]}
        if master["case_id"] != case_id or any(current_units.get(uid) != source for uid, source in expected.items()):
            raise SystemExit(f"{path.name}: 原文已经更新，请在新的工作目录 prepare 并核对草稿。")
        try:
            rows = read_draft(args.work / "drafts" / path.name, checksum, expected)
            if args.checkpoint and any(not isinstance(row.get("translation", ""), str) for row in rows):
                raise ValueError("draft includes a non-string translation")
        except (OSError, ValueError) as exc:
            if not args.checkpoint:
                raise SystemExit(f"{path.name}: {exc}") from None
            skipped.update(expected)
            problems.append({"type": "draft_unusable", "batch": path.name,
                             "reason": str(exc), "unit_ids": list(expected)})
            continue
        for row in rows:
            uid = row["unit_id"]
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
    prior = []
    for row in pipe.read_jsonl(dest):
        uid = row["unit_id"]
        if uid in active:
            continue
        if uid in skipped and row.get("source_hash") != pipe.extract.sha256_text(skipped[uid]):
            continue
        prior.append(row)
    with TemporaryDirectory(dir=args.work) as tmp:
        staged = Path(tmp) / dest.name
        pipe.write_jsonl(staged, prior + ready)
        staged.replace(dest)
    if not problems:
        return pipe.cmd_assemble(args.work, args.output, answers=args.answers, fields=args.fields, final=True)
    with TemporaryDirectory(dir=args.work) as tmp:
        report = Path(tmp) / "draft-issues.json"
        pipe.jdump(report, problems)
        return pipe.cmd_assemble(args.work, args.output, answers=args.answers, fields=args.fields,
                                 uncertainty=report, final=True, force_status="partial")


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
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--replies", type=Path, help="UTF-8 JSONL keyed by batch_sha256 and unit_id")
    inputs.add_argument("--checkpoint", action="store_true", help="Deliver valid drafts and record unusable batches")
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
