"""result.json assembly.

The evaluator's `output_contract` is case-specific and unknown at authoring
time, so every declared field is resolved by *semantics* (name + description
keywords) against the artefacts we actually produced.  Fields we cannot map are
still emitted, with a pointer to the file that holds the content and an explicit
note — never with a fabricated value.
"""
from __future__ import annotations

import re

from . import util

FIELD_ROUTES = [
    ("measurements", r"result_table|measurements|measured_results|实测结果|结果表"),
    ("section", r"section|章节|正文|body|manuscript|draft|稿件|全文|text|文本|写作|write"),
    ("params", r"param|参数|hyper|超参"),
    ("splits", r"split|划分"),
    ("dataset", r"\bdatasets?\b|dataset_|_datasets?\b|数据集|corpus|语料"),
    ("baseline", r"baseline|对照|基线|compar|对比"),
    ("repro", r"repro|复现|checklist|清单|environment|环境|command|命令"),
    ("limitations", r"limit|限制|失效|threat|风险"),
    ("questions", r"question|ask|确认|uncertain|不确定|gap|缺口|待补"),
    ("sources", r"source|来源|evidence|证据|citation|引用|trace|映射"),
    ("changelog", r"change|修改|修订|diff|log"),
    ("status", r"status|状态|outcome"),
]


def _route(name, desc):
    for text in (name, str(desc)):
        for route, pat in FIELD_ROUTES:
            if re.search(pat, text, re.I):
                return route
    return None


def build(case, brief, led, gaps, ok, coverage, gate_report, lint_report,
          deliverables, unresolved, status, extra=None, lang="zh", limitations=()):
    issue = []
    contract = {}
    missing_fields = []

    section_text = _read(deliverables.get("section_only") or deliverables.get("manuscript"))
    param_md = _read(deliverables.get("param_table"))
    dataset_md = _read(deliverables.get("dataset_table"))
    baseline_md = _read(deliverables.get("baseline_table"))
    repro_md = _read(deliverables.get("repro_checklist"))
    questions_md = _read(deliverables.get("questions"))
    sources_md = _read(deliverables.get("source_map"))
    changelog = _read(deliverables.get("change_log"))

    routes = dict(section=section_text, params=param_md, dataset=dataset_md,
                  baseline=baseline_md, repro=repro_md, questions=questions_md,
                  sources=sources_md, changelog=changelog, status=status,
                  measurements=led.metric_hits, limitations=list(limitations),
                  splits=led.splits)
    arrays = dict(measurements=led.metric_hits, limitations=list(limitations),
                  dataset=led.datasets, splits=led.splits,
                  questions=gaps, params=list(led.params.values()),
                  sources=[dict(param=k, source=v["source"], value=v["value"])
                           for k, v in led.params.items()])

    for spec in case.contract:
        name = spec.get("name") or "field"
        desc = spec.get("description") or ""
        route = _route(name, desc)
        schema = spec.get("schema") or {}
        typ = schema.get("type")
        if isinstance(typ, list):
            typ = next((t for t in typ if t != "null"), None)
        value = routes.get(route)
        if typ == "array":
            value = arrays.get(route)
        if typ == "string" and isinstance(value, list):
            import json
            value = json.dumps(value, ensure_ascii=False) if value else ""
        if value is not None and typ not in ("object", "boolean", "number", "integer"):
            contract[name] = value
        else:
            contract[name] = None
            missing_fields.append(dict(
                field=name, description=desc, route=route,
                note=("需依据原始案例的字段含义与类型补齐，当前材料未自动映射此字段。"
                      if lang == "zh" else "Use the case definition to resolve this field.")))
        if spec.get("required") and contract[name] is None:
            issue.append(f"必需字段 {name} 未填充")

    body = dict(
        case_id=case.case_id,
        status="partial" if issue and status == "success" else status,
        language=lang,
        section=brief.get("section", "methods"),
        deliverables={k: str(v) for k, v in deliverables.items() if v},
        metrics=dict(
            coverage=coverage,
            number_gate=dict(total=gate_report["total"], matched=gate_report["matched"],
                             unmatched=gate_report["unmatched"],
                             pass_=gate_report["pass_"]),
            lint=dict(block=lint_report["block"], review=lint_report["review"]),
            gaps_blocking=sum(1 for g in gaps if g["severity"] == "block"),
            gaps_review=sum(1 for g in gaps if g["severity"] == "review"),
            unresolved_slots=len(unresolved),
        ),
        fact_source_map=[
            dict(param=k, label=v["label_zh"] if lang == "zh" else v["label_en"],
                 value=v["value"], unit=v["unit"], source=v["source"],
                 channel=v["channel"], confidence=v["confidence"])
            for k, v in led.params.items()
        ],
        conflicts=led.conflicts[:40],
        conflicts_total=len(led.conflicts),
        uncertainty=dict(
            blocking_questions=[g for g in gaps if g["severity"] == "block"],
            review_items=[g for g in gaps if g["severity"] == "review"],
            unresolved_slots=unresolved,
            unmatched_numbers=gate_report["offenders"][:40],
            unmapped_contract_fields=missing_fields,
            material_notes=case.notes,
        ),
        change_log={
            "generated_at": util.now_iso(),
            "pipeline": "mxw build",
            "inputs": [util.rel_to(p, case.root) for p in case.materials],
            "rules_hash": _rules_hash(),
            "note": ("数值全部经槽位替换来自参数账本；"
                     "未匹配数值与未解析槽位列于 uncertainty 下。"
                     if lang == "zh" else
                     "All numbers resolved through ledger slots; unmatched numbers and "
                     "unresolved slots are listed under uncertainty."),
        },
        contract=contract,
        contract_issues=issue,
    )
    if extra:
        body.update(extra)
    for k, v in contract.items():
        if k in ("case_id", "status"):
            contract[k] = body[k]
        elif k not in ("contract", "contract_issues") and (v is not None or k not in body):
            body[k] = v
    return body


def _read(p):
    if not p:
        return ""
    try:
        from pathlib import Path
        return Path(p).read_text(encoding="utf-8")
    except Exception:
        return ""


def _rules_hash():
    import hashlib
    from . import gaps, lexicon
    h = hashlib.sha256()
    h.update("|".join(r["id"] for r in gaps.RULES).encode())
    h.update("|".join(sorted(lexicon.CANON)).encode())
    return h.hexdigest()[:12]
