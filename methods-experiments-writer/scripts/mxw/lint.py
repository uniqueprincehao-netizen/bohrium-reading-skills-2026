"""Structural linters for the three artefacts that most often look right and
are not: the step list, the parameter table, the baseline table.
"""
from __future__ import annotations

import re

MERGE_MARKERS = [
    r"\bthen\b", r"\bafter (?:that|which)\b", r"\bnext\b", r"\bsubsequently\b",
    r"\bfinally\b", r";\s*\w+", r"然后", r"接着", r"随后", r"之后", r"最后",
    r"再(?:将其|把)", r"并(?:将其|把)",
]

DECISION_MARKERS = [r"\bif\b", r"\bwhen\b", r"\botherwise\b", r"\bthreshold\b",
                    r"若", r"如果", r"当", r"否则", r"阈值", r"超过", r"低于"]


def lint_steps(steps, lang="zh"):
    issues = []
    n = len(steps or [])
    if not n:
        issues.append(dict(level="block", where="steps", code="STEP-COUNT",
                           msg=("未记录可执行步骤。" if lang == "zh" else "No executable step is recorded.")))
    for i, s in enumerate(steps or [], 1):
        sid = s.get("id") or f"S{i}"
        for field in ("input", "operation", "output"):
            if not str(s.get(field) or "").strip():
                issues.append(dict(level="block", where=sid, code="STEP-IO",
                                   msg=(f"{sid} 缺少 {field}。" if lang == "zh" else f"{sid} has no {field}.")))
        op = str(s.get("operation") or "")
        if len(op) > 40 and any(re.search(p, op, re.I) for p in MERGE_MARKERS):
            issues.append(dict(level="review", where=sid, code="STEP-MERGED",
                               msg=("该步描述含顺序连接词，可能把多步压成一步；请拆分并各自补输入/输出。"
                                    if lang == "zh" else
                                    "The description chains several actions; split it and give each part its own I/O.")))
        if len(op) > 220:
            issues.append(dict(level="review", where=sid, code="STEP-LONG",
                               msg=("该步超过 220 字符，建议拆成编号子步。" if lang == "zh"
                                    else "Step text exceeds 220 chars; split into numbered sub-steps.")))
        dec = str(s.get("decision") or "").strip()
        if dec and not any(re.search(p, dec, re.I) for p in DECISION_MARKERS):
            issues.append(dict(level="review", where=sid, code="STEP-DECISION",
                               msg=("判断条件未写成可判定的形式（if/阈值/否则）。" if lang == "zh"
                                    else "Decision is not expressed as a testable condition (if/threshold/otherwise).")))
    return issues


def lint_params(rows, lang="zh"):
    issues = []
    seen = {}
    for r in rows:
        key = r.get("key")
        seen[key] = seen.get(key, 0) + 1
        if r.get("missing"):
            continue
        if not str(r.get("unit") or "").strip():
            issues.append(dict(level="review", where=key, code="PARAM-UNIT",
                               msg=(f"{key} 缺少单位。" if lang == "zh" else f"{key} has no unit.")))
        src = str(r.get("source") or "")
        if not src or src in ("—", "-", "N/A", "n/a"):
            issues.append(dict(level="block", where=key, code="PARAM-SOURCE",
                               msg=(f"{key} 无来源，禁止进入正文。" if lang == "zh"
                                    else f"{key} has no source and must not enter the text.")))
        if "[待确认]" in str(r.get("value") or ""):
            issues.append(dict(level="review", where=key, code="PARAM-PLACEHOLDER",
                               msg=(f"{key} 仍为占位值。" if lang == "zh" else f"{key} is still a placeholder.")))
    for k, c in seen.items():
        if c > 1:
            issues.append(dict(level="review", where=k, code="PARAM-DUP",
                               msg=(f"{k} 在表中重复 {c} 次。" if lang == "zh" else f"{k} appears {c} times.")))
    return issues


def lint_baselines(rows, lang="zh"):
    issues = []
    if not rows:
        issues.append(dict(level="block", where="baselines", code="BASE-NONE",
                           msg=("未见对照方法。" if lang == "zh" else "No baselines.")))
        return issues
    for b in rows:
        name = b.get("name") or "baseline"
        if not b.get("version"):
            issues.append(dict(level="review", where=name, code="BASE-VERSION",
                               msg=(f"{name} 未注明版本/权重来源，读者无法确认对比对象。" if lang == "zh"
                                    else f"{name} has no version/checkpoint; the comparison target is ambiguous.")))
        if not b.get("budget"):
            issues.append(dict(level="review", where=name, code="BASE-BUDGET",
                               msg=(f"{name} 未说明是否同算力/同调参预算。" if lang == "zh"
                                    else f"{name} does not state whether compute/tuning budget is matched.")))
        if not b.get("n_runs"):
            issues.append(dict(level="block", where=name, code="BASE-N",
                               msg=(f"{name} 未给出运行次数，无法判断差异是否稳定。" if lang == "zh"
                                    else f"{name} has no run count; stability of the gap is unknown.")))
        if not b.get("dispersion"):
            issues.append(dict(level="review", where=name, code="BASE-SD",
                               msg=(f"{name} 未给出标准差/置信区间。" if lang == "zh"
                                    else f"{name} gives no std/CI.")))
    return issues


def summarize(issues):
    return dict(
        block=sum(1 for i in issues if i["level"] == "block"),
        review=sum(1 for i in issues if i["level"] == "review"),
        items=issues,
    )
