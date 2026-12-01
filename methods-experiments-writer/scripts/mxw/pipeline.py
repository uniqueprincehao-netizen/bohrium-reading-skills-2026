"""Pipeline orchestration: materials in, audited section out."""
from __future__ import annotations

import json
import re
import hashlib
from pathlib import Path

from . import caseio, extract, gaps, inventory, ledger, lexicon, lint, numgate, render, result, util

DEFAULT_SECTION_NUM = "3"


# --------------------------------------------------------------------------
# context files the agent may supply (agent-authored, not pre-baked answers)
# --------------------------------------------------------------------------

def _as_dicts(items):
    """A hand-edited YAML list often degrades to bare strings; keep what we can
    rather than letting one bad entry abort the run."""
    out = []
    for it in items or []:
        if isinstance(it, dict):
            out.append(it)
        elif isinstance(it, str) and it.strip():
            out.append(dict(id="", name=it.strip()))
    return out


def load_ctx(work, out):
    ctx = dict(steps=[], baselines=[], limitations=[], topic="", warnings=[])
    for d in (Path(work), Path(out)):
        for name in ("steps.yaml", "steps.yml", "steps.json"):
            p = d / name
            if p.exists():
                data = util.yaml_load(p.read_text(encoding="utf-8"))
                if not isinstance(data, (dict, list)):
                    ctx["warnings"].append(f"{name} 解析结果不是列表或映射，已忽略")
                    data = {}
                if isinstance(data, dict):
                    ctx["steps"] = data.get("steps") or []
                elif isinstance(data, list):
                    ctx["steps"] = data
                if ctx["steps"]:
                    raw = ctx["steps"]
                    ctx["steps"] = _as_dicts(raw if isinstance(raw, list) else [raw])
                    if len(ctx["steps"]) != len(raw):
                        ctx["warnings"].append(
                            f"{name} 有 {len(raw) - len(ctx['steps'])} 条无法解析，已跳过")
                    break
        for name in ("baselines.yaml", "baselines.yml", "baselines.json"):
            p = d / name
            if p.exists():
                data = util.yaml_load(p.read_text(encoding="utf-8"))
                if not isinstance(data, (dict, list)):
                    ctx["warnings"].append(f"{name} 解析结果不是列表或映射，已忽略")
                    data = {}
                if isinstance(data, dict):
                    ctx["baselines"] = data.get("baselines") or []
                elif isinstance(data, list):
                    ctx["baselines"] = data
                if ctx["baselines"]:
                    raw = ctx["baselines"]
                    ctx["baselines"] = _as_dicts(raw if isinstance(raw, list) else [raw])
                    break
        p = d / "limitations.md"
        if p.exists():
            txt = p.read_text(encoding="utf-8")
            ctx["limitations"] = [re.sub(r"^\s*[-*\d.、]+\s*", "", ln).strip()
                                  for ln in txt.split("\n") if ln.strip()
                                  and not ln.strip().startswith("#")]
        p = d / "topic.md"
        if p.exists():
            ctx["topic"] = p.read_text(encoding="utf-8").strip().split("\n")[0][:120]
    return ctx


# --------------------------------------------------------------------------
# core build
# --------------------------------------------------------------------------

def _length(body, lang):
    zh = len(re.findall(r"[\u4e00-\u9fff]", body))
    en = len(re.findall(r"\b[A-Za-z][A-Za-z\-']*\b", body))
    return dict(zh_chars=zh, en_words=en,
                total_units=(zh + en) if lang == "zh" else en)


def _ctx_values(ctx):
    """Numbers that live in agent-declared context files (steps, baselines,
    limitations).  They are *not* material-sourced, so they enter the gate as a
    separate provenance class and are listed for review rather than trusted."""
    rows = []
    for i, s in enumerate(ctx.get("steps") or [], 1):
        sid = s.get("id") or f"S{i}"
        blob = " ".join(str(s.get(k) or "") for k in
                        ("name", "input", "operation", "output", "decision"))
        for m in util.NUM_RE.finditer(blob):
            v, _ = util.parse_number(m.group("num"))
            if v is not None:
                rows.append(dict(value=v, where=f"steps.yaml#{sid}",
                                 what=util.clip(blob, 60)))
    for b in ctx.get("baselines") or []:
        name = b.get("name") or "baseline"
        for k in ("n_runs", "dispersion", "metric"):
            for m in util.NUM_RE.finditer(str(b.get(k) or "")):
                v, _ = util.parse_number(m.group("num"))
                if v is not None:
                    rows.append(dict(value=v, where=f"baselines.yaml#{name}",
                                     what=f"{k}={b.get(k)}"))
    for i, x in enumerate(ctx.get("limitations") or [], 1):
        for m in util.NUM_RE.finditer(str(x)):
            v, _ = util.parse_number(m.group("num"))
            if v is not None:
                rows.append(dict(value=v, where=f"limitations.md#L{i}",
                                 what=util.clip(str(x), 60)))
    return rows


def build(case_path=None, task_path=None, out_dir="/app/output",
          work_dir="/app/work", force=False, lang=None, num=None,
          material_dirs=None):
    out = util.ensure_dir(out_dir)
    work = util.ensure_dir(work_dir)
    cache = util.ensure_dir(work / "cache")

    case = caseio.load_case(case_path, task_path, material_dirs)
    checkpoint = dict.fromkeys(spec["name"] for spec in case.contract)
    checkpoint.update(case_id=case.case_id, status="partial",
                      sources=[{"path": util.rel_to(path, case.root)} for path in case.materials],
                      uncertainty={"stage": "material_inventory", "material_notes": case.notes})
    util.jdump(checkpoint, out / "result.json")
    brief = caseio.parse_brief(case.task_text, lang or case.language)
    if lang:
        brief["language"] = lang
    language = brief["language"]
    section_num = num or brief.get("section_number") or DEFAULT_SECTION_NUM

    records = inventory.build_inventory(case, cache)
    datasets = inventory.candidate_datasets(records)
    obs, extras = extract.run_all(records)
    led = ledger.build(obs, extras, datasets)

    ctx = load_ctx(work, out)
    ctx_vals = _ctx_values(ctx)
    if not ctx["topic"]:
        ctx["topic"] = _guess_topic(case, records)
    gap_list, ok = gaps.audit(led, ctx, language)
    cov_per, cov_all = gaps.coverage(gap_list, ok)
    questions = gaps.to_questions(gap_list, language)

    r = render.Renderer(led, ctx, brief, case, language)
    body = render.build_body(r, section_num)

    missing_keys = []
    for g in gap_list:
        for k in g.get("keys", []):
            if not k.startswith("__") and k not in led.params and k not in missing_keys:
                missing_keys.append(k)

    param_md = ("## 附录 A　参数与来源\n\n"
                + render.build_param_appendix(led, language, missing_keys) + "\n")
    source_md = ("## 附录 B　事实—来源映射\n\n"
                 + render.build_source_appendix(led, language, ctx_vals) + "\n")
    dataset_md = render.build_dataset_table(led, language)
    baseline_md = _baseline_table(ctx, language)
    repro_md = _repro_checklist(led, brief, language)
    questions_md = _questions_md(questions, gap_list, language, cov_per, cov_all)

    full = "\n\n---\n\n".join([body, param_md, source_md,
                               "## 附录 C　待确认事项\n\n" + _questions_table(questions, language)])

    extra_vals = [(v["value"], f'ctx:{v["where"]}') for v in ctx_vals]
    if ctx["steps"]:
        extra_vals.append((float(len(ctx["steps"])), "ctx:step-count"))
    length = _length(body, language)
    gate = numgate.Gate(led, extra_values=extra_vals)
    gate_rep = gate.report(body, "section")

    step_issues = lint.lint_steps(ctx["steps"], language)
    from .ledger import table_rows
    param_rows = table_rows(led, language, include_missing=False)
    param_issues = lint.lint_params(param_rows, language)
    base_issues = lint.lint_baselines(ctx["baselines"], language)
    lint_rep = lint.summarize(step_issues + param_issues + base_issues)

    deliv = dict(
        manuscript=str(out / "methods_experiments.md"),
        section_only=str(out / "section_only.md"),
        param_table=str(out / "tables" / "param_table.md"),
        dataset_table=str(out / "tables" / "dataset_table.md"),
        baseline_table=str(out / "tables" / "baseline_table.md"),
        repro_checklist=str(out / "repro_checklist.md"),
        questions=str(out / "gaps_and_questions.md"),
        source_map=str(out / "source_map.md"),
        change_log=str(out / "change_log.md"),
        audit=str(out / "audit.json"),
    )

    status = "success" if (gate_rep["pass_"] and lint_rep["block"] == 0
                           and not any(g["severity"] == "block" for g in gap_list)) else "partial"

    # the banner is editorial scaffolding; the pasteable section must not carry it
    section_clean = re.sub(r"\n>\s*说明[：:][^\n]*\n", "\n", body)
    section_clean = re.sub(r"\n>\s*Every number below[^\n]*\n", "\n", section_clean)
    section_clean = re.sub(r"\n{3,}", "\n\n", section_clean)
    util.write_text(out / "section_only.md", section_clean.strip() + "\n")
    util.write_text(out / "methods_experiments.md", full.strip() + "\n")
    util.write_text(out / "tables" / "param_table.md", param_md)
    util.write_text(out / "tables" / "dataset_table.md",
                    ("## 数据集清单\n\n" if language == "zh" else "## Datasets\n\n") + dataset_md + "\n")
    util.write_text(out / "tables" / "baseline_table.md", baseline_md)
    util.write_text(out / "repro_checklist.md", repro_md)
    util.write_text(out / "gaps_and_questions.md", questions_md)
    util.write_text(out / "source_map.md", source_md)

    audit = dict(
        case=case.to_dict(),
        brief=brief,
        inventory=inventory.summarize(records),
        ledger=led.to_dict(),
        gaps=gap_list, satisfied=ok,
        coverage=dict(overall=cov_all, per_element=cov_per),
        length=length,
        number_gate=gate_rep,
        lint=lint_rep,
        unresolved_slots=r.unresolved,
        questions=questions,
        author_declared=ctx_vals,
        ctx_warnings=ctx.get("warnings", []),
    )
    util.jdump(audit, out / "audit.json")

    chlog = _changelog(case, records, led, gate_rep, lint_rep, gap_list, language)
    util.write_text(out / "change_log.md", chlog)

    state = dict(case=case.to_dict(), brief=brief, ledger=led.to_dict(),
                 gaps=gap_list, satisfied=ok,
                 coverage=dict(overall=cov_all, per_element=cov_per),
                 unresolved=r.unresolved, deliverables=deliv,
                 section_num=section_num, language=language,
                 ctx_values=ctx_vals, n_steps=len(ctx["steps"]), contract_specs=case.contract,
                 original_section=section_clean.strip(), original_full_body=body.strip())
    util.jdump(state, work / ".mxw_state.json")

    res = result.build(case, brief, led, gap_list, ok,
                       dict(overall=cov_all, per_element=cov_per),
                       gate_rep, lint_rep, deliv, r.unresolved, status,
                       extra=dict(questions=questions, inventory=audit["inventory"]),
                       lang=language, limitations=ctx["limitations"])
    status = res["status"]
    res["sources"] = [{"path": util.rel_to(path, case.root), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                      for path in case.materials if path.is_file()]
    util.jdump(res, out / "result.json")

    return dict(status=status, out=str(out), gate=gate_rep, lint=lint_rep,
                coverage=cov_all, gaps=len(gap_list), result=str(out / "result.json"))


def _guess_topic(case, records):
    for k in ("title", "title_zh", "topic", "name"):
        v = case.raw.get(k) if isinstance(case.raw, dict) else None
        if isinstance(v, str) and 4 < len(v) < 160:
            cand = render._topic(v, case.language)
            if cand not in ("目标任务", "the target task"):
                return cand
    for rec in records:
        if rec["kind"] == "manuscript":
            for line in (rec.get("_text") or "").split("\n")[:60]:
                if line.startswith("# "):
                    cand = render._topic(line[2:], case.language)
                    if cand not in ("目标任务", "the target task"):
                        return cand
    return ""


def _baseline_table(ctx, lang):
    rows = []
    for b in ctx.get("baselines") or []:
        rows.append([b.get("name", ""), b.get("version") or "［待确认］",
                     b.get("budget") or "［待确认］", b.get("metric") or "—",
                     b.get("n_runs") or "［待确认］", b.get("dispersion") or "［待确认］"])
    head = (["方法", "版本/权重", "预算匹配", "指标", "运行次数", "离散度"] if lang == "zh"
            else ["Method", "Version / weights", "Budget", "Metric", "n runs", "Dispersion"])
    if not rows:
        rows = [["［待确认］", "", "", "", "", ""]]
    title = "## 对照实验清单\n\n" if lang == "zh" else "## Baselines\n\n"
    return title + render.md_table(head, render._clean(rows)) + "\n"


def _repro_checklist(led, brief, lang):
    items = [
        ("代码版本 / commit", "repro.commit"),
        ("依赖清单 / environment.yml", "env.framework"),
        ("框架与版本", "env.framework_version"),
        ("CUDA / 驱动", "env.cuda"),
        ("随机种子", "run.seed"),
        ("重复次数", "run.repetitions"),
        ("数据获取方式", "data.license"),
        ("启动命令", "repro.command"),
        ("单次运行时长", "repro.runtime"),
    ]
    rows = []
    for name, key in items:
        rec = led.params.get(key)
        rows.append([name, rec["value"] if rec else "［待确认］",
                     rec["source"] if rec else "—",
                     "✔" if rec else "✗"])
    head = (["检查项", "取值", "来源", "状态"] if lang == "zh"
            else ["Item", "Value", "Source", "Status"])
    title = "# 复现清单\n\n" if lang == "zh" else "# Reproduction checklist\n\n"
    note = ("\n> 「✗」表示材料中未找到该项，需在投稿前补齐；"
            "只标 ✔ 的项才构成可复现承诺。\n" if lang == "zh" else
            "\n> A cross means the item is absent from the materials and must be supplied "
            "before submission; only ticked rows constitute a reproducibility claim.\n")
    return title + render.md_table(head, render._clean(rows)) + note


def _questions_table(questions, lang):
    if not questions:
        return ("（无需人工确认项）\n" if lang == "zh" else "(no open questions)\n")
    rows = [[q["qid"], q["severity"], q["question"], q["fallback"], q["look_at"]]
            for q in questions]
    head = (["编号", "级别", "需作者确认的问题", "未答复时的正文写法", "可查位置"] if lang == "zh"
            else ["ID", "Level", "Question for the author", "Fallback wording", "Where to look"])
    return render.md_table(head, render._clean(rows)) + "\n"


def _questions_md(questions, gap_list, lang, cov_per, cov_all=0.0):
    L = []
    summary = "、".join(f"{lexicon.ELEMENT_LABELS[k][0]} {v['score']:.2f}"
                       for k, v in cov_per.items())
    if lang == "zh":
        L.append("# 待确认事项与缺口清单\n")
        L.append(f"覆盖度自评：总分 **{cov_all:.2f}**（{summary}）\n")
        L.append("## 一、需作者确认（按级别排序）\n")
        if questions:
            for q in questions:
                L.append(f"- **{q['qid']}［{q['severity']}］** {q['question']}")
                L.append(f"  - 未答复时正文写法：`{q['fallback']}`")
                L.append(f"  - 可查位置：{q['look_at']}")
        else:
            L.append("- 无。材料覆盖了全部必需要素。")
        L.append("\n## 二、按要素统计\n")
        rows = [[lexicon.ELEMENT_LABELS[k][0], v["total"], v["blocking"], v["review"],
                 f'{v["score"]:.2f}'] for k, v in cov_per.items()]
        L.append(render.md_table(["要素", "要求项", "阻断项", "待核项", "得分"], render._clean(rows)))
        L.append("\n## 三、冲突\n")
        L.append("冲突项见 `source_map.md` 中标注 ⚠ 的行；裁决前正文不采用任一取值。")
    else:
        L.append("# Open questions and gaps\n")
        L.append(f"Coverage self-assessment: **{cov_all:.2f}** "
                 + "(" + ", ".join(f"{lexicon.ELEMENT_LABELS[k][1]} {v['score']:.2f}"
                                   for k, v in cov_per.items()) + ")\n")
        L.append("## 1. Needs author confirmation\n")
        if questions:
            for q in questions:
                L.append(f"- **{q['qid']} [{q['severity']}]** {q['question']}")
                L.append(f"  - Fallback wording: `{q['fallback']}`")
                L.append(f"  - Where to look: {q['look_at']}")
        else:
            L.append("- None. The materials cover every required element.")
        L.append("\n## 2. Per element\n")
        rows = [[lexicon.ELEMENT_LABELS[k][1], v["total"], v["blocking"], v["review"],
                 f'{v["score"]:.2f}'] for k, v in cov_per.items()]
        L.append(render.md_table(["Element", "Checks", "Blocking", "Review", "Score"],
                                 render._clean(rows)))
        L.append("\n## 3. Conflicts\n")
        L.append("Rows marked ⚠ in `source_map.md`; no value is adopted in the text until "
                 "the conflict is adjudicated.")
    return "\n".join(L) + "\n"


def _changelog(case, records, led, gate_rep, lint_rep, gap_list, lang):
    L = []
    if lang == "zh":
        L.append("# 变更记录\n")
        L.append(f"- 生成时间：{util.now_iso()}")
        L.append(f"- 案例：`{case.case_id}`；材料 {len(records)} 份，可读 "
                 f"{sum(r['readable'] for r in records)} 份")
        L.append(f"- 参数账本：{len(led.params)} 个参数，"
                 f"{sum(len(v['sources']) for v in led.params.values())} 条来源记录，"
                 f"{len(led.conflicts)} 条冲突/待核")
        L.append(f"- 数字闸门：{gate_rep['matched']} 个数值已回溯，"
                 f"{gate_rep['unmatched']} 个未回溯")
        L.append(f"- 结构检查：{lint_rep['block']} 阻断、{lint_rep['review']} 待核")
        L.append(f"- 缺口：{sum(1 for g in gap_list if g['severity']=='block')} 阻断 / "
                 f"{sum(1 for g in gap_list if g['severity']=='review')} 待核")
        L.append("\n## 未写入正文的内容\n")
        L.append("- 材料中未出现的数值一律不补；以「［待确认：…］」占位并进入附录 C。")
        L.append("- 同义参数跨来源取值不一致时，正文不取任一值，列入 source_map 的 ⚠ 行。")
    else:
        L.append("# Change log\n")
        L.append(f"- Generated: {util.now_iso()}")
        L.append(f"- Case: `{case.case_id}`; {len(records)} materials, "
                 f"{sum(r['readable'] for r in records)} readable")
        L.append(f"- Ledger: {len(led.params)} parameters, "
                 f"{sum(len(v['sources']) for v in led.params.values())} source records, "
                 f"{len(led.conflicts)} conflicts/review items")
        L.append(f"- Number gate: {gate_rep['matched']} numbers traced, "
                 f"{gate_rep['unmatched']} untraced")
        L.append(f"- Lint: {lint_rep['block']} blocking, {lint_rep['review']} review")
        L.append(f"- Gaps: {sum(1 for g in gap_list if g['severity']=='block')} blocking / "
                 f"{sum(1 for g in gap_list if g['severity']=='review')} review")
        L.append("\n## Deliberately not written\n")
        L.append("- No value absent from the materials is invented; placeholders carry "
                 "[TBC: ...] and appear in Appendix C.")
        L.append("- Where synonyms disagree across sources, neither value enters the text; "
                 "the pair is listed as ⚠ in source_map.md.")
    return "\n".join(L) + "\n"


# --------------------------------------------------------------------------
# re-check an edited deliverable
# --------------------------------------------------------------------------

def _body_of(text):
    """Drop the appendices: they quote raw material (timestamps, log dumps) and
    are evidence, not prose subject to the number gate."""
    cut = re.search(r"\n---\s*\n\s*##\s*(附录|Appendix)", text)
    if cut:
        return text[: cut.start()]
    return text


def _edited_body(out, state):
    full, short = out / "methods_experiments.md", out / "section_only.md"
    if not short.exists() or not full.exists():
        raise ValueError("正文文件缺失，请恢复 section_only.md 和 methods_experiments.md。")
    combined = full.read_text(encoding="utf-8")
    full_body = _body_of(combined)
    text = short.read_text(encoding="utf-8")
    changed_full = full_body.strip() != state.get("original_full_body", full_body.strip())
    changed_short = text.strip() != state.get("original_section", text.strip())
    if changed_full and changed_short and full_body.strip() != text.strip():
        raise ValueError("两份正文的修改不一致，须先统一。")
    if changed_full and not changed_short:
        return full, full_body.strip(), combined[len(full_body):]
    return short, text.strip(), combined[len(full_body):]


def check(out_dir="/app/output", work_dir="/app/work", limit=20):
    out, work = Path(out_dir), Path(work_dir)
    state = util.jload(work / ".mxw_state.json")
    if not state:
        return dict(error="state_missing",
                    msg="未找到 .mxw_state.json；请先运行 build。")
    led_d = state["ledger"]

    class _L:
        pass
    led = _L()
    led.params = led_d["params"]
    led.conflicts = led_d.get("conflicts", [])
    led.splits = led_d.get("splits", [])
    led.ratios = led_d.get("ratios", [])
    led.metric_hits = led_d.get("metric_hits", [])

    try:
        p, text, _ = _edited_body(out, state)
    except ValueError as exc:
        return dict(error="draft_missing_or_conflicting", msg=str(exc), pass_=False)

    extra = [(v["value"], f'ctx:{v["where"]}') for v in (state.get("ctx_values") or [])]
    if state.get("n_steps"):
        extra.append((float(state["n_steps"]), "ctx:step-count"))
    gate = numgate.Gate(led, extra_values=extra)
    rep = gate.report(text, p.name)
    offs = rep.pop("offenders")
    return dict(file=str(p), gate=rep, offenders=offs[:limit],
                offenders_total=len(offs), pass_=rep["pass_"],
                hint=("未回溯数值须删除、改为材料取值，或在 steps.yaml/baselines.yaml/"
                      "limitations.md 中声明来源后重跑 build。"
                      if not rep["pass_"] else ""))


def refresh_result(out_dir="/app/output", work_dir="/app/work", status=None):
    out, work = Path(out_dir), Path(work_dir)
    state = util.jload(work / ".mxw_state.json")
    if not state:
        return dict(error="state_missing")
    chk = check(out_dir, work_dir)
    if chk.get("error"):
        return chk
    _, text, annex = _edited_body(out, state)
    util.write_text(out / "section_only.md", text + "\n")
    util.write_text(out / "methods_experiments.md", text + annex)
    state.update(original_section=text, original_full_body=text)
    util.jdump(state, work / ".mxw_state.json")
    res_p = out / "result.json"
    res = util.jload(res_p, {}) or {}
    gate = chk.get("gate", {}) or {}
    res.setdefault("metrics", {})["number_gate"] = dict(
        total=gate.get("total", 0), matched=gate.get("matched", 0),
        unmatched=gate.get("unmatched", 0), pass_=bool(chk.get("pass_")),
        offenders=chk.get("offenders", [])[:20],
        offenders_total=chk.get("offenders_total", 0))
    blocked = (not chk.get("pass_") or bool(res.get("contract_issues")) or
               res["metrics"].get("lint", {}).get("block", 0) or
               any(g["severity"] == "block" for g in state.get("gaps", [])))
    desired = status or res.get("status", "partial")
    res["status"] = "partial" if blocked and desired == "success" else desired
    for spec in state.get("contract_specs", []):
        k = spec["name"]
        route = result._route(k, spec.get("description", ""))
        original = res.get("contract", {}).get(k)
        if isinstance(original, str) and route in ("section", "status"):
            value = text if route == "section" else res["status"]
            res["contract"][k] = value
            res[k] = value
    res.setdefault("uncertainty", {})["unmatched_numbers"] = chk.get("offenders", [])

    res.setdefault("change_log", {})["rechecked_at"] = util.now_iso()
    util.jdump(res, res_p)
    return dict(result=str(res_p), gate=gate)
