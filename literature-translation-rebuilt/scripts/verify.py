"""Verify translation literals, source quotes, and required JSON fields."""
from collections import Counter
import re
import unicodedata

NUMERIC = r"[+-]?\d+(?:[.,]\d+)*(?:[eE][+-]?\d+)?"
NUMBER = re.compile(r"(?<![A-Za-z0-9_.])" + NUMERIC + r"(?!\d|\.\d)")
INEQUALITY = re.compile(r"(<=|>=|[<>≤≥])\s*(" + NUMERIC + r")(?!\d|\.\d)")
UNIT = re.compile(
    NUMBER.pattern + r"\s*(个百分点|毫秒|微秒|纳秒|千克|毫克|微克|千米|毫米|厘米|"
    r"微米|纳米|毫升|微升|摄氏度|千帕|兆帕|帕斯卡|分钟|小时|秒|米|克|"
    r"percentage points?|percent|°\s*C|µs|μs|ns|ms|mm|cm|km|µm|μm|nm|"
    r"kg|mg|µg|μg|mL|µL|μL|MPa|kPa|Pa|Hz|s|min|h|m|g|%)(?![A-Za-z/])"
)
UNIT_ALIASES = {
    "个百分点": "pp", "percentage point": "pp", "percentage points": "pp",
    "percent": "%", "毫秒": "ms", "微秒": "μs", "纳秒": "ns",
    "千克": "kg", "毫克": "mg", "微克": "μg", "克": "g",
    "千米": "km", "米": "m", "厘米": "cm", "毫米": "mm", "微米": "μm", "纳米": "nm",
    "毫升": "mL", "微升": "μL", "摄氏度": "°C",
    "千帕": "kPa", "兆帕": "MPa", "帕斯卡": "Pa",
    "秒": "s", "分钟": "min", "小时": "h",
}
LABEL = re.compile(
    r"(?i)(\b(?:figures?|figs?\.?|tables?|equations?|eqs?\.?)|公式|[图表式])"
    r"\s*\(?\s*(\d+(?:\.\d+)*[a-z]?)"
)
LABEL_KIND = {"图": "figure", "表": "table", "式": "equation", "公式": "equation"}
MATH = re.compile(r"(?s)(?<!\\)\$\$(.+?)(?<!\\)\$\$|(?<![\\$])\$([^$\n]+?)(?<!\\)\$(?!\$)"
                  r"|\\\((.*?)\\\)|\\\[(.*?)\\\]")
CITATION = re.compile(r"\[\s*\d+(?:\s*(?:[,–—-])\s*\d+)*\s*\]")
TYPES = {"array": list, "object": dict, "string": str, "integer": int,
         "number": (float, int), "boolean": bool, "null": type(None)}


def normalized(text):
    return unicodedata.normalize("NFKC", text).replace("−", "-").replace("–", "-")


def number_units(text):
    pairs = []
    for match in UNIT.finditer(text):
        unit = match[1]
        name = "°C" if unit.startswith("°") else UNIT_ALIASES.get(unit, unit)
        pairs.append((NUMBER.match(match[0])[0], name))
    return pairs


def inequalities(text):
    equivalent = {"<=": "≤", ">=": "≥"}
    return [(equivalent.get(op, op), value) for op, value in INEQUALITY.findall(text)]


def figure_labels(text):
    found = []
    for kind, label in LABEL.findall(text):
        kind = kind.lower()
        category = LABEL_KIND.get(kind)
        if category is None:
            category = next(name for name in ("figure", "equation", "table") if name.startswith(kind[:2]))
        found.append((category, label.lower()))
    return found


def math_spans(text):
    return [" ".join(next(part for part in m.groups() if part is not None).split())
            for m in MATH.finditer(text)]


def term_pattern(term):
    # Word boundaries apply to Latin identifiers. Chinese terms can be adjacent.
    left = r"(?<![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", term) else ""
    right = r"(?![A-Za-z0-9_])" if re.search(r"[A-Za-z0-9_]$", term) else ""
    return left + re.escape(term) + right


def translation_checks(unit, target, glossary):
    source = unit["source"]
    left, right = normalized(source), normalized(target)
    checks = (
        ("numbers", NUMBER.findall(left), NUMBER.findall(right)),
        ("inequalities", inequalities(left), inequalities(right)),
        ("number_units", number_units(left), number_units(right)),
        ("figure_table_formula_labels", figure_labels(left), figure_labels(right)),
        ("math_spans", math_spans(source), math_spans(target)),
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
        if re.search(term_pattern(normalized(term)), left, re.I) and normalized(expected).casefold() not in right.casefold():
            issues.append({"kind": "terminology", "unit_id": unit["unit_id"], "term": term, "expected": expected})
    if left.casefold() == right.casefold() and any(c.isalpha() for c in MATH.sub("", source)):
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
