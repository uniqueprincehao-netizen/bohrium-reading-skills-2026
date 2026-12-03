"""Verify translation literals, source quotes, and required JSON fields."""
from collections import Counter
import re
import unicodedata

NUMBER = re.compile(r"(?<![A-Za-z0-9_.])(?:[+\-−]?\d+(?:[.,]\d+)*)(?:[eE][+\-]?\d+)?(?!\d|\.\d)")
LABEL = re.compile(r"(?i)(?:\b(?:fig(?:ure)?\.?|table|eq(?:uation)?\.?)\s*|[图表式]\s*[(（]?\s*)(\d+(?:\.\d+)*(?:[a-z])?)")
CITATION = re.compile(r"\[\s*\d+(?:\s*(?:[,–—-])\s*\d+)*\s*\]")
TYPES = {"array": list, "object": dict, "string": str, "integer": int,
         "number": (float, int), "boolean": bool, "null": type(None)}


def normalized(text):
    return unicodedata.normalize("NFKC", text).replace("−", "-").replace("–", "-")


def translation_checks(unit, target, glossary):
    source = unit["source"]
    left, right = normalized(source), normalized(target)
    checks = (
        ("numbers", NUMBER.findall(left), NUMBER.findall(right)),
        ("figure_table_formula_labels", [v.lower() for v in LABEL.findall(left)],
         [v.lower() for v in LABEL.findall(right)]),
        ("citations", [v.replace(" ", "") for v in CITATION.findall(left)],
         [v.replace(" ", "") for v in CITATION.findall(right)]),
    )
    issues = []
    for key, before, after in checks:
        missing = list((Counter(before) - Counter(after)).elements())
        added = list((Counter(after) - Counter(before)).elements())
        if missing or added:
            issues.append({"kind": key, "unit_id": unit["unit_id"], "missing": missing, "added": added})
    for term, expected in glossary.items():
        if re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", left, re.I) and expected.casefold() not in right.casefold():
            issues.append({"kind": "terminology", "unit_id": unit["unit_id"], "term": term, "expected": expected})
    if left.casefold() == right.casefold() and any(c.isalpha() for c in source):
        issues.append({"kind": "unchanged_text", "unit_id": unit["unit_id"]})
    return issues


def evidence_for(entries, units):
    evidence, issues = [], []
    for i, row in enumerate(entries, 1):
        uid = row.get("unit_id") if isinstance(row, dict) else None
        unit = units.get(uid) if isinstance(uid, str) else None
        quote = row.get("quote") if isinstance(row, dict) else None
        if not unit or not isinstance(quote, str) or not quote.strip():
            issues.append({"kind": "missing_evidence", "entry": i})
            continue
        start = row.get("char_start")
        if start is None:
            start = unit["source"].find(quote)
            if start >= 0 and unit["source"].find(quote, start + 1) != -1:
                start = -1
        if not isinstance(start, int) or isinstance(start, bool) or start < 0 or unit["source"][start:start+len(quote)] != quote:
            issues.append({"kind": "quote_not_verifiable", "entry": i, "unit_id": uid})
            continue
        evidence.append({**row, **{key: unit[key] for key in ("path", "source_id", "page", "anchor", "source_sha256")},
                         "char_start": start, "char_end": start+len(quote)})
    return evidence, issues


def contract_fields(contract):
    if isinstance(contract, list):
        return {k if isinstance(k, str) else (k.get("name") or k.get("field")): k
                for k in contract if isinstance(k, (str, dict))}
    if not isinstance(contract, dict):
        return {}
    props = contract.get("properties", contract.get("fields"))
    if isinstance(props, (list, dict)):
        fields = contract_fields(props) if isinstance(props, list) else dict(props)
    else:
        fields = {k: v for k, v in contract.items()
                  if k not in {"required", "type", "$schema", "description", "additionalProperties"}}
    required = contract.get("required")
    if isinstance(required, list):
        for field in required:
            if isinstance(field, str):
                fields.setdefault(field, {})
    return {k: v for k, v in fields.items() if isinstance(k, str)}


def validates(value, schema):
    if isinstance(schema, str):
        aliases = {"list": "array", "dict": "object", "str": "string"}
        schema = {"type": aliases.get(schema, schema)} if schema in TYPES or schema in aliases else {}
    if not isinstance(schema, dict):
        return value is not None
    kind = schema.get("type")
    if kind == "number" or kind == "integer":
        if isinstance(value, bool):
            return False
    if isinstance(kind, str) and kind in TYPES and not isinstance(value, TYPES[kind]):
        return False
    if isinstance(kind, list) and not any(validates(value, {"type": t}) for t in kind if isinstance(t, str)):
        return False
    eligible = schema.get("enum")
    if isinstance(eligible, list) and value not in eligible:
        return False
    if isinstance(value, dict):
        required = schema.get("required", [])
        if isinstance(required, list) and any(key not in value for key in required if isinstance(key, str)):
            return False
        props = schema.get("properties", {})
        if isinstance(props, dict):
            if schema.get("additionalProperties") is False and any(key not in props for key in value):
                return False
            if not all(key not in value or validates(value[key], sub) for key, sub in props.items()):
                return False
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        return all(validates(item, schema["items"]) for item in value)
    return value is not None or kind == "null" or isinstance(kind, list) and "null" in kind
