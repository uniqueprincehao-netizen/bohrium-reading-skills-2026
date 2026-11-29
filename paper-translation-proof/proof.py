"""Create an aligned bilingual edition from actual source passages and agent translations."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".tmp")
    part.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf8")
    part.replace(path)


def tokens(pattern, text):
    return Counter(re.findall(pattern, text, re.I))


def check(original, translated, terms):
    if not translated.strip():
        return ["missing_translation"]
    errors = []
    checks = {"numbers": r"[+\-−]?\d+(?:\.\d+)?", "citations": r"\[\d+(?:\s*[,–-]\s*\d+)*\]",
              "math": r"\$[^$\n]+\$", "units": r"(?<![a-z])(?:mm|cm|ms|kPa|MPa|kg|mV|μm|nm|°C|%)(?![a-z])"}
    for name, regex in checks.items():
        if tokens(regex, original.replace("−", "-")) != tokens(regex, translated.replace("−", "-")):
            errors.append(name)
    for a, b in terms.items():
        if re.search(r"(?<!\w)" + re.escape(a) + r"(?!\w)", original, re.I) and b not in translated:
            errors.append("term: " + a)
    if re.search(r"\b(not|never|cannot|no evidence)\b", original, re.I) and not re.search(r"不|未|无|不能|否|not|never|cannot", translated, re.I):
        errors.append("review negation")
    return errors


def run(case, segments, draft, out):
    if len({s["id"] for s in segments}) != len(segments):
        raise ValueError("Duplicate source segment ID")
    rows, issues, parameters = [], [], []
    terms = draft.get("terms", {})
    targets = draft.get("translations", {})
    for s in segments:
        key = s["id"]
        entry = targets.get(key, {})
        translated = entry.get("text", "")
        fingerprint = hashlib.sha256(s["source"].encode()).hexdigest()
        flags = check(s["source"], translated, terms)
        if not s["source"].strip():
            flags.append("unreadable source: inspect original page")
        if entry.get("source_hash", fingerprint) != fingerprint:
            flags.append("source changed since translation")
        row = dict(s, translation=translated, source_hash=fingerprint, review=flags, note=entry.get("note", ""))
        rows.append(row)
        issues.extend({"id": key, "reason": f} for f in flags)
        for m in re.finditer(r"(?<!\w)([a-zA-Z][a-zA-Z_0-9]{0,15})\s*=\s*([+\-−]?\d+(?:\.\d+)?)", s["source"]):
            parameters.append({"segment": key, "location": s["location"], "name": m[1], "value": m[2], "source_match": m[0]})
    for key in targets.keys() - {s["id"] for s in segments}:
        issues.append({"id": key, "reason": "translation has no source"})
    issues += draft.get("limitations", [])
    if not rows:
        issues.append({"reason": "no readable passage in requested scope"})
    result = {"case_id": case["case_id"], "translation": rows, "main_result": rows, "parameters": parameters,
              "terms": terms, "evidence": [{"id": s["id"], "document": s["document"], "location": s["location"]} for s in segments],
              "sources": sorted({s["document"] for s in segments}), "uncertainty": issues,
              "change_records": draft.get("change_records", []), "figure_comparisons": draft.get("figure_comparisons", [])}
    spec = case.get("output_contract", {})
    fields = spec.get("properties", spec.get("fields", spec.get("required", spec))) if isinstance(spec, dict) else spec
    for field in fields or []:
        name = field.get("name") or field.get("field") if isinstance(field, dict) else field
        if name and name not in result and name != "status":
            result[name] = draft.get("fields", {}).get(name)
            if result[name] is None:
                issues.append({"field": name, "reason": "unresolved contract field"})
    result["status"] = "partial" if issues else "success"
    write(out / "result.json", result)
    md = ["# 双语对照", ""]
    for row in rows:
        md += [f"## {row['document']} · {row['location']}", "", row["source"], "", row["translation"] or "〔待译〕", ""]
    (out / "bilingual.md").write_text("\n".join(md), encoding="utf8")
    print(result["status"], len(rows), "segments,", len(issues), "review items")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--case", type=Path, default=Path("/input/case.json"))
    p.add_argument("--segments", type=Path, default=Path("/app/work/segments.json"))
    p.add_argument("--draft", type=Path, default=Path("/app/work/draft.json"))
    p.add_argument("--out", type=Path, default=Path("/app/output"))
    a = p.parse_args()
    run(load(a.case), load(a.segments), load(a.draft) if a.draft.exists() else {}, a.out)
