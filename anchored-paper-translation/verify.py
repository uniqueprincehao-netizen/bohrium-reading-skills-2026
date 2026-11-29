"""Audit source coverage, scoped glossary terms and source anchors before delivery."""
import argparse
import json
import re
from collections import Counter
from pathlib import Path


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def numbers(text):
    return Counter(re.findall(r"[+−-]?\d+(?:\.\d+)?", text.replace("−", "-")))


def inspect(manifest, rows, glossary):
    issues = []
    expected = [x["id"] for x in manifest]
    received = [x["id"] for x in rows]
    if not expected:
        issues.append("empty source scope")
    for title, keys in (("source", expected), ("translation", received)):
        for key, count in Counter(keys).items():
            if count > 1:
                issues.append(f"{key}: duplicate {title} id")
    if received != expected:
        issues.append("translated IDs differ from source order or scope")
    by_id = {x["id"]: x for x in rows}
    for src in manifest:
        key = src["id"]
        row = by_id.get(key)
        if row is None:
            issues.append(f"{key}: missing segment")
            continue
        for field in ("document", "location", "source"):
            if not src.get(field) or row.get(field) != src[field]:
                issues.append(f"{key}: verify {field}")
        text = row.get("translation", "")
        if not isinstance(text, str) or not text.strip():
            issues.append(f"{key}: empty translation")
            continue
        references = re.findall(r"\\(?:auto|eq|page)?ref\{([^}]+)\}", src["source"])
        for label in references:
            resolved = row.get("references", {}).get(label)
            if label not in text and not (isinstance(resolved, str) and resolved.strip() and resolved in text):
                issues.append(f"{key}: missing cross-reference {label}")
        for term in glossary:
            if "ids" in term and key not in term["ids"]:
                continue
            if term["source"].casefold() in src["source"].casefold() and term["target"].casefold() not in text.casefold():
                issues.append(f"{key}: check {term['source']} → {term['target']}")
        for evidence in row.get("bindings", []):
            if not evidence["original"] or evidence["original"] not in src["source"]:
                issues.append(f"{key}: original binding quote not found")
            if not evidence["translated"] or evidence["translated"] not in text:
                issues.append(f"{key}: translated binding quote not found")
            if numbers(evidence["original"]) != numbers(evidence["translated"]):
                issues.append(f"{key}: check quantity within binding")
        if numbers(src["source"]) != numbers(text):
            issues.append(f"{key}: check numbers against source")
    return issues


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("manifest", type=Path)
    p.add_argument("rows", type=Path)
    p.add_argument("terms", type=Path)
    p.add_argument("--case", type=Path)
    p.add_argument("--result", type=Path)
    a = p.parse_args()
    if bool(a.case) != bool(a.result):
        p.error("--case and --result must be supplied together")
    rows = read(a.rows)
    issues = inspect(read(a.manifest), rows, read(a.terms))
    if a.case:
        case, result = read(a.case), read(a.result)
        if "case_id" not in case or "case_id" not in result or json.dumps(case["case_id"]) != json.dumps(result["case_id"]):
            issues.append("case_id differs from input")
        translation = result.get("translation")
        if isinstance(translation, str):
            compact = lambda s: " ".join(s.split())
            start = 0
            text = compact(translation)
            for row in rows:
                segment = compact(row.get("translation", ""))
                if segment:
                    found = text.find(segment, start)
                    if found == -1:
                        issues.append(f"{row['id']}: reviewed translation missing or reordered in result")
                    else:
                        start = found + len(segment)
        contract = case.get("output_contract", {})
        if isinstance(contract, dict) and any(k in contract for k in ("properties", "required", "$schema")):
            try:
                from jsonschema.validators import validator_for
            except ImportError:
                issues.append("JSON Schema validation unavailable; review case contract")
            else:
                validator = validator_for(contract)
                validator.check_schema(contract)
                issues.extend(f"{e.json_path}: {e.message}" for e in validator(contract).iter_errors(result))
        else:
            fields = contract.get("fields", contract) if isinstance(contract, dict) else contract
            for field in fields or []:
                name = field.get("name") or field.get("field") if isinstance(field, dict) else field
                if name and name not in result:
                    issues.append(f"result missing field {name}")
    print(json.dumps({"issues": issues}, ensure_ascii=False, indent=2))
    raise SystemExit(1 if issues else 0)
