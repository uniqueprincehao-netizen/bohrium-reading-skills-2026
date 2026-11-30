"""Read the case, parse the materials, and assemble the case-level deliverable."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path


def save(path, value):
    # Keep the last valid result available if evaluation stops during a write.
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def pdf_paths(root, case):
    wanted = []
    def collect(item):
        if isinstance(item, str) and item.lower().endswith(".pdf"):
            path = (root / item).resolve()
            if path not in wanted:
                wanted.append(path)
        elif isinstance(item, list):
            for child in item:
                collect(child)
        elif isinstance(item, dict):
            for key, child in item.items():
                if key.lower() in {"pdf", "pdf_path", "path", "file", "file_path", "filename", "name",
                                   "material", "materials", "input", "inputs", "attachments", "files", "document", "documents"} or isinstance(child, (dict, list)):
                    collect(child)
    for key in ("pdf", "pdf_path", "file", "file_path", "path", "document", "documents",
                "input", "inputs", "material", "materials", "files", "attachments"):
        if key in case:
            collect(case[key])
    return wanted or sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf")


def fields(spec):
    if isinstance(spec, dict):
        keys = list(spec.get("properties", {}))
        for group in ("required", "required_fields", "fields"):
            if isinstance(spec.get(group), list):
                keys.extend(fields(spec[group]))
        if not keys:
            keys = [k for k in spec if k not in {"type", "description", "properties", "required", "$schema", "title", "fields", "required_fields", "additionalProperties"}]
        return list(dict.fromkeys(keys))
    if isinstance(spec, list):
        names = []
        for item in spec:
            name = item if isinstance(item, str) else None
            if isinstance(item, dict):
                name = item.get("name") or item.get("field")
            if isinstance(name, str):
                names.append(name)
        return names
    return []


def assemble(result, case, supplied):
    missing = []
    for key in fields(case.get("output_contract", {})):
        if key in supplied and key not in {"case_id", "status", "sources"}:
            result[key] = supplied[key]
        else:
            result.setdefault(key, None)
        if result[key] is None:
            missing.append(key)
    result["contract_gaps"] = missing
    if missing and result["status"] == "success":
        result["status"] = "partial"
    if missing:
        result.setdefault("uncertainty", []).append({"fields": missing, "reason": "case-specific fields still require evidence or manual completion"})
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", type=Path, default=Path("/input"))
    ap.add_argument("--out", type=Path, default=Path("/app/output"))
    ap.add_argument("--question", action="append", help="retrieve evidence for this question (repeatable)")
    ap.add_argument("--pages", action="store_true")
    ap.add_argument("--fields", type=Path, help="JSON object of evidenced additional case-specific values")
    args = ap.parse_args()
    root, out = args.input.resolve(), args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    casefile = root / "case.json"
    try:
        case = json.loads(casefile.read_text(encoding="utf-8-sig")) if casefile.exists() else {}
        if not isinstance(case, dict):
            raise ValueError("case.json must be an object")
    except (OSError, ValueError) as exc:
        save(out/"result.json", {"case_id":None, "status":"cannot_determine", "uncertainty":[str(exc)]})
        return 1
    supplied = json.loads(args.fields.read_text(encoding="utf-8-sig")) if args.fields else {}
    if not isinstance(supplied, dict):
        ap.error("--fields must contain an object")
    case_id = case.get("case_id", case.get("id", root.name))
    questions = args.question or case.get("questions") or case.get("question") or []
    if isinstance(questions, (str, dict)):
        questions = [questions]
    questions = [q.get("question") or q.get("text") if isinstance(q, dict) else q for q in questions]
    questions = [q for q in questions if isinstance(q, str) and q.strip()]
    paths = pdf_paths(root,case)
    initial = {"case_id":case_id, "status":"partial", "sources":[], "uncertainty":["extraction pending"]}
    save(out/"result.json",assemble(initial,case,{}))
    try:
        import parse_pdf
    except (ImportError, SystemExit) as exc:
        initial.update(status="cannot_determine",uncertainty=["PyMuPDF is unavailable: " + str(exc)])
        save(out/"result.json",assemble(initial,case,supplied))
        return 1
    results = []
    for i,path in enumerate(paths, 1):
        dest = out if len(paths)==1 else out / f"doc{i}"
        dest.mkdir(exist_ok=True)
        try:
            if not path.is_file():
                raise FileNotFoundError(str(path))
            res=parse_pdf.parse(str(path),str(dest),case=case,want_pages=args.pages)
        except Exception as exc:
            res={"case_id":case_id, "input":{"path":path.name}, "status":"cannot_determine",
                 "status_reasons":[str(exc)], "cannot_determine":[{"item":"document","reason":str(exc)}]}
        res["case_id"]=case_id
        source=dict(res.get("input",{}), path=str(path.relative_to(root)) if path.is_relative_to(root) else str(path))
        res["sources"]=[source]
        res["uncertainty"]=list(res.get("cannot_determine",[])) + list(res.get("warnings",[]))
        if questions:
            import ask
            answers = [ask.answer(res, question) for question in questions]
            res["answers"] = answers
            if any(not a["answer"] for a in answers) and res["status"] == "success":
                res["status"] = "partial"
            res["uncertainty"].extend({"question": a["query"], "reason": a["uncertainty"]}
                                      for a in answers if a.get("uncertainty"))
            save(dest/"answers.json", answers[0] if len(answers) == 1 else answers)
        save(dest/"result.json",res)
        results.append((dest,res))
    if len(results)==1:
        result=results[0][1]
    else:
        statuses=[r["status"] for _,r in results]
        status="cannot_determine" if not statuses else statuses[0] if len(set(statuses))==1 else "partial"
        result={"case_id":case_id, "status":status, "documents":[], "sources":[], "uncertainty":[]}
        for dest,res in results:
            label=dest.name
            result["documents"].append({"document_id":label,"result":f"{label}/result.json","status":res["status"]})
            result["sources"].extend(dict(src,document_id=label) for src in res["sources"])
            result["uncertainty"].extend({"document_id":label,"detail":v} for v in res["uncertainty"])
            for key in ("blocks","tables","figures","equations","outline","references","answers"):
                result.setdefault(key,[]).extend(dict(row,document_id=label) for row in res.get(key,[]) if isinstance(row,dict))
        if not paths:
            result["uncertainty"].append({"item":"input","reason":"no PDF found"})
    result=assemble(result,case,supplied)
    save(out/"result.json",result)
    summary=[f"# {case_id}", "", f"Status: {result['status']}"]
    summary.extend(f"- {r['sources'][0]['path']}: {r['status']}, {len(r.get('blocks',[]))} blocks" for _,r in results)
    if result["contract_gaps"]:
        summary.append("Fields needing review: " + ", ".join(result["contract_gaps"]))
    (out/"summary.md").write_text("\n".join(summary)+"\n",encoding="utf-8")
    print(f"[pdfdoc] {len(results)} document(s); status={result['status']}")
    return 0 if result['status'] in {"partial","success"} else 1


if __name__=="__main__":
    raise SystemExit(main())

