"""Case discovery, evidence anchors, and typed Harbor output."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

def read(path):
    return Path(path).read_text(encoding="utf-8-sig")

def load(path):
    return json.loads(read(path))

def save(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf8")
    tmp.replace(path)

def local(root, name):
    path = (root.resolve() / name).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError(f"Missing case file: {name}")
    return path

def asset(root, work, name):
    path = (root / name).resolve()
    if path.is_file() and path.is_relative_to(root.resolve()):
        return path
    return local(work, name)

def case_info(root):
    case = load(root / "case.json") if (root / "case.json").exists() else {}
    spec = next((case[k] for k in ("output_contract","outputContract","required_outputs","result_fields") if k in case), None)
    if spec is None and isinstance(case.get("task"), dict):
        spec = case["task"].get("output_contract")
    return case.get("case_id", case.get("id")), spec or {}

def fields(spec):
    if isinstance(spec, dict):
        names = spec.get("properties", spec.get("fields"))
        if names is None:
            names = {k:v for k,v in spec.items() if k not in ("type","title","description","required","required_fields","$schema","additionalProperties")}
        result = fields(names) if isinstance(names,list) else dict(names)
        for name in spec.get("required", []) + spec.get("required_fields", []):
            result.setdefault(name, {})
        return result
    result = {}
    for item in spec if isinstance(spec, list) else []:
        if isinstance(item, str):
            result[item] = {}
        elif isinstance(item, dict):
            name = item.get("name") or item.get("field") or item.get("key")
            result.update({name:item} if name else item)
    return result

def evidence(sources, root):
    if not sources:
        raise ValueError("No source anchors. Supply file and page/table/row/slide locator.")
    result = []
    for src in sources:
        f = local(root, src["file"])
        if not str(src.get("locator","")).strip():
            raise ValueError(f"Missing locator for {src['file']}")
        result.append({**src,"file":f.relative_to(root.resolve()).as_posix()})
    return result

def inventory(root, work):
    case_id, spec = case_info(root)
    rows = []
    for f in sorted(root.rglob("*")):
        if not f.is_file() or f.is_symlink():
            continue
        name = f.relative_to(root).as_posix()
        row = {"file":name,"bytes":f.stat().st_size}
        suffix = f.suffix.lower()
        try:
            if suffix == ".pdf":
                import fitz
                with fitz.open(f) as doc:
                    row.update(pages=len(doc), encrypted=bool(doc.needs_pass))
                    if not doc.needs_pass:
                        target = work / "text" / (name + ".txt")
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with target.open("w",encoding="utf8") as output:
                            counts = []
                            for i,page in enumerate(doc,1):
                                text = page.get_text(sort=True)
                                counts.append(len(text.strip()))
                                output.write(f"\n\n=== PDF page {i} ===\n{text}")
                        row.update(text=str(target), sparse_pages=[i for i,n in enumerate(counts,1) if n<25])
            elif suffix in (".csv",".tsv"):
                with f.open(encoding="utf-8-sig",newline="") as source:
                    row["columns"] = next(csv.reader(source,delimiter="\t" if suffix==".tsv" else ","),[])
            elif suffix in (".pptx",".potx"):
                from zipfile import ZipFile
                from xml.etree import ElementTree as ET
                with ZipFile(f) as z:
                    p = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
                    slides = ET.fromstring(z.read("ppt/presentation.xml")).find(p+"sldIdLst")
                    row.update(slides=len(slides) if slides is not None else 0,
                               layouts=sum(n.startswith("ppt/slideLayouts/slideLayout") and n.endswith(".xml") for n in z.namelist()))
        except Exception as exc:
            row["inspection_issue"] = str(exc)
        rows.append(row)
    data = {"case_id":case_id,"output_contract":spec,"files":rows}
    save(work/"inventory.json",data)
    print(json.dumps(data,ensure_ascii=False,indent=2))

def compatible(value, description):
    kind = description.get("type") if isinstance(description,dict) else description
    types = {"string":str,"array":list,"object":dict,"number":(float,int),"integer":int,"boolean":bool,"null":type(None)}
    if isinstance(kind,list):
        return any(compatible(value,t) for t in kind)
    if not isinstance(kind,str) or kind not in types:
        return True
    if not isinstance(value,types[kind]) or isinstance(value,bool) and kind in ("number","integer"):
        return False
    if not isinstance(description,dict):
        return True
    if "enum" in description and value not in description["enum"]:
        return False
    if kind=="object":
        return all(k in value for k in description.get("required",[])) and all(
            compatible(value[k],v) for k,v in description.get("properties",{}).items() if k in value)
    if kind=="array":
        return len(value)>=description.get("minItems",0) and all(compatible(v,description.get("items",{})) for v in value)
    return True

def finalize(root, work, out, report):
    identity, spec = case_info(root)
    report["case_id"] = identity
    editable = report.get("editable_source")
    preview = report.get("previews",[])
    sources = report.get("sources",[])
    changes = report.get("change_log",[])
    aliases = {
        "editable_file":editable, "source_file":editable, "pptx":editable, "pptx_file":editable,
        "svg_file":editable, "main_result":editable, "output_path":editable,
        "exports":preview, "rendered_previews":preview, "source_mapping":sources,
        "element_mapping":sources, "evidence_mapping":sources, "change_records":changes,
        "uncertainties":report.get("uncertainty",[])
    }
    overrides = load(work/"fields.json") if (work/"fields.json").is_file() else {}
    missing = []
    for name,desc in fields(spec).items():
        if name in ("case_id","status"):
            continue
        value = overrides.get(name,report.get(name,aliases.get(name)))
        if value is None or not compatible(value,desc):
            report[name] = None
            missing.append(name)
        else:
            report[name] = value
    if missing:
        report["uncertainty"].append({"missing_or_invalid_contract_fields":missing})
    if identity is None:
        report["uncertainty"].append("Missing case identifier")
    if (missing or identity is None) and report["status"]=="success":
        report["status"]="partial"
    save(out/"result.json",report)
    print(json.dumps({"status":report["status"],"artifacts":report["artifacts"],
                      "uncertainty":report["uncertainty"]},ensure_ascii=False))

def complete(out, editable, previews, sources, changes, issues, **extra):
    artifacts = [editable, *previews, *extra.pop("extra_files",[])]
    detected = [name for name in artifacts if (out/name).is_file() and (out/name).stat().st_size>0]
    issues = [*issues, *(f"Missing export: {name}" for name in artifacts if name not in detected)]
    return dict(status="success" if not issues else "partial", editable_source=editable,
                previews=previews, sources=sources, change_log=changes, uncertainty=issues,
                artifacts=detected, **extra)

def run(builder):
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices=("inspect","build","finalize"))
    parser.add_argument("--input",type=Path,default=Path("/input"))
    parser.add_argument("--work",type=Path,default=Path("/app/work"))
    parser.add_argument("--out",type=Path,default=Path("/app/output"))
    args=parser.parse_args()
    root, work, out = (path.resolve() for path in (args.input,args.work,args.out))
    if args.action=="inspect":
        inventory(root,work)
        return
    previous=work/"built.json"
    if args.action=="build":
        out.mkdir(parents=True,exist_ok=True)
        try:
            report=builder(load(work/"plan.json"),root,work,out)
        except Exception as exc:
            report = dict(status="partial",sources=[],artifacts=[],change_log=[],
                          uncertainty=[f"{type(exc).__name__}: {exc}"])
        save(previous,report)
    finalize(root,work,out,load(previous))
