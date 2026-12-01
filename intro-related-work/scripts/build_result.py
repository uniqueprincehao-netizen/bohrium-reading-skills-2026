#!/usr/bin/env python3
"""build_result.py — 把台账、草稿、机检报告汇总成 /app/output/result.json。

用法:
  python3 build_result.py [--work /app/work] [--out /app/output] [--case /input/case.json]
  python3 build_result.py --check        # 只校验已有 result.json，不重写

要点:
  * case_id 必填，且与输入一致。
  * output_contract 的每个字段都铺进结果（认不出的置 null 并列入人工确认）。
  * fact_source_map 自动从正文推导（数字→证据、引文→台账、判断→basis），可与人工补充合并。
  * status 由机检结果与缺口共同决定，不允许在有 ERROR 时写 success。
"""
from __future__ import annotations

from evidence import quantities, contract_names, verification_signature
import argparse
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
CJK = re.compile(r"[\u4e00-\u9fff]")

CITE_TEX = re.compile(r"\\(?:cite|citep|citet|autocite|parencite)\*?(?:\[[^\]]*\])*\{([^}]*)\}")
CITE_BRACKET = re.compile(r"\[\[([A-Za-z0-9_:.\-]+)\]\]")
AUTHOR_YEAR = re.compile(
    r"[（(]\s*([A-Z\u4e00-\u9fff][\w\u4e00-\u9fff'’\-\.]*(?:\s*(?:&|、|和|and)\s*[A-Z\u4e00-\u9fff][\w\u4e00-\u9fff'’\-\.]*)?"
    r"(?:\s*et\s+al\.?|\s*等)?)\s*[,，]\s*((?:19|20)\d{2})[a-z]?\s*[)）]"
)
NUM = re.compile(r"(?<![\w.,\-])(\d+(?:\.\d+)?)\s*(%|‰|ms|s|min|h|km|kg|t)?(?![\w])")
JUDGMENT = re.compile(r"(we argue|we suggest|我们认为|笔者判断|我们判断|to our reading)", re.I)

CONTRACT_ALIASES = {
    "introduction": "outputs.introduction", "intro": "outputs.introduction", "引言": "outputs.introduction",
    "background": "outputs.introduction",
    "related_work": "outputs.related_work", "relatedwork": "outputs.related_work", "相关工作": "outputs.related_work",
    "literature_review": "outputs.related_work",
    "contributions": "outputs.contributions", "contribution": "outputs.contributions", "贡献": "outputs.contributions",
    "references": "outputs.reference_list", "reference_list": "outputs.reference_list",
    "bibliography": "outputs.reference_list", "参考文献": "outputs.reference_list",
    "reference": "outputs.reference_list",
    "fact_source_map": "fact_source_map", "source_map": "fact_source_map", "来源映射": "fact_source_map",
    "gap": "gap_derivation", "research_gap": "gap_derivation", "研究空白": "gap_derivation",
    "gap_derivation": "gap_derivation",
    "draft": "target_artifact", "manuscript": "target_artifact", "artifact": "target_artifact",
    "产物": "target_artifact", "text": "outputs.draft_text",
    "status": "status", "uncertainty": "uncertainties", "uncertainties": "uncertainties",
    "notes": "notes", "citation": "citation_summary", "citations": "citation_summary",
    "verification": "verification", "limits": "limits",
}


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def load(p, d=None):
    try:
        with open(p, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return d


def read(p) -> str:
    try:
        return Path(p).read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


def norm_key(s: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "_", str(s).strip().lower()).strip("_")


def split_draft(text: str) -> dict:
    """把草稿拆成 introduction / related_work / reference_list。"""
    out = {"introduction": "", "related_work": "", "reference_list": ""}
    m_ref = re.search(r"(?im)^#{1,3}\s*(References|Bibliography|参考文献)\s*$", text)
    body = text
    if m_ref:
        out["reference_list"] = text[m_ref.end():].strip()
        body = text[: m_ref.start()]
    h_rw = re.search(r"(?im)^#{1,4}\s*(?:\d+\.?\s*)?(Related Work|Related Works|相关工作|文献综述)\s*$", body)
    h_intro = re.search(r"(?im)^#{1,4}\s*(?:\d+\.?\s*)?(Introduction|引言)\s*$", body)
    if h_intro and h_rw and h_rw.start() > h_intro.start():
        out["introduction"] = body[h_intro.end(): h_rw.start()].strip()
        out["related_work"] = body[h_rw.end():].strip()
    elif h_rw:
        out["related_work"] = body[h_rw.end():].strip()
        out["introduction"] = body[: h_rw.start()].strip()
    else:
        out["introduction"] = body.strip()
    for k in out:
        out[k] = re.sub(r"<!--.*?-->", "", out[k], flags=re.S).strip()
    return out


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[。！？；!?;])\s*|(?<=[.])\s+(?=[A-Z\u4e00-\u9fff(（])", text)
    return [p.strip() for p in parts if p and len(p.strip()) > 12]


def citation_index(cl: dict) -> tuple[set[str], list[dict]]:
    entries = cl.get("entries") or []
    return {str(e.get("key")) for e in entries if e.get("key")}, entries


def map_numeric_refs(refs: str, entries: list[dict]) -> dict[int, str]:
    mapping: dict[int, str] = {}
    if not refs:
        return mapping
    for m in re.finditer(r"(?m)^\s*\[(\d{1,3})\]\s*(.+)$", refs):
        idx, body = int(m.group(1)), m.group(2)
        y = re.search(r"(?:19|20)\d{2}", body)
        first = re.match(r"[\u4e00-\u9fff]{2,4}|[A-Z][A-Za-z'\-]+", body.strip())
        if not (y and first):
            continue
        tok = first.group(0).lower()
        for e in entries:
            if str(e.get("year")) == y.group(0) and tok in str(e.get("authors") or "").lower():
                mapping[idx] = str(e.get("key"))
                break
    return mapping


def keys_in_sentence(s: str, entries: list[dict], num_map: dict[int, str] | None = None) -> list[str]:
    keys = []
    for m in CITE_TEX.finditer(s):
        keys += [k.strip() for k in re.split(r"\s*,\s*", m.group(1)) if k.strip()]
    for m in CITE_BRACKET.finditer(s):
        keys.append(m.group(1))
    for m in re.finditer(r"\[(\d{1,3}(?:\s*[,–\-]\s*\d{1,3})*)\]", s):
        if num_map:
            for tok in re.split(r"\s*[,–\-]\s*", m.group(1)):
                if tok.isdigit() and num_map.get(int(tok)):
                    keys.append(num_map[int(tok)])
    for m in AUTHOR_YEAR.finditer(s):
        name, year = m.group(1), m.group(2)
        first = re.split(r"\s*(?:&|、|和|and)\s*", name.replace("等", "").replace("et al", ""))[0]
        surname = first.split(",")[0].strip()
        for e in entries:
            if str(e.get("year")) == year and surname and surname.lower() in str(e.get("authors") or "").lower():
                keys.append(str(e.get("key")))
    return list(dict.fromkeys(keys))


def auto_fact_map(draft: dict, ev: dict, cl: dict, limit: int = 80) -> list[dict]:
    _, entries = citation_index(cl)
    num_map = map_numeric_refs(draft.get("reference_list", ""), entries)
    ev_entries = ev.get("entries") or []
    out, seen = [], set()

    def push(item):
        sig = (item["kind"], item["claim"], item.get("source"), item.get("value"))
        if sig in seen or len(out) >= limit:
            return
        seen.add(sig)
        out.append(item)

    for s in sentences(draft["introduction"] + "\n" + draft["related_work"]):
        ks = keys_in_sentence(s, entries, num_map)
        for k in ks:
            e = next((x for x in entries if str(x.get("key")) == k), {})
            push({"kind": "attribution" if re.search(r"(提出|采用|报告|表明|propos|adopt|report|show)", s) else "citation",
                  "claim": s[:150], "key": k, "locator": str(e.get("locator") or e.get("venue") or ""),
                  "source": f"citation:{k}", "verified": str(e.get("verified") or "unverified")})
        # 数字溯源
        for _, val in quantities(s):
            hit = next((entry for entry in ev_entries if val in {
                value for _, value in quantities(str(entry.get("quote") or ""))
            }), None)
            if hit:
                push({"kind": "number", "claim": s[:150], "value": val,
                      "locator": str(hit.get("locator") or ""), "source": f"evidence:{hit.get('id')}",
                      "verified": "value_match_only"})
        if JUDGMENT.search(s):
            push({"kind": "author_judgment", "claim": s[:150], "basis": "",
                  "source": "judgment", "verified": "author"})
    return out


def citation_summary(draft_text: str, cl: dict, lint: dict, style: str = "") -> dict:
    keys, entries = citation_index(cl)
    refs = ""
    m = re.search(r"(?im)^#{1,3}\s*(References|Bibliography|参考文献)\s*$", draft_text)
    if m:
        refs = draft_text[m.end():]
    num_map = map_numeric_refs(refs, entries)
    used: set[str] = set()
    for s in sentences(draft_text):
        used.update(keys_in_sentence(s, entries, num_map))
    nums = re.findall(r"\[(\d{1,3})\]", draft_text)
    by = {"fulltext": 0, "abstract": 0, "metadata": 0, "unverified": 0}
    for e in entries:
        v = str(e.get("verified") or "unverified")
        by[v] = by.get(v, 0) + 1
    complete = sum(1 for e in entries if all(str(e.get(f) or "").strip() for f in ("authors", "year", "title", "venue")))
    return {
        "total_in_text": len(used) if used else len(set(nums)),
        "ledger_size": len(entries),
        "orphans": sorted(keys - used) if used else [],
        "unknown": (lint.get("metrics") or {}).get("unknown", []),
        "by_verification": by,
        "metadata_complete_ratio": round(complete / len(entries), 3) if entries else 0.0,
        "styles": style or "unknown",
        "reference_list_included": bool(draft_text and re.search(r"(?im)^#{1,3}\s*(References|参考文献)", draft_text)),
    }


def resolve_contract(contract, ctx: dict) -> tuple[dict, list[str]]:
    fields, unknown = {}, []
    names = contract_names(contract)
    for raw in names:
        if not raw:
            continue
        if raw in ctx and ctx[raw] is not None:
            fields[raw] = ctx[raw]
            continue
        nk = norm_key(raw)
        target = CONTRACT_ALIASES.get(nk)
        if not target:
            fields[raw] = None
            unknown.append(raw)
            continue
        val = ctx
        for part in target.split("."):
            val = val.get(part) if isinstance(val, dict) else None
        fields[raw] = val
        if val is None:
            unknown.append(raw)
    return fields, unknown


def build(args) -> int:
    work = Path(args.work)
    out = Path(args.out)
    manifest = load(work / "manifest.json", {}) or {}
    ev = load(work / "evidence_ledger.json", {}) or {}
    cl = load(work / "citation_ledger.json", {}) or {}
    gap = load(work / "gap_derivation.json", {}) or {}
    cb = load(work / "contribution_binding.json", {}) or {}
    lint = load(work / "lint_report.json", {}) or {}
    vb_extra = load(work / "version_boundary.json", {}) or {}
    extra = load(work / "result_extra.json", {}) or {}

    case = {}
    if args.case and Path(args.case).exists():
        case = load(args.case, {}) or {}
    if not case and manifest.get("case_path") and Path(manifest["case_path"]).exists():
        case = load(manifest["case_path"], {}) or {}
    case_id = str(case.get("case_id") or case.get("id") or manifest.get("case_id") or "unknown-case")

    draft_text = read(work / "draft.md") or read(out / "draft.md")
    if not draft_text.strip():
        print("[build] no draft found; write work/draft.md first", file=sys.stderr)
        return 2
    parts = split_draft(draft_text)

    contributions = [c.get("text") for c in (cb.get("contributions") or []) if c.get("text")]
    fact_map = extra.get("fact_source_map") or auto_fact_map(parts, ev, cl)
    counts = lint.get("counts") or {}
    metrics = lint.get("metrics") or {}

    limits = list(extra.get("limits") or [])
    human = list(vb_extra.get("human_confirmation") or [])
    if not cl.get("entries"):
        limits.append("无文献台账：文献级论断只能标为作者判断")
    if (ev.get("entries") or []) == []:
        limits.append("无证据台账：正文数字未做溯源")
    if metrics.get("works", 0) < 4:
        limits.append(f"比较矩阵仅 {metrics.get('works', 0)} 篇工作，Related Work 的分组对比证据不足")
    if not parts["related_work"]:
        limits.append("草稿未拆分出 Related Work 段落")
    if not parts["reference_list"]:
        limits.append("未输出参考文献表（任务未要求或元数据不足）")
    ev_entries = cl.get("entries") or []
    shallow = [e.get("key") for e in ev_entries if str(e.get("verified")) in {"abstract", "metadata"}]
    if shallow:
        limits.append(f"文献转述基于摘要/二手归纳（{len(shallow)} 篇未读全文）：文献级论断需作者对原文复核")
        human.append({"kind": "citation", "detail": f"{', '.join(map(str, shallow[:5]))} 等 {len(shallow)} 篇仅有摘要级依据，"
                                                    f"比较性论断建议核对原文后再定稿", "where": "citation_ledger.verified"})

    for e in cl.get("entries") or []:
        if str(e.get("verified")) == "unverified":
            human.append({"kind": "citation", "detail": f"{e.get('key')}：元数据未核验，需作者比对原文",
                          "where": "citation_ledger"})
    for m in re.finditer(r"\[\[CITE_NEEDED:\s*([^\]]*)\]\]", draft_text):
        human.append({"kind": "citation", "detail": f"引用占位：{m.group(1).strip()}", "where": "draft"})
    current_lint = bool(lint) and lint.get("input_signature") == verification_signature(work, draft_text)
    if not current_lint:
        limits.append("当前稿件和台账尚未通过本轮 lint 核对，请重新运行 lint.py。")
    fields_unknown = []
    contract = case.get("output_contract", manifest.get("output_contract") or {})
    ctx = {
        "outputs": {
            "introduction": parts["introduction"],
            "related_work": parts["related_work"],
            "contributions": contributions,
            "reference_list": parts["reference_list"],
            "draft_text": draft_text,
            "draft_path": str(out / "draft.md"),
            "draft_format": "markdown",
        },
        "fact_source_map": fact_map,
        "gap_derivation": {**gap, "rendered_sentence": gap.get("rendered_sentence") or ""},
        "citation_summary": citation_summary(draft_text, cl, lint, str((manifest.get("plan") or {}).get("citation_style") or "")),
        "status": None,
        "uncertainties": list(manifest.get("uncertainties") or []) + list(extra.get("uncertainties") or []),
        "verification": {},
        "limits": limits,
        "notes": extra.get("notes", ""),
        "target_artifact": {},
    }
    errors = int(counts.get("errors") or 0)
    has_placeholder = bool(re.search(r"\[\[CITE_NEEDED:", draft_text))
    status = "success"
    gap_sentence = " ".join(str(gap.get("rendered_sentence") or "").split())
    has_gap_evidence = (
        bool(gap_sentence) and gap_sentence in " ".join(draft_text.split())
        and bool(metrics.get("gap_chain_valid"))
    )
    bound_contributions = (metrics.get("contributions", 0) > 0 and
                           metrics.get("with_anchor", 0) == metrics.get("contributions"))
    four_parts = all((parts["introduction"], parts["related_work"], has_gap_evidence, bound_contributions))
    if not current_lint or lint.get("verdict") != "pass" or errors or has_placeholder or not four_parts:
        status = "partial"
    if not parts["introduction"]:
        status = "failed"
    ctx["status"] = status

    target = {
        "path": str(out / "draft.md"),
        "kind": "editable_markdown",
        "meets": "可编辑 Markdown 稿件",
        "not_yet": "；".join(limits) if limits else "",
    }
    if not has_gap_evidence:
        human.append({"kind": "research_gap", "detail": "补充从现有工作推导研究空白的证据", "where": "gap_derivation.json"})
    if not bound_contributions:
        human.append({"kind": "contribution", "detail": "核对每条贡献的原始图表、段落或文件位置", "where": "contribution_binding.json"})
    verification = {
        "commands": ([{"cmd": lint.get("command"), "verdict": lint.get("verdict")}] if current_lint else []),
        "lint": {"errors": errors, "warnings": int(counts.get("warnings") or 0),
                 "verdict": lint.get("verdict", "unknown") if current_lint else "unverified", "report": str(work / "lint_report.json")},
        "waivers": (load(work / "lint_waivers.json", {}) or {}).get("waivers", []),
        "self_check": {
            "four_parts": four_parts,
            "gap_evidence_present": has_gap_evidence,
            "all_contributions_anchored": bound_contributions,
            "groups": metrics.get("groups", 0),
            "contributions": metrics.get("contributions", 0),
            "contributions_with_anchor": metrics.get("with_anchor", 0),
            "numbers_provenance_ratio": metrics.get("provenance_ratio", 0),
        },
    }
    ctx["target_artifact"] = target
    ctx["verification"] = verification

    changes = vb_extra.get("changes") or []
    version_boundary = {
        "produced_from": f"{manifest.get('case_path')} + {len(manifest.get('materials') or [])} materials",
        "changes": changes,
        "human_confirmation": human,
        "material_gaps": vb_extra.get("material_gaps") or [m for m in (manifest.get("materials") or []) if m.get("needs_ocr")],
        "anomalies": vb_extra.get("anomalies") or [],
    }

    ctx.update({"case_id": case_id, "version_boundary": version_boundary,
                "contribution_binding": cb.get("contributions") or []})
    supplied = extra.get("contract_fields") or {}
    if isinstance(supplied, dict):
        ctx.update({k: v for k, v in supplied.items() if k not in ctx and v is not None})
    contract_fields, fields_unknown = resolve_contract(contract, ctx)
    if fields_unknown:
        human.append({"kind": "contract_field", "detail": ", ".join(fields_unknown), "where": "case.json"})
        if status == "success":
            status = ctx["status"] = "partial"
            contract_fields, fields_unknown = resolve_contract(contract, ctx)
    evidence_files = {}
    for name in ("evidence_ledger.json", "citation_ledger.json", "comparison_matrix.md",
                 "gap_derivation.json", "contribution_binding.json", "lint_report.json"):
        if (work / name).is_file():
            evidence_files[Path(name).stem] = "evidence/" + name
    ctx["outputs"]["evidence_files"] = evidence_files
    result = {
        "case_id": case_id,
        "sources": [{k: m[k] for k in ("name", "path", "pages", "method") if k in m}
                    for m in manifest.get("materials", [])],
        "status": status,
        "task": manifest.get("plan") or {},
        "outputs": ctx["outputs"],
        "target_artifact": target,
        "fact_source_map": fact_map,
        "gap_derivation": ctx["gap_derivation"],
        "contribution_binding": cb.get("contributions") or [],
        "citation_summary": ctx["citation_summary"],
        "version_boundary": version_boundary,
        "verification": verification,
        "uncertainties": ctx["uncertainties"],
        "human_confirmation": human,
        "limits": limits,
        "change_log": extra.get("change_log") or "",
        "output_contract": {"raw": contract, "fields": contract_fields, "unmapped": fields_unknown},
        "generated_at": now(),
        "skill": {"name": "intro-related-work", "root": str(SKILL_ROOT)},
    }
    # 契约字段平铺到顶层（评审按字段名取值）
    for k, v in contract_fields.items():
        result.setdefault(k, v)

    out.mkdir(parents=True, exist_ok=True)
    (out / "draft.md").write_text(draft_text, encoding="utf8")
    (out / "evidence").mkdir(exist_ok=True)
    for path in evidence_files.values():
        shutil.copyfile(work / Path(path).name, out / path)
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "change_log.md").write_text(render_change_log(result), encoding="utf-8")
    (out / "uncertainties.md").write_text(render_uncertainties(result), encoding="utf-8")

    print(f"[build] case_id  : {case_id}")
    print(f"[build] status   : {status}")
    print(f"[build] outputs  : intro {len(parts['introduction'])} chars / rw {len(parts['related_work'])} chars / "
          f"contrib {len(contributions)} / refs {'yes' if parts['reference_list'] else 'no'}")
    print(f"[build] fact_map : {len(fact_map)} entries")
    print(f"[build] contract : {len(contract_fields)} fields mapped, {len(fields_unknown)} unmapped")
    print(f"[build] limits   : {len(limits)}  human_confirmation: {len(human)}")
    print(f"[build] written  : {out/'result.json'}")
    return 0 if status != "failed" else 1


def render_change_log(r: dict) -> str:
    lines = [f"# 变更记录 — {r['case_id']}", "", f"生成时间：{r['generated_at']}", f"状态：`{r['status']}`", ""]
    ch = r["version_boundary"].get("changes") or []
    lines.append("## 相对输入材料的改动")
    if ch:
        for c in ch:
            lines.append(f"- **{c.get('where','')}**：{c.get('what','')}（原因：{c.get('why','')}）")
    else:
        lines.append("- 未记录逐条改动：本次为由材料到初稿的生成，正文每句的来源见 `result.json.fact_source_map`。")
    lines += ["", "## 核验记录"]
    v = r["verification"]
    for c in v.get("commands") or []:
        lines.append(f"- `{c.get('cmd')}` → exit {c.get('exit')}")
    lines.append(f"- 机检：ERROR {v['lint']['errors']} / WARN {v['lint']['warnings']}（{v['lint'].get('verdict')}）")
    sc = v.get("self_check") or {}
    lines.append(f"- 结构：四段齐全={sc.get('four_parts')}；比较组={sc.get('groups')}；"
                 f"贡献={sc.get('contributions')}（有锚点 {sc.get('contributions_with_anchor')}）；"
                 f"数字溯源率={sc.get('numbers_provenance_ratio')}")
    if r.get("human_confirmation"):
        lines += ["", "## 待人工确认"]
        for h in r["human_confirmation"]:
            lines.append(f"- [{h.get('kind')}] {h.get('detail')}（位置：{h.get('where')}）")
    if r.get("limits"):
        lines += ["", "## 本次未做到"]
        for l in r["limits"]:
            lines.append(f"- {l}")
    return "\n".join(lines) + "\n"


def render_uncertainties(r: dict) -> str:
    lines = [f"# 不确定性与假设 — {r['case_id']}", ""]
    u = r.get("uncertainties") or []
    if not u:
        lines.append("无记录。")
    for x in u:
        if isinstance(x, dict):
            lines.append(f"- **{x.get('item','')}** → 假设：{x.get('assumption','')}；影响：{x.get('impact','')}")
        else:
            lines.append(f"- {x}")
    return "\n".join(lines) + "\n"


def check(args) -> int:
    out = Path(args.out)
    p = out / "result.json"
    r = load(p)
    if not r:
        print(f"[check] cannot read {p}", file=sys.stderr)
        return 2
    problems = []
    if not r.get("case_id") or r["case_id"] == "unknown-case":
        problems.append("case_id 缺失或为 unknown-case")
    for f in ("status", "outputs", "fact_source_map", "version_boundary", "verification", "uncertainties"):
        if f not in r:
            problems.append(f"缺字段 {f}")
    ev = load(Path(args.work) / "evidence_ledger.json", {}) or {}
    cl = load(Path(args.work) / "citation_ledger.json", {}) or {}
    ev_ids = {str(e.get("id")) for e in (ev.get("entries") or []) if e.get("id")}
    keys = {str(e.get("key")) for e in (cl.get("entries") or []) if e.get("key")}
    for item in r.get("fact_source_map") or []:
        src = str(item.get("source") or "")
        if src.startswith("evidence:") and src.split(":", 1)[1] not in ev_ids:
            problems.append(f"fact_source_map 指向不存在的证据 {src}")
        if src.startswith("citation:") and src.split(":", 1)[1] not in keys:
            problems.append(f"fact_source_map 指向不存在的引文 {src}")
    for c in r.get("contribution_binding") or []:
        for a in c.get("anchors") or []:
            if a not in ev_ids:
                problems.append(f"贡献 {c.get('n')} 锚点 {a} 不存在")
    if (r.get("citation_summary") or {}).get("unknown"):
        problems.append("citation_summary.unknown 非空：存在台账外的引文")
    if r.get("status") == "success" and (r.get("verification") or {}).get("lint", {}).get("errors", 0) > 0:
        problems.append("status=success 但机检仍有 ERROR")
    if r.get("status") == "success" and not r.get("limits") and (r.get("citation_summary") or {}).get("total_in_text", 0) == 0:
        problems.append("无引文却声明 success")
    unmapped = ((r.get("output_contract") or {}).get("unmapped") or [])
    if unmapped:
        problems.append(f"output_contract 有未映射字段：{unmapped}")
    if problems:
        print("[check] FAIL")
        for x in dict.fromkeys(problems):
            print(f"  - {x}")
        return 1
    print(f"[check] OK  status={r['status']}  fact_map={len(r.get('fact_source_map') or [])}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="assemble result.json from work artifacts")
    ap.add_argument("--work", default="/app/work" if Path("/app").exists() else "./work")
    ap.add_argument("--out", default="/app/output" if Path("/app").exists() else "./output")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    return check(args) if args.check else build(args)


if __name__ == "__main__":
    sys.exit(main())
