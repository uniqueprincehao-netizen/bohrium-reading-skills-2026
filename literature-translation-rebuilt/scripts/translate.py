"""Prepare source paragraphs and assemble a source-anchored translation."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from source import collect
from verify import contract_fields, evidence_for, translation_checks, validates


def read(path, default=None):
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else default


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as file:
        tmp = Path(file.name)
        file.write(text.encode("utf-8"))
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def save(path, value):
    write(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def batches(units, limit=6500):
    group, length = [], 0
    for unit in units:
        cost = len(unit["source"]) + 100
        if group and length + cost > limit:
            yield group
            group, length = [], 0
        group.append(unit)
        length += cost
    if group:
        yield group


def original_case(root):
    try:
        case = read(root / "case.json")
        if not isinstance(case, dict):
            raise ValueError("case.json must contain an object")
        return case, []
    except (OSError, ValueError) as exc:
        return {}, [{"kind": "case_unreadable", "reason": str(exc)}]


def prepare(args):
    case, issues = original_case(args.input)
    if not case and issues:
        docs, units, source_issues = [], [], []
    else:
        docs, units, source_issues = collect(args.input, case)
    fingerprint = sha256(json.dumps([case, docs, units], ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    batch_dir = args.work / "batches"
    for cached in batch_dir.glob("[0-9][0-9][0-9].json"):
        cached.unlink()
    previous = None
    for number, group in enumerate(batches(units), 1):
        context = None
        if previous is not None and previous["source_id"] == group[0]["source_id"]:
            context = {"unit_id": previous["unit_id"], "source_tail": previous["source"][-320:]}
        save(args.work / "batches" / f"{number:03d}.json", {
            "case_fingerprint": fingerprint, "units": group, "previous_context": context,
            "translations": [{"unit_id": u["unit_id"], "source_sha256": u["source_sha256"], "target": ""}
                             for u in group],
        })
        previous = group[-1]
    save(args.work / "source.json", {"case": case, "fingerprint": fingerprint, "root": str(args.input),
                                      "sources": docs, "units": units, "issues": issues + source_issues})
    return publish(args, use_drafts=False)


def scoped_units(units, scope, issues):
    if scope is None:
        return units
    if not isinstance(scope, list) or not scope or any(not isinstance(i, str) for i in scope):
        issues.append({"kind": "invalid_scope", "reason": "scope.json must be a nonempty array of unit IDs"})
        return units
    keys = set(scope)
    unknown = sorted(keys - {u["unit_id"] for u in units})
    if unknown:
        issues.append({"kind": "unknown_scope_units", "unit_ids": unknown})
    return [u for u in units if u["unit_id"] in keys]


def load_optional(path, kind, issues):
    try:
        value = read(path)
        if value is None:
            return kind()
        if isinstance(value, kind):
            return value
        raise ValueError(f"Expected {kind.__name__}")
    except (OSError, ValueError) as exc:
        issues.append({"kind": "invalid_work_file", "file": path.name, "reason": str(exc)})
        return kind()


def load_drafts(work, fingerprint, units, issues):
    current = {u["unit_id"]: u for u in units}
    data, conflicts = {}, set()
    for path in sorted((work / "drafts").glob("*.json")):
        batch = load_optional(path, dict, issues)
        rows = batch.get("translations")
        if batch.get("case_fingerprint") != fingerprint or not isinstance(rows, list):
            issues.append({"kind": "invalid_draft", "file": path.name})
            continue
        for row in rows:
            uid = row.get("unit_id") if isinstance(row, dict) else None
            if not isinstance(uid, str):
                issues.append({"kind": "invalid_draft_row", "file": path.name})
                continue
            u = current.get(uid)
            if not u:
                continue
            target = row.get("target")
            if row.get("source_sha256") != u["source_sha256"] or not isinstance(target, str):
                issues.append({"kind": "unverified_draft", "file": path.name, "unit_id": uid})
                continue
            if not target.strip():
                continue
            value = target.strip()
            if uid in conflicts:
                continue
            if uid in data and data[uid] != value:
                issues.append({"kind": "ambiguous_draft", "unit_id": uid})
                conflicts.add(uid)
                data.pop(uid)
            else:
                data[uid] = value
    return data


def apply_contract(result, case, extras, gaps):
    contract = case.get("output_contract", {})
    wanted = contract_fields(contract)
    output = dict(result)
    for key, schema in wanted.items():
        kind = schema.get("type") if isinstance(schema, dict) else schema
        val = result.get(key)
        if key == "translation" and kind in ("array", "list"):
            val = result["bilingual"]
        if key not in {"case_id", "status", "status_reason", "uncertainty", "sources", "evidence",
                       "change_records", "bilingual", "artifacts", "qa"} and key in extras:
            if key != "translation":
                val = extras[key]
        if key == "status" and isinstance(schema, dict):
            options = schema.get("enum")
            equivalents = {
                "success": ("complete", "completed", "成功", "完成"),
                "partial": ("partial_success", "incomplete", "部分完成", "部分成功"),
                "failed": ("cannot_determine", "failure", "无法判断", "失败"),
            }
            if isinstance(options, list) and val not in options:
                val = next((s for s in equivalents[val] if s in options), val)
        if not validates(val, schema):
            gaps.append({"kind": "output_contract", "field": key})
            if key != "case_id":
                val = None
        output[key] = val
    if isinstance(contract, dict) and contract.get("additionalProperties") is False:
        output = {key: output[key] for key in wanted}
        output.setdefault("case_id", result["case_id"])
    return output


def publish(args, use_drafts=True):
    doc = read(args.work / "source.json")
    if not isinstance(doc, dict):
        raise ValueError("Run prepare first")
    case, docs, unit_list = doc["case"], doc["sources"], doc["units"]
    issues = list(doc["issues"])
    if use_drafts:
        root = Path(doc["root"])
        for source in docs:
            path = (root / source["path"]).resolve()
            if not path.is_file() or sha256(path.read_bytes()).hexdigest() != source["sha256"]:
                raise ValueError(f"Source file changed: {source['path']}. Run prepare again.")
    scope_path = args.work / "scope.json"
    scope = load_optional(scope_path, list, issues) if use_drafts and scope_path.exists() else None
    units = scoped_units(unit_list, scope, issues)
    drafts = load_drafts(args.work, doc["fingerprint"], units, issues) if use_drafts else {}
    gloss = load_optional(args.work / "glossary.json", dict, issues) if use_drafts else {}
    glossary = {term: target for term, target in gloss.items()
                if term.strip() and isinstance(target, str) and target.strip()}
    extras = load_optional(args.work / "fields.json", dict, issues) if use_drafts else {}
    evidence_rows = load_optional(args.work / "evidence.json", list, issues) if use_drafts else []
    evidence, evidence_issues = evidence_for(evidence_rows, {u["unit_id"]: u for u in units})
    issues.extend(evidence_issues)
    seen, missing = [], []
    for unit in units:
        target = drafts.get(unit["unit_id"])
        if target:
            flags = translation_checks(unit, target, glossary)
            issues.extend(flags)
            if any(f["kind"] == "unchanged_text" for f in flags):
                target = None
        seen.append({**unit, "translation": target})
        if not target:
            missing.append(unit["unit_id"])
    if missing:
        issues.append({"kind": "untranslated_units", "unit_ids": missing})

    qa = {"selected": len(units), "translated": len(units)-len(missing),
          "untranslated": len(missing), "flags": issues}
    status = "failed" if not units else "partial" if issues else "success"
    result = {
        "case_id": case.get("case_id", case.get("caseId", case.get("id"))),
        "status": status,
        "status_reason": {"failed": "No readable source units in scope.",
                          "partial": "See source, translation, and contract issues.",
                          "success": "Selected units translated and deterministic checks passed."}[status],
        "sources": docs, "bilingual": seen,
        "translation": "\n\n".join(x["translation"] for x in seen if x["translation"]),
        "evidence": evidence, "uncertainty": issues, "qa": qa, "terminology": glossary,
        "change_records": [{"unit_id": r["unit_id"], "action": "translated", "source_sha256": r["source_sha256"]}
                           for r in seen if r["translation"]],
        "artifacts": ["bilingual.md", "qa.json"],
    }
    gaps = []
    apply_contract(result, case, extras, gaps)
    if gaps:
        issues.extend(g for g in gaps if g not in issues)
        if status == "success":
            result["status"] = "partial"
        result["status_reason"] = "Output contract has unresolved fields. See qa.json."
    verified = apply_contract(result, case, extras, [])
    markdown = ["# Bilingual translation", ""]
    for row in seen:
        locator = f"PDF page {row['page']} · " if row["page"] else ""
        markdown.extend([f"## {row['unit_id']} · {locator}{row['path']}", "",
                         row["source"], "", row["translation"] or "_Pending translation_", ""])
    write(args.output / "bilingual.md", "\n".join(markdown))
    save(args.output / "qa.json", qa)
    save(args.output / "result.json", verified)
    print(json.dumps({"status": result["status"], "translated": qa["translated"], "selected": qa["selected"],
                      "issues": len(issues)}, ensure_ascii=False))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "build"))
    parser.add_argument("--input", type=Path, default=Path("/input"))
    parser.add_argument("--work", type=Path, default=Path("/app/work"))
    parser.add_argument("--output", type=Path, default=Path("/app/output"))
    args = parser.parse_args()
    args.input = args.input.resolve()
    try:
        return prepare(args) if args.action == "prepare" else publish(args)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
