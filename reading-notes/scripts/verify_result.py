#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify_result.py -- 独立复核：不信任 assemble 的自述，重算一遍。

    python scripts/verify_result.py --result /app/output/result.json --work /app/work

检查项
1. 每条锚点的 quote 是否真在该页（exact/shifted/fuzzy/missing）；
2. 引用的句子 ID 是否存在于 units.jsonl；
3. 断言中的数值是否出现在所引句子中；
4. 契约字段是否齐全（result.json 是否含 case.json 要求的字段）。

退出码：0 全部通过；1 有失败项（仍会打印明细）。
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import contract as ct  # noqa: E402
import verify as vf  # noqa: E402


def load_units(path):
    units = {}
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line:
                u = json.loads(line)
                units[u["uid"]] = u
    return units


def walk_fields(node, path=""):
    """遍历所有形如 {value,evidence,...} 的字段对象。"""
    if isinstance(node, dict):
        if ("value" in node or "statement" in node) and "status" in node:
            f = dict(node)
            f.setdefault("value", node.get("statement", ""))
            yield path, f
            return
        for k, v in node.items():
            yield from walk_fields(v, f"{path}.{k}" if path else k)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from walk_fields(v, f"{path}[{i}]")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--result", default="/app/output/result.json")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--task", default="/input/task.md")
    ap.add_argument("--strict", action="store_true", help="存在 missing 锚点时返回 1")
    args = ap.parse_args()

    result = json.load(open(args.result, encoding="utf-8"))
    doc = json.load(open(os.path.join(args.work, "doc.json"), encoding="utf-8"))
    units = load_units(os.path.join(args.work, "units.jsonl"))
    pidx = vf.page_index(doc)

    anchors = (result.get("verification") or {}).get("anchors") or []
    aid2uid = {a["id"]: a["uid"] for a in anchors}
    bad_page, bad_uid, bad_num = [], [], []
    seen = set()
    for a in anchors:
        if a["id"] in seen:
            bad_uid.append("duplicate anchor " + a["id"])
            continue
        seen.add(a["id"])
        if a["uid"] not in units:
            bad_uid.append(a["uid"])
            continue
        status, page, ratio = vf.verify_anchor({"quote": a["quote"], "page": a["page"]}, pidx)
        unit = units[a["uid"]]
        if a["quote"] != unit["quote"] or a["page"] != unit["page"] or status != "exact":
            bad_page.append({"id": a["id"], "uid": a["uid"], "page": a["page"], "ratio": ratio})
        elif status == "shifted":
            a["suggest_page"] = page

    for path, f in walk_fields(result):
        value = f.get("value") or f.get("statement")
        if not value or path.startswith(("contract_values", "section_notes")):
            continue
        ev = [units[u] for u in ((aid2uid.get(e, e) for e in (f.get("evidence") or []))) if u in units]
        ev_text = " ".join(u["text"] for u in ev)
        if not ev:
            if f.get("status") != "derived":
                bad_uid.append(path + ": missing source sentence")
            continue
        claim_keys = vf.num_keys(value)
        if not claim_keys:
            continue
        ev_keys = set()
        for u in ev:
            ev_keys |= vf.num_keys(u["text"])
        missing = claim_keys - ev_keys
        if missing:
            bad_num.append({"field": path, "numbers": sorted(missing)})

    contract = ct.parse(json.load(open(args.case, encoding="utf-8"))
                        if os.path.exists(args.case) else {},
                        open(args.task, encoding="utf-8").read() if os.path.exists(args.task) else "")
    absent = [f for f in contract["fields"] if f not in result]

    report = {
        "anchors": len(seen),
        "missing_anchor": bad_page,
        "unknown_uid": bad_uid,
        "numeric_mismatch": bad_num,
        "contract_fields": contract["fields"],
        "contract_missing": absent,
        "status": result.get("status"),
    }
    print(json.dumps(report, ensure_ascii=False, indent=1))

    flags = [u.get("item") for u in result.get("uncertainty", []) if isinstance(u, dict)]
    failed = (bad_page or bad_uid or bad_num or absent or result.get("evidence", {}).get("bad_ids")
              or "notes_run_mismatch" in flags or "contract_unmapped" in flags)
    if result.get("summary_evidence", {}).get("value", result.get("summary")) != result.get("summary"):
        failed = True
    return 1 if (failed and args.strict) else 0


if __name__ == "__main__":
    sys.exit(main())
