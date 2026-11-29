"""Edition builder. The calling agent supplies translations after reading the source."""
import argparse
import re
from collections import Counter
from pathlib import Path
from source import contract, digest, paragraphs, read, save


def find_materials(input_dir, case):
    supported = {".pdf", ".docx", ".xml", ".json", ".md", ".txt"}
    declared = case.get("materials") or case.get("documents") or case.get("files") or []
    if not isinstance(declared, list):
        declared = [declared]
    names = []
    for entry in declared:
        name = entry if isinstance(entry, str) else entry.get("path") if isinstance(entry, dict) else None
        if isinstance(name, str) and Path(name).suffix.lower() in supported:
            names.append(name)
    if names:
        return names
    return [str(f.relative_to(input_dir)) for f in sorted(input_dir.rglob("*"))
            if f.is_file() and f.suffix.lower() in supported
            and f.name.lower() not in {"case.json", "task.md", "readme.md", "corpus-manifest.json"}]


def index(args, case):
    items, gaps = [], []
    names = args.paper or find_materials(args.input, case)
    if not names:
        gaps.append("No paper was found in the case or input directory")
    for name in dict.fromkeys(names):
        path = args.input / name
        try:
            rows = []
            for loc, text in paragraphs(path):
                if text.strip():
                    rows.append((loc, text))
                elif path.suffix.lower() == ".pdf":
                    gaps.append(f"{name} {loc}: no text layer; check the page image and OCR as needed")
            if not rows:
                gaps.append(f"{name}: no readable paragraphs; obtain page-aligned text or OCR")
            for n, (loc, text) in enumerate(rows):
                key = digest(f"{name}\n{loc}\n{n}\n{text}")[:24]
                if args.only_location and loc not in args.only_location:
                    continue
                items.append({"id": key, "document": name, "location": loc, "source": text})
        except Exception as exc:
            gaps.append(f"{name}: {type(exc).__name__}: {exc}")
    if args.only_location:
        gaps.extend("Requested location not found: " + x for x in sorted(set(args.only_location) - {r["location"] for r in items}))
    save(args.work / "index.json", {"case_id": case["case_id"], "items": items, "gaps": gaps})
    if not (args.work / "edits.json").exists():
        save(args.work / "edits.json", {"translations": {}, "glossary": {}, "fields": {}})


def publish(args, case):
    ledger = read(args.work / "index.json")
    if ledger["case_id"] != case["case_id"]:
        raise ValueError("Workspace case_id differs from input")
    edits = read(args.work / "edits.json")
    rows, issues = [], list(ledger["gaps"])
    ids = {x["id"] for x in ledger["items"]}
    translations = edits["translations"]
    unknown = set(translations) - ids
    if unknown:
        issues.append(f"{len(unknown)} obsolete source IDs ignored; review changed material")
    for unit in ledger["items"]:
        target = translations.get(unit["id"], "").strip()
        flags = []
        if not target:
            flags.append("untranslated")
        else:
            def numbers(text):
                return Counter(re.findall(r"\d+(?:[.,]\d+)*", text))
            if numbers(unit["source"]) != numbers(target):
                flags.append("review numeric values and reference labels")
            for term, preferred in edits.get("glossary", {}).items():
                if re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", unit["source"], re.I) and preferred not in target:
                    flags.append(f"review term {term} → {preferred}")
        rows.append(dict(unit, translation=target, review=flags))
        issues.extend(f"{unit['document']} {unit['location']}: {flag}" for flag in flags)
    done = sum(bool(row["translation"]) for row in rows)
    previous = read(args.out / "result.json") if (args.out / "result.json").exists() else {}
    old = {r["id"]: r["translation"] for r in previous.get("translation", [])} if previous.get("case_id") == case["case_id"] else {}
    changes = list(previous.get("change_records", [])) if previous.get("case_id") == case["case_id"] else []
    for row in rows:
        before, after = old.get(row["id"], ""), row["translation"]
        if before != after:
            changes.append({"id": row["id"], "before": before, "after": after})
    anchors = [{k: r[k] for k in ("id","document","location")} for r in rows]
    result = {"case_id": case["case_id"], "status": "success" if rows and not issues else "partial",
              "translation": rows, "main_result": rows, "terms": edits.get("glossary", {}),
              "sources": list(dict.fromkeys(r["document"] for r in rows)), "evidence": anchors,
              "coverage": {"translated": done, "total": len(rows)}, "change_records": changes,
              "uncertainty": issues}
    result = contract(result, case, edits.get("fields", {}))
    manuscript = ["# Parallel text", ""]
    for r in rows:
        manuscript.extend([f"## {r['document']} · {r['location']}", "", r["source"], "", r["translation"] or "〔待译〕", ""])
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "edition.md").write_text("\n".join(manuscript), encoding="utf8")
    save(args.out / "result.json", result)
    print(result["status"], result["coverage"])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["index", "publish"])
    p.add_argument("--input", type=Path, default=Path("/input"))
    p.add_argument("--work", type=Path, default=Path("/app/work"))
    p.add_argument("--out", type=Path, default=Path("/app/output"))
    p.add_argument("--paper", action="append", default=[])
    p.add_argument("--only-location", action="append", default=[])
    a = p.parse_args()
    c = read(a.input / "case.json")
    if a.action == "index":
        index(a, c)
    publish(a, c)
