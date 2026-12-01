#!/usr/bin/env python3
"""lint.py — 对草稿做确定性机检：套话、引文、数字溯源、贡献锚点、分组、空白链、篇幅。

用法:
  python3 lint.py [--work /app/work] [--draft PATH] [--lang auto|zh|en]
                  [--strict] [--fix-loop] [--json-only]

退出码: 0 无错误 | 1 有 ERROR（--strict 时 WARN 也算） | 2 输入缺失

设计原则:
  1. 只做确定性检查，不做语义判断——不猜"写得好不好"，只查"能不能回溯"。
  2. ERROR 只给"可机械判定且一定错"的问题（引文不在册、数字无源、贡献无锚点、空白链断裂）。
  3. 其余一律 WARN，并在输出里给可执行的修法（hint），避免作者被无谓阻塞。
"""
from __future__ import annotations

from evidence import quantities, verification_signature
import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
BOILERPLATE = SKILL_ROOT / "references" / "boilerplate.json"

CJK = re.compile(r"[\u4e00-\u9fff]")
CITE_TEX = re.compile(r"\\(?:cite|citep|citet|autocite|parencite)\*?(?:\[[^\]]*\])*\{([^}]*)\}")
CITE_BRACKET = re.compile(r"\[\[([A-Za-z0-9_:.\-]+)\]\]")
CITE_NEEDED = re.compile(r"\[\[CITE_NEEDED:\s*([^\]]*)\]\]")
AUTHOR_YEAR = re.compile(
    r"[（(]\s*([A-Z\u4e00-\u9fff][\w\u4e00-\u9fff'’\-\.]*(?:\s*(?:&|、|和|and)\s*[A-Z\u4e00-\u9fff][\w\u4e00-\u9fff'’\-\.]*)?"
    r"(?:\s*et\s+al\.?|\s*等)?)\s*[,，]\s*((?:19|20)\d{2})[a-z]?\s*[)）]"
)
NARRATIVE_AY = re.compile(r"([A-Z][A-Za-z'’\-]+)(?:\s+et\s+al\.?)?\s*\(((?:19|20)\d{2})[a-z]?\)")
NUMERIC_CITE = re.compile(r"\[(\d{1,3}(?:\s*[,–\-]\s*\d{1,3})*)\]")
MEASURE = re.compile(
    r"(?<![\w.,\-])(\d+(?:\.\d+)?(?:\s*[×x]\s*10\^?-?\d+)?)\s*(%|‰|ms|μs|us|ns|s|sec|min|h|hr|km|m|kg|t|GB|MB|kWh|°C|dB)(?![\w])"
)
DECIMAL = re.compile(r"(?<![\w.,\-])(\d+\.\d+)(?![\w.,])")
YEARISH = re.compile(r"^(19|20)\d{2}$")

ZH_VERBS = ("提出", "表明", "发现", "采用", "通过", "优于", "低于", "高于", "相比", "对比", "报告",
            "证明", "指出", "实现", "利用", "基于", "构建", "给出", "估计", "验证", "观察到", "认为",
            "假设", "推广", "扩展", "改进", "比较", "依赖", "要求", "忽略", "未考虑", "需要", "取决于",
            "视为", "当作", "包含", "定义", "建模", "求解", "触发", "判断", "导致", "使得", "影响",
            "支持", "降", "升", "达到", "压到", "只剩", "只按", "不改", "不含", "可预期", "留到",
            "只需", "留下", "生成", "训练", "微调", "回退", "兼得", "依赖", "修正")
EN_VERBS = ("propos", "show", "report", "find", "adopt", "outperform", "compar", "suggest", "demonstrat",
            "achiev", "use", "based on", "argue", "observ", "measur", "assum", "requir", "extend",
            "improv", "relax", "ignore", "omit", "estimat", "validat", "provid", "need", "depend",
            "treat", "contain", "defin", "model", "solv", "trigger", "lead", "affect", "enabl", "allow")

SCOPE_OVERREACH = re.compile(r"(所有|各类|任何|全部|一切|普遍适用|通用|all |any |every |universal|general-purpose|regardless of)", re.I)
SECTION_KEYS = {
    "background": ("background", "背景", "introduction", "引言"),
    "problem": ("problem", "问题", "motivation", "动机"),
    "why-now": ("why", "timing", "为何", "时机"),
    "approach": ("approach", "method", "our work", "本文", "方法"),
    "contributions": ("contribution", "贡献"),
    "related_work": ("related work", "related", "相关工作", "文献综述"),
    "gap": ("gap", "空白", "不足"),
}


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def load(path: Path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


class Report:
    def __init__(self) -> None:
        self.findings: list[dict] = []

    def add(self, level: str, cid: str, where: str, excerpt: str, hint: str) -> None:
        self.findings.append({"level": level, "id": cid, "where": where,
                              "excerpt": re.sub(r"\s+", " ", excerpt)[:160], "hint": hint})

    def error(self, cid, where, excerpt, hint):
        self.add("error", cid, where, excerpt, hint)

    def warn(self, cid, where, excerpt, hint):
        self.add("warn", cid, where, excerpt, hint)

    def counts(self) -> dict:
        e = sum(1 for f in self.findings if f["level"] == "error")
        w = sum(1 for f in self.findings if f["level"] == "warn")
        return {"errors": e, "warnings": w}


# ------------------------------------------------------------------ text utils
def strip_code(text: str) -> str:
    """去掉 HTML 注释与参考文献表，避免把模板提示当正文检查。"""
    text = re.sub(r"<!--.*?-->", "\n", text, flags=re.S)
    return text


def split_refs(text: str) -> tuple[str, str]:
    m = re.search(r"\n#{1,3}\s*(References|REFERENCES|参考文献|Bibliography)\s*\n", text)
    if m:
        return text[: m.start()], text[m.start():]
    return text, ""


def paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[。！？；!?;])\s*|(?<=[.])\s+(?=[A-Z\u4e00-\u9fff(（])", text)
    return [p.strip() for p in parts if p and p.strip()]


def norm_num(s: str) -> str:
    return s.replace(" ", "").replace(",", "").replace("，", "").lower().replace("×", "x")


def detect_sections(text: str) -> dict[str, bool]:
    found = {}
    markers = set(re.findall(r"<!--\s*sec:([a-z0-9_\-]+)\s*-->", text))
    heads = [h.strip().lower() for h in re.findall(r"^#{1,4}\s+(.+)$", text, re.M)]
    for key, kws in SECTION_KEYS.items():
        hit = any(m.replace("_", "-").startswith(key.replace("_", "-")) for m in markers)
        if not hit:
            hit = any(any(k.lower() in h for k in kws) for h in heads)
        if not hit and key == "contributions":
            hit = bool(re.search(r"(本文的?贡献|我们的?贡献|contributions? (are|如下)|our contributions)", text, re.I))
        if not hit and key == "gap":
            hit = bool(re.search(r"(研究空白|现有工作(均|都)未|缺口在于|research gap)", text, re.I))
        found[key] = hit
    return found


def section_slice(text: str, key: str) -> str:
    """粗略取某段落的文本范围：从 marker/标题到下一个 marker/标题。"""
    pats = [rf"<!--\s*sec:{key}[a-z0-9_\-]*\s*-->"]
    for p in pats:
        m = re.search(p, text, re.I)
        if m:
            rest = text[m.end():]
            nxt = re.search(r"<!--\s*sec:|^#{1,4}\s+", rest, re.M)
            return rest[: nxt.start()] if nxt else rest
    return ""


# ------------------------------------------------------------------ checks
def check_boilerplate(rep: Report, body: str, lang: str) -> dict:
    cfg = load(BOILERPLATE, {}) or {}
    patterns = [p for p in cfg.get("patterns", []) if p.get("lang", lang) == lang]
    threshold = int((cfg.get("density") or {}).get("density_threshold", 3))
    hits = 0
    for p in patterns:
        try:
            rx = re.compile(p["regex"])
        except re.error:
            continue
        for m in rx.finditer(body):
            line_start = body.rfind("\n", 0, m.start()) + 1
            line_no = body.count("\n", 0, m.start()) + 1
            rep.add("warn" if p.get("severity") != "error" else "error", p["id"],
                    f"L{line_no}", body[line_start: m.end() + 20], p.get("hint", ""))
            hits += 1
    dense = 0
    for i, para in enumerate(paragraphs(body), 1):
        n = sum(len(re.findall(p["regex"], para)) for p in patterns
                if p.get("severity") != "error" and _ok(p["regex"]))
        if n >= threshold:
            rep.error("boilerplate_density", f"¶{i}", para[:120],
                      f"该段命中 {n} 处套话：整段重写，先给事实再给评价")
            dense += 1
    return {"boilerplate_hits": hits, "dense_paragraphs": dense}


def _ok(regex: str) -> bool:
    try:
        re.compile(regex)
        return True
    except re.error:
        return False


def build_citation_index(ledger: dict) -> tuple[set[str], list[dict]]:
    entries = ledger.get("entries") or []
    keys = {str(e.get("key")) for e in entries if e.get("key")}
    return keys, entries


def match_author_year(name: str, year: str, entries: list[dict]) -> str | None:
    nm = name.replace("等", "").replace("et al", "").strip(" .")
    first = re.split(r"\s*(?:&|、|和|and)\s*", nm)[0].strip()
    surname = first.split(",")[0].strip()
    for e in entries:
        if str(e.get("year")) != str(year):
            continue
        authors = str(e.get("authors") or "")
        if surname and surname.lower() in authors.lower():
            return str(e.get("key"))
    return None


def map_numeric_refs(refs: str, entries: list[dict]) -> dict[int, str]:
    """把编号式参考文献表 [n] 映射回台账 key（按年份+首作者匹配）。"""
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


def check_citations(rep: Report, body: str, refs: str, entries: list[dict], keys: set[str], style: str = "") -> dict:
    used: set[str] = set()
    unknown: list[str] = []
    unresolved: list[str] = []
    num_map = map_numeric_refs(refs, entries)

    for m in CITE_TEX.finditer(body):
        for k in re.split(r"\s*,\s*", m.group(1)):
            k = k.strip()
            if not k:
                continue
            if k in keys:
                used.add(k)
            else:
                unknown.append(k)
                rep.error("cite_unknown", "tex-cite", m.group(0), f"键 {k} 不在 citation_ledger 中：先登记或改占位")
    for m in CITE_BRACKET.finditer(body):
        k = m.group(1)
        if k in keys:
            used.add(k)
        else:
            unknown.append(k)
            rep.error("cite_unknown", "bracket-cite", m.group(0), f"键 {k} 不在 citation_ledger 中")

    for m in AUTHOR_YEAR.finditer(body):
        key = match_author_year(m.group(1), m.group(2), entries)
        if key:
            used.add(key)
        else:
            unresolved.append(m.group(0))
            rep.warn("cite_unresolved", "author-year", m.group(0),
                     "未能匹配台账：补登该文献，或改用台账 key")
    for m in NARRATIVE_AY.finditer(body):
        key = match_author_year(m.group(1), m.group(2), entries)
        if key:
            used.add(key)

    # 数字引用：查编号越界 + 通过参考文献表回填 used（供孤儿检查）
    numeric = NUMERIC_CITE.findall(body)
    if numeric:
        ref_items = re.findall(r"(?m)^\s*\[(\d{1,3})\]", refs)
        maxn = 0
        for grp in numeric:
            for tok in re.split(r"\s*[,–\-]\s*", grp):
                if tok.isdigit():
                    maxn = max(maxn, int(tok))
                    if num_map.get(int(tok)):
                        used.add(num_map[int(tok)])
        if ref_items and maxn > len(ref_items):
            rep.error("cite_numeric_range", "numeric", f"正文最大编号 [{maxn}]",
                      f"参考文献表只有 {len(ref_items)} 条：编号越界或漏排")
        elif not ref_items:
            lvl = rep.error if style == "numeric" else rep.warn
            lvl("cite_numeric_no_refs", "numeric", f"正文出现 [{maxn}] 编号引用",
                "未找到编号形式的参考文献表：numeric 格式下这是悬空引用，必须补参考文献表")
        if ref_items and not num_map:
            rep.warn("numeric_map_incomplete", "reference list", f"{len(ref_items)} 条",
                     "编号未能匹配到台账 key：核对作者/年份是否与 citation_ledger 一致")

    for m in CITE_NEEDED.finditer(body):
        rep.warn("cite_placeholder", "placeholder", m.group(0),
                 "占位引用必须列入 human_confirmation，并把 status 降为 partial")

    orphans = sorted(keys - used)
    for k in orphans:
        rep.warn("cite_orphan", "ledger", k, "台账里有但正文未引：要么引，要么从台账删除")

    # 引用是否挂在论断上（先去掉标题行，避免把 # 标题算进句子）
    # 判据：句内有引用但无归因/比较/关系动词 → 计为未绑定；只看比例，避免逐句误报
    bad, total, examples = 0, 0, []
    prose = re.sub(r"(?m)^#{1,4}.*$", "", body)
    for s in sentences(prose):
        if not (CITE_TEX.search(s) or AUTHOR_YEAR.search(s) or CITE_BRACKET.search(s) or NUMERIC_CITE.search(s)):
            continue
        total += 1
        low = s.lower()
        if not (any(v in s for v in ZH_VERBS) or any(v in low for v in EN_VERBS)):
            bad += 1
            if len(examples) < 3:
                examples.append(s)
    ratio = round(bad / total, 3) if total else 0.0
    if total and ratio > 0.3:
        rep.warn("cite_sentence_binding", "sentences", f"{bad}/{total} 句", 
                 "过半数带引用的句子没有归因/比较动词：把引用移到具体主张之后")
        for s in examples:
            rep.warn("cite_sentence_example", "sentence", s, "该句引用未绑定论断")
    return {"cited_in_text": len(used), "unknown": sorted(set(unknown)),
            "unresolved": unresolved[:20], "orphans": orphans,
            "unbound_sentences": bad, "unbound_ratio": ratio}


SECTION_NUM_BEFORE = re.compile(r"(第|§|Sec\.?|Section|表|图|Fig\.?|Table|式|Eq\.?|R\d)\s*$")
SECTION_NUM_AFTER = re.compile(r"^\s*(节|章|小节|节|%?\)|\s*–\s*\d+\.\d+)")


def check_numbers(rep: Report, body: str, ev: dict, cl: dict, allow: set[str]) -> dict:
    corpus = []
    for e in ev.get("entries") or []:
        corpus += [str(e.get("quote") or ""), str(e.get("summary") or ""), str(e.get("value") or "")]
    for c in cl.get("entries") or []:
        corpus += [str(c.get("finding") or ""), str(c.get("conditions") or ""), str(c.get("title") or "")]
    supported = {value for line in corpus for _, value in quantities(line)}
    checked = missing = 0
    for m, value in quantities(body):
        before = body[max(0, m.start() - 12):m.start()]
        if not m[2] and (SECTION_NUM_BEFORE.search(before) or re.match(r"\s*(?:节|章|小节)", body[m.end():])):
            continue
        checked += 1
        if value in supported or norm_num(value) in allow:
            continue
        missing += 1
        line_no = body.count("\n", 0, m.start()) + 1
        rep.error("number_provenance", f"L{line_no}", m.group(0),
                  "核对原值、正负号和单位，并在引文或证据台账中给出正确出处。")
    pct = 0.0 if checked == 0 else round(1 - missing / checked, 3)
    return {"numbers_checked": checked, "numbers_unbacked": missing, "provenance_ratio": pct}


def check_contributions(rep: Report, draft: str, raw: str, cb: dict, ev_ids: set[str]) -> dict:
    items = cb.get("contributions") or []
    if not items:
        rep.error("contribution_missing", "contribution_binding.json", "(空)",
                  "至少写 2 条贡献，并各绑 1 个证据锚点")
        return {"contributions": 0, "with_anchor": 0, "in_draft": 0}
    anchored = 0
    for it in items:
        n = it.get("n", "?")
        anchors = it.get("anchors") or []
        if not anchors:
            rep.error("anchor_missing", f"贡献 {n}", str(it.get("text"))[:100],
                      "该贡献没有任何证据锚点：从证据台账找 E id，找不到就删掉这条贡献")
        else:
            bad = [a for a in anchors if a not in ev_ids]
            if bad:
                rep.error("anchor_unknown", f"贡献 {n}", str(bad),
                          "锚点 id 不在 evidence_ledger 中")
            else:
                anchored += 1
        scope = str(it.get("scope") or "")
        if not scope:
            rep.warn("scope_missing", f"贡献 {n}", str(it.get("text"))[:100],
                     "缺 scope：写明该结论成立的条件/规模")
        elif SCOPE_OVERREACH.search(scope):
            rep.warn("scope_overreach", f"贡献 {n}", scope, "范围超出证据：收窄到证据覆盖的场景")
        q = str(it.get("quant") or "")
        if q and norm_num(q) not in norm_num(draft):
            rep.warn("quant_not_in_draft", f"贡献 {n}", q, "该量化值未在正文出现：补进正文或从绑定中删掉")

    sec = section_slice(raw, "contributions")
    if not sec:
        m = re.search(r"(?im)^#{1,4}\s*(Contributions|贡献)[^\n]*\n(.*?)(?=^#{1,4}\s|\Z)", draft, re.S)
        sec = m.group(2) if m else ""
    if sec:
        listed = len(re.findall(r"(?m)^\s*(?:\d{1,2}[.)]|[-*])\s+\S", sec))
    else:
        # 无独立小节时，回落到全文的编号列表（论文中贡献常直接列在引言末段）
        listed = len(re.findall(r"(?m)^\s*\d{1,2}[.)]\s+\S", draft))
    if listed and listed != len(items):
        rep.warn("contribution_count_mismatch", "draft", f"正文 {listed} 条 / 绑定 {len(items)} 条",
                 "正文条目与 contribution_binding 条数不一致：对齐后重跑")
    elif not listed:
        rep.warn("contribution_not_listed", "draft", "(未识别编号列表)",
                 "贡献应以编号列表出现，便于逐条对齐图表")
    return {"contributions": len(items), "with_anchor": anchored, "in_draft": listed}


def parse_matrix(path: Path) -> list[dict]:
    text = read_text(path)
    groups = []
    blocks = re.split(r"(?m)^##\s+", text)
    for b in blocks[1:]:
        title = b.splitlines()[0].strip()
        if any(k in title for k in ("接口", "interface", "handoff")):
            continue
        rows, header = [], None
        for line in b.splitlines():
            if not line.strip().startswith("|"):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if all(re.fullmatch(r":?-+:?", c) for c in cells if c):
                continue
            if header is None:
                header = cells
                continue
            rows.append(cells)
        works = [r for r in rows if r and not any("判词" in c for c in r)]
        verdict = [r for r in rows if r and any("判词" in c for c in r)]
        groups.append({"title": title, "header": header, "works": works, "verdict": bool(verdict)})
    return groups


def check_groups(rep: Report, matrix: Path) -> dict:
    if not matrix.exists():
        rep.error("matrix_missing", str(matrix), "(文件不存在)", "先写比较矩阵再写 Related Work")
        return {"groups": 0, "works": 0}
    groups = parse_matrix(matrix)
    if not groups:
        rep.error("matrix_empty", str(matrix), "(无分组)", "按分组轴写 2–3 组，每组 ≥2 篇")
        return {"groups": 0, "works": 0}
    total = sum(len(g["works"]) for g in groups)
    small = 0
    for g in groups:
        w = len(g["works"])
        if w < 2:
            small += 1
            rep.warn("group_min_size", g["title"], f"{w} 篇", "组内不足 2 篇：并入相邻组，或换分组轴")
        if not g["verdict"]:
            rep.warn("group_verdict_missing", g["title"], g["title"],
                     "缺少判词行：补「确立了什么 / 止步于哪」")
        hdr = g["header"] or []
        idx = next((i for i, h in enumerate(hdr) if "共同局限" in h or "局限" in h), None)
        if idx is not None:
            filled = sum(1 for r in g["works"] if idx < len(r) and r[idx] and r[idx] not in {"n.r.", "-", "—"})
            if filled == 0:
                rep.warn("group_limitation_empty", g["title"], "共同局限列为空",
                         "该列趋同是空白推导的前提：必须填")
    if len(groups) > 3:
        rep.warn("group_too_many", "matrix", f"{len(groups)} 组", "组数 >3 通常退化为逐篇摘要：合并到 2–3 组")
    if total and small == len(groups):
        rep.warn("matrix_no_group", "matrix", f"{len(groups)} 组均只有一篇",
                 "在现有材料范围内按同一比较维度写，说明材料不足造成的限制")
    return {"groups": len(groups), "works": total, "small_groups": small}


def check_gap(rep: Report, gap: dict, keys: set[str], draft: str) -> dict:
    required = ["from_works", "shared_limitation", "why_it_matters", "our_move", "falsifiable_claim"]
    missing = [k for k in required if not gap.get(k)]
    if missing:
        rep.error("gap_chain_broken", "gap_derivation.json", ",".join(missing),
                  "空白推导链不完整：缺一项就不是推导，是宣布")
        return {"ok": False, "from_works": 0}
    fw = list(dict.fromkeys(k for k in gap.get("from_works") or [] if k))
    not_in = [k for k in fw if k not in keys]
    if len(fw) < 2:
        rep.warn("gap_single_source", "gap_derivation.json", str(fw),
                 "仅写该文献显示的局限，缩小空白的适用范围，不概括整个领域")
    if not_in:
        rep.error("gap_from_works_unknown", "gap_derivation.json", str(not_in), "这些键不在 citation_ledger 中")
    strength = gap.get("strength")
    if strength not in {"derived", "author_judgment"}:
        rep.error("gap_strength", "gap_derivation.json", str(strength), "strength 只能是 derived / author_judgment")
    claim = str(gap.get("falsifiable_claim") or "")
    if not re.search(r"\d", claim) and not re.search(r"(优于|低于|高于|不高于|better|lower|higher|within)", claim):
        rep.warn("gap_claim_weak", "gap_derivation.json", claim, "断言缺可量化比较：补条件+对象+数值")
    term = str(gap.get("interface_term") or "")
    if term:
        if draft.count(term) < 2:
            rep.warn("gap_interface_term", "draft", term, "接口词应在 Related Work 末段与空白段各出现一次")
    else:
        rep.warn("gap_interface_missing", "gap_derivation.json", "(空)", "填 interface_term，便于核对两段衔接")
    return {"gap_chain_valid": bool(fw) and not not_in and strength == "derived",
            "from_works": len(fw), "strength": strength}


def check_meta(rep: Report, entries: list[dict]) -> dict:
    if not entries:
        rep.warn("citation_ledger_empty", "citation_ledger.json", "(空)",
                 "没有文献台账：引用无法核验，只能产出 partial")
        return {"entries": 0, "complete": 0.0, "unverified": 0}
    complete = 0
    unverified = []
    for e in entries:
        ok = all(str(e.get(f) or "").strip() for f in ("authors", "year", "title", "venue"))
        complete += 1 if ok else 0
        if not ok:
            rep.warn("metadata_incomplete", str(e.get("key")), str(e.get("key")),
                     "authors/year/title/venue 不全：补齐或降级 verified")
        if str(e.get("verified")) == "unverified":
            unverified.append(str(e.get("key")))
            rep.warn("cite_unverified", str(e.get("key")), str(e.get("title"))[:80],
                     "未核验条目必须进 human_confirmation")
    ratio = round(complete / len(entries), 3)
    if ratio < 0.8:
        rep.warn("metadata_ratio", "citation_ledger.json", f"{ratio}", "元数据完整率 <0.8：投稿会被退")
    return {"entries": len(entries), "complete": ratio, "unverified": unverified}


def check_length(rep: Report, draft: str, plan: dict) -> dict:
    lang = plan.get("language", "en")
    rw = 0
    body, refs = split_refs(draft)
    rw_text = ""
    m = re.search(r"(?im)^#{1,4}\s*(Related Work|相关工作|文献综述)[^\n]*$", body)
    if m:
        rest = body[m.end():]
        nxt = re.search(r"(?m)^#{1,4}\s+\S", rest)
        rw_text = rest[: nxt.start()] if nxt else rest
        rw = len(CJK.findall(rw_text)) if lang == "zh" else len(re.findall(r"\S+", rw_text))
    intro = len(CJK.findall(body)) if lang == "zh" else len(re.findall(r"\S+", body))
    intro -= rw
    out = {"intro": intro, "related_work": rw}
    for key in ("intro_words", "related_work_words"):
        target = int(plan.get(key) or 0)
        actual = intro if key == "intro_words" else rw
        if target and actual:
            if actual < target * 0.75:
                rep.warn("length_short", key, f"{actual}/{target}", "偏短：补比较维度或具体条件，不要加形容词")
            elif actual > target * 1.25:
                rep.warn("length_long", key, f"{actual}/{target}", "偏长：删套话与重复论断")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="lint the draft against ledgers")
    ap.add_argument("--work", default=None)
    ap.add_argument("--draft", default=None)
    ap.add_argument("--lang", default="auto", choices=["auto", "zh", "en"])
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--fix-loop", action="store_true")
    ap.add_argument("--json-only", action="store_true")
    args = ap.parse_args()

    work = Path(args.work or ("/app/work" if Path("/app").exists() else "./work"))
    if not work.exists():
        print(f"[lint] work dir not found: {work}", file=sys.stderr)
        return 2

    manifest = load(work / "manifest.json", {}) or {}
    plan = manifest.get("plan") or {}
    lang = args.lang if args.lang != "auto" else (plan.get("language") or "en")

    draft_path = Path(args.draft) if args.draft else (work / "draft.md")
    if not draft_path.exists():
        alt = Path("/app/output/draft.md")
        draft_path = alt if alt.exists() else draft_path
    raw = read_text(draft_path)
    if not raw.strip():
        print(f"[lint] draft empty or missing: {draft_path}", file=sys.stderr)
        return 2

    body_all = strip_code(raw)
    body, refs = split_refs(body_all)
    ev = load(work / "evidence_ledger.json", {}) or {}
    cl = load(work / "citation_ledger.json", {}) or {}
    gap = load(work / "gap_derivation.json", {}) or {}
    cb = load(work / "contribution_binding.json", {}) or {}
    allow_raw = load(work / "allowed_numbers.json", {}) or {}
    allow = {norm_num(str(x)) for x in (allow_raw.get("numbers") or [])}

    ev_ids = {str(e.get("id")) for e in (ev.get("entries") or []) if e.get("id")}
    keys, entries = build_citation_index(cl)

    rep = Report()
    if not ev.get("entries"):
        rep.error("evidence_ledger_empty", "evidence_ledger.json", "(空)",
                  "没有证据台账：正文数字无法溯源，贡献无法绑定")

    metrics: dict = {}
    metrics.update(check_groups(rep, work / "comparison_matrix.md"))
    metrics.update(check_boilerplate(rep, body, lang))
    metrics.update(check_citations(rep, body, refs, entries, keys, str(plan.get("citation_style") or "")))
    metrics.update(check_numbers(rep, body, ev, cl, allow))
    metrics.update(check_contributions(rep, body_all, raw, cb, ev_ids))
    metrics.update(check_gap(rep, gap, keys, body_all))
    metrics.update(check_meta(rep, entries))
    metrics.update(check_length(rep, body_all, plan))
    sections = detect_sections(raw)
    for k in ("background", "related_work", "contributions"):
        if not sections.get(k):
            rep.error("section_missing", "draft", k, f"缺少「{k}」部分：四段缺一即不完整")
    if not sections.get("gap"):
        rs = str(gap.get("rendered_sentence") or "")
        sections["gap"] = bool(rs) and rs[:15] in body_all
        if not sections["gap"]:
            rep.warn("section_gap_missing", "draft", "gap",
                     "未识别到空白段：单独成段并点明共同前提，或在 gap_derivation.rendered_sentence 记录原句")

    counts = rep.counts()
    prev = load(work / "lint_report.json", None) or {}
    prev_keys = {(f["id"], f["excerpt"]) for f in prev.get("findings", [])} if prev else set()
    cur_keys = {(f["id"], f["excerpt"]) for f in rep.findings}
    diff = {"fixed": len(prev_keys - cur_keys), "new": len(cur_keys - prev_keys),
            "remaining": len(prev_keys & cur_keys)} if prev_keys else None

    report = {
        "generated_at": now(),
        "command": " ".join([Path(sys.argv[0]).name] + sys.argv[1:]),
        "draft": str(draft_path),
        "input_signature": verification_signature(work, raw),
        "draft_sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16],
        "language": lang,
        "counts": counts,
        "metrics": metrics,
        "sections": sections,
        "diff_vs_previous": diff,
        "findings": rep.findings,
        "verdict": "pass" if counts["errors"] == 0 and (not args.strict or counts["warnings"] == 0) else "fail",
    }
    (work / "lint_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.json_only:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"[lint] draft: {draft_path}  ({report['draft_sha256']})  lang={lang}")
        print("[lint] metrics: " + "  ".join(f"{k}={v}" for k, v in metrics.items()
                                             if isinstance(v, (int, float, str))))
        if diff:
            print(f"[lint] vs previous run: fixed={diff['fixed']} new={diff['new']} remaining={diff['remaining']}")
        if rep.findings:
            print("-" * 78)
            order = {"error": 0, "warn": 1}
            for f in sorted(rep.findings, key=lambda x: (order[x["level"]], x["id"])):
                print(f"  {f['level'].upper():<5} {f['id']:<26} {f['where']:<14} {f['excerpt'][:56]}")
        print("-" * 78)
        print(f"[lint] ERROR {counts['errors']} / WARN {counts['warnings']}  ->  {report['verdict'].upper()}")
        if args.fix_loop and counts["errors"] + counts["warnings"] > 0:
            print("[lint] 下一轮优先处理（按影响排序）：")
            prio = []
            for f in rep.findings:
                if f["level"] == "error":
                    prio.append(f"  1) {f['id']}: {f['hint']}")
            for f in rep.findings:
                if f["level"] == "warn":
                    prio.append(f"  2) {f['id']}: {f['hint']}")
            for line in prior_unique(prio)[:8]:
                print(line)

    fail = counts["errors"] > 0 or (args.strict and counts["warnings"] > 0)
    return 1 if fail else 0


def prior_unique(lines: list[str]) -> list[str]:
    seen, out = set(), []
    for ln in lines:
        body = ln.split(":", 1)[-1].strip()
        if body in seen:
            continue
        seen.add(body)
        out.append(ln)
    return out


if __name__ == "__main__":
    sys.exit(main())
