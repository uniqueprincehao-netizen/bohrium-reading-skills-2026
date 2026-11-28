"""checks.py -- 译文核验引擎（确定性、可重复、无需模型）。

核对六类"翻译事故"，它们正是基础 Agent 在真实文献上最容易出错的地方：
1. 数字与单位、2. 公式与图表/公式编号、3. 文献引用、4. 术语一致性、
5. 否定与限定、6. 段落覆盖与漏译。

所有判定都给出 unit_id + 原文片段 + 译文片段，便于逐条回查与人工确认。
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
FW_DIGITS = str.maketrans("０１２３４５６７８９．，％", "0123456789.,%")

# --------------------------------------------------------------------------- #
# 数字与单位
# --------------------------------------------------------------------------- #
NUM_RE = re.compile(
    r"(?<![A-Za-z0-9_.])(?P<sign>[+\-−]?)(?P<int>\d{1,3}(?:[,，\u00a0]\d{3})+|\d+)"
    r"(?:[.．](?P<decimal>\d+))?(?:[eE](?P<exp>[+\-−]?\d+))?(?![0-9])"
)
_UNIT_ALTS = [
    "wt%", "vol%", "at%", "ppm", "ppb", "kPa", "MPa", "GPa", "hPa", "kHz", "MHz", "GHz",
    "keV", "MeV", "kDa", "rpm", "mL", "μL", "µL", "kg", "mg", "μg", "µg", "ng", "km",
    "mm", "cm", "nm", "μm", "µm", "ms", "min", "kV", "mV", "kW", "MW", "kJ", "MJ",
    "mmol", "μmol", "µmol", "mM", "μM", "µM", "nM", "mol", "eV", "Da", "bp", "kb",
    "GB", "MB", "TB", "kN", "Pa", "Hz", "dB", "ha", "yr", "m2", "m3", "cm2", "cm3",
    "mm2", "mm3", "s-1", "h-1", "%", "‰", "°C", "°F", "K", "Pa", "V", "A", "W", "J",
    "N", "h", "m", "g", "L",
]
_UNIT_ALTS = sorted(set(_UNIT_ALTS), key=len, reverse=True)
UNIT_RE = re.compile(
    r"(?<![A-Za-z0-9'])" + r"(" + "|".join(re.escape(u) for u in _UNIT_ALTS) + r")"
    + r"(?![A-Za-z0-9])"
)


def _norm_num(int_part, dec_part):
    v = int_part.replace(",", "").replace("，", "").replace("\u00a0", "").replace(" ", "")
    v = v.lstrip("0") or "0"
    if dec_part:
        d = dec_part.rstrip("0")
        return f"{v}.{d}" if d else v
    return v


def numbers(text):
    text = text.translate(FW_DIGITS)
    out = Counter()
    for m in NUM_RE.finditer(text):
        val = _norm_num(m.group("int"), m.group("decimal"))
        if m.group("sign") in ("−", "-"):
            val = "-" + val
        if m.group("exp") is not None:
            val += "e" + str(int(m.group("exp").replace("−", "-")))
        out[val] += 1
    return out


def measure_units(text):
    text = text.translate(FW_DIGITS)
    c = Counter()
    for m in UNIT_RE.finditer(text):
        u = m.group(1)
        u = u.replace("μ", "µ")
        c[u] += 1
    return c


# --------------------------------------------------------------------------- #
# 引用与编号
# --------------------------------------------------------------------------- #
BRACKET_CIT = re.compile(r"\[(\d{1,3}(?:\s*[,，–\-]\s*\d{1,3})*)\]")
AUTHOR_CIT = re.compile(
    r"\(([A-Z][A-Za-z'\-]{1,20}(?:\s+(?:et\s+al\.?|and\s+[A-Z][A-Za-z'\-]{1,20}))?,"
    r"\s*(?:19|20)\d{2}[a-z]?)\)"
)
LABEL_EN = re.compile(
    r"\b(Fig(?:ure)?s?|Tab(?:le)?s?|Eq(?:uation)?s?|Sec(?:tion)?s?|Algorithm|Appendix|"
    r"Supplementary\s+(?:Fig(?:ure)?|Table|Note|Section|Material))\s*\.?\s*"
    r"(S?\d+[A-Za-z]?(?:\.\d+)*|[IVX]{1,4})\b",
    re.I,
)
LABEL_ZH = re.compile(r"(图|表|式|节|附录|算法|补充材料)\s*[（(]?\s*(S?\d+[A-Za-z]?(?:\.\d+)*|[IVX]{1,4})")
LABEL_MAP = {
    "fig": "fig", "figure": "fig", "figs": "fig", "figures": "fig",
    "tab": "tab", "table": "tab", "tables": "tab", "tabs": "tab",
    "eq": "eq", "equation": "eq", "equations": "eq", "eqs": "eq",
    "sec": "sec", "section": "sec", "sections": "sec", "secs": "sec",
    "algorithm": "alg", "appendix": "app", "supplementary": "supp",
}
LABEL_MAP_ZH = {"图": "fig", "表": "tab", "式": "eq", "节": "sec",
                "附录": "app", "算法": "alg", "补充材料": "supp"}


def _expand_bracket(body):
    vals = []
    for part in re.split(r"[,，]", body):
        part = part.strip()
        m = re.match(r"^(\d{1,3})\s*[–\-]\s*(\d{1,3})$", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if 0 < b - a <= 40:
                vals.extend(str(i) for i in range(a, b + 1))
        elif part.isdigit():
            vals.append(str(int(part)))
    return vals


def citations(text):
    out = Counter()
    for m in BRACKET_CIT.finditer(text):
        for v in _expand_bracket(m.group(1)):
            out[f"ref:{v}"] += 1
    for m in AUTHOR_CIT.finditer(text):
        out["author:" + re.sub(r"\s+", " ", m.group(1))] += 1
    return out


def labels(text):
    out = Counter()
    for m in LABEL_EN.finditer(text):
        raw = re.sub(r"\s+", " ", m.group(1).lower())
        key = "supp" if raw.startswith("supplementary") else LABEL_MAP.get(raw, raw)
        out[f"{key}:{m.group(2).upper()}"] += 1
    for m in LABEL_ZH.finditer(text):
        key = LABEL_MAP_ZH.get(m.group(1), m.group(1))
        out[f"{key}:{m.group(2).upper()}"] += 1
    return out


EQ_NO = re.compile(r"[（(](\d{1,2}[a-z]?)[)）]\s*$")


# --------------------------------------------------------------------------- #
# 否定 / 限定 / 模糊限制
# --------------------------------------------------------------------------- #
NEG_EN = re.compile(
    r"\b(?:not|no|none|neither|nor|never|without|non|cannot|can't|fail(?:s|ed|ing)?\s+to|"
    r"unable|exclud(?:e|es|ed|ing)|except|unless|only|solely|merely|less\s+than|"
    r"fewer\s+than|below|under|absence|lack(?:s|ed|ing)?\s+of|negligible|insignificant)\b",
    re.I,
)
NEG_ZH = re.compile(r"(?:不|未|无|非|没有|无法|不能|不会|并非|尚未|缺乏|缺少|忽略|排除|除|除非|仅|只|小于|低于|少于|以下|之外|以外|微不足道)")
HEDGE_EN = re.compile(
    r"\b(?:may|might|could|possibly|probably|likely|appears?\s+to|seems?\s+to|suggest(?:s|ed|ing)?|"
    r"indicat(?:e|es|ed|ing)|tend(?:s|ed)?\s+to|is\s+expected\s+to|presumably|arguably|"
    r"approximately|about|roughly|up\s+to|at\s+least|at\s+most|in\s+principle)\b",
    re.I,
)
HEDGE_ZH = re.compile(r"(?:可能|或许|也许|大概|似乎|看来|提示|表明|倾向|预期|有望|约|大约|近似|至多|至少|原则上)")
OVERCLAIM_ZH = re.compile(r"(?:证明|证实|确定|必然|一定|完全|毫无疑问|显著优于|彻底)")


def _count(pat, text):
    return len(pat.findall(text))


# --------------------------------------------------------------------------- #
# 主核验
# --------------------------------------------------------------------------- #
def _norm_space(s):
    return re.sub(r"\s+", "", s or "")


def term_regex(term):
    t = re.escape(term.strip())
    t = t.replace(r"\ ", r"\s+")
    return re.compile(rf"(?<![A-Za-z0-9]){t}(?:s|es|ed|ing)?(?![A-Za-z0-9])", re.I)


def run(units, translations, terms, variants=None, options=None):
    """units: list[dict]；translations: dict[unit_id -> record]；terms: list[dict]。

    返回 (issues, summary)。issues 按 unit 顺序、严重度排序。
    """
    options = options or {}
    variants = variants or {}
    issues = []
    all_units = [u for u in units if not u.get("image_only")]
    in_scope = [u for u in all_units if not u.get("passthrough")]
    term_occ_total = 0
    term_occ_bad = 0
    num_total = 0
    num_missing = 0
    cit_total = 0
    cit_missing = 0
    neg_units = 0
    neg_bad = 0

    seen_translations = defaultdict(list)

    for u in in_scope:
        uid = u["unit_id"]
        src = u.get("source") or ""
        rec = translations.get(uid)
        anchor = u.get("anchor", "")
        kind = u.get("kind", "body")

        if not rec or not (rec.get("translation") or "").strip():
            issues.append(_issue(uid, anchor, "COVERAGE_MISSING", "error",
                                 "该段没有译文，段落对齐将出现空洞。",
                                 src[:180], "", "补译该段，不要用概括代替。"))
            continue

        tgt = rec["translation"]
        if u.get("passthrough"):
            continue

        # 1) 数字与单位
        if kind != "formula":
            sn, tn = numbers(src), numbers(tgt)
            for val, cnt in sn.items():
                have = tn.get(val, 0)
                if have < cnt:
                    num_total += 1
                    num_missing += 1
                    issues.append(_issue(
                        uid, anchor, "NUM_MISSING", "error",
                        f"原文数字 {val} 出现 {cnt} 次，译文中仅 {have} 次。",
                        _ctx(src, val), _ctx(tgt, val), "核对数字后原样补回（含单位）。"))
                else:
                    num_total += 1
            for val, cnt in tn.items():
                if cnt > sn.get(val, 0):
                    issues.append(_issue(
                        uid, anchor, "NUM_EXTRA", "info",
                        f"译文多出数字 {val}（原文 {sn.get(val, 0)} 次，译文 {cnt} 次）。",
                        "", _ctx(tgt, val), "确认是否为原文隐含信息；无法对应则删除。"))

            su, tu = measure_units(src), measure_units(tgt)
            for unit_sym, cnt in su.items():
                if tu.get(unit_sym, 0) < cnt:
                    issues.append(_issue(
                        uid, anchor, "UNIT_MISSING", "warn",
                        f"单位 {unit_sym} 缺失（原文 {cnt} 次，译文 {tu.get(unit_sym, 0)} 次）。",
                        _ctx(src, unit_sym), _ctx(tgt, unit_sym), "单位必须与原文一致，不做换算。"))

        # 2) 引用与图表编号
        sc, tc = citations(src), citations(tgt)
        for key, cnt in sc.items():
            cit_total += 1
            if tc.get(key, 0) < cnt:
                cit_missing += 1
                issues.append(_issue(
                    uid, anchor, "CIT_MISSING", "error",
                    f"引用标记 {key} 未在译文中保留（原文 {cnt} 次，译文 {tc.get(key, 0)} 次）。",
                    _ctx(src, key.split(":")[-1]), _ctx(tgt, key.split(":")[-1]),
                    "文献编号/作者年份必须原样保留，不得改写或省略。"))
        sl, tl = labels(src), labels(tgt)
        for key, cnt in sl.items():
            if tl.get(key, 0) < cnt:
                issues.append(_issue(
                    uid, anchor, "LABEL_MISSING", "warn",
                    f"图表/公式编号 {key} 在译文中缺失或类型不符（原文 {cnt}，译文 {tl.get(key, 0)}）。",
                    _ctx(src, key.split(":")[-1]), _ctx(tgt, key.split(":")[-1]),
                    "编号不加不减，'图/表/式'类型与原文一致。"))

        # 3) 公式
        if kind == "formula":
            if "=" in src and "=" not in tgt and "见" not in tgt:
                issues.append(_issue(uid, anchor, "FORMULA_LOST", "error",
                                     "公式主体在译文中丢失。", src[:160], tgt[:160],
                                     "公式原样保留；无法解析时标注『公式见图/式(n)，未解析』。"))
            m = EQ_NO.search(src.strip())
            if m and f"({m.group(1)})" not in tgt and f"（{m.group(1)}）" not in tgt:
                issues.append(_issue(uid, anchor, "EQNO_MISSING", "error",
                                     f"公式编号 ({m.group(1)}) 未保留。", src[-60:], tgt[-60:],
                                     "公式编号必须与原文一致。"))

        # 4) 术语
        for term in terms:
            if term.get("status") not in ("locked", "seed-locked"):
                continue
            pat = term.get("_regex") or term_regex(term["source"])
            hits = len(pat.findall(src))
            if not hits:
                continue
            term_occ_total += hits
            target = _norm_space(term["target"])
            abbr = (term.get("abbr") or "").strip()
            ok = target and target in _norm_space(tgt)
            if not ok and abbr and re.search(rf"(?<![A-Za-z]){re.escape(abbr)}(?![A-Za-z])", tgt):
                ok = True
            if not ok:
                term_occ_bad += hits
                issues.append(_issue(
                    uid, anchor, "TERM_MISSING", "error",
                    f"锁定术语「{term['source']}」应统一译为「{term['target']}」，本段未出现。",
                    _ctx(src, term["source"]), tgt[:160],
                    "按术语表回填；确需改译时先改术语表并记录变更。"))
            for var in variants.get(term["source"], []):
                if var and var != term["target"] and var in tgt:
                    issues.append(_issue(
                        uid, anchor, "TERM_VARIANT", "warn",
                        f"术语「{term['source']}」出现异译「{var}」，与锁定译名「{term['target']}」冲突。",
                        _ctx(src, term["source"]), _ctx(tgt, var),
                        "统一为锁定译名（可用 fix --apply 批量回填并留痕）。"))

        # 5) 否定与限定、模糊限制
        s_neg, t_neg = _count(NEG_EN, src), _count(NEG_ZH, tgt)
        if s_neg and not t_neg:
            neg_units += 1
            neg_bad += 1
            issues.append(_issue(uid, anchor, "NEG_MISSING", "error",
                                 f"原文含 {s_neg} 处否定/限定，译文未见对应表达，疑似正反说反。",
                                 _ctx_neg(src), tgt[:160], "逐句核对否定与限定范围后重译。"))
        elif s_neg and t_neg and abs(s_neg - t_neg) > max(1, s_neg):
            neg_units += 1
            neg_bad += 1
            issues.append(_issue(uid, anchor, "NEG_COUNT", "warn",
                                 f"否定/限定数量差异较大（原文 {s_neg}，译文 {t_neg}）。",
                                 _ctx_neg(src), tgt[:160], "确认是否合并或新增了否定。"))
        elif s_neg:
            neg_units += 1

        if _count(HEDGE_EN, src) and not _count(HEDGE_ZH, tgt):
            bad = OVERCLAIM_ZH.findall(tgt)
            if bad:
                issues.append(_issue(uid, anchor, "HEDGE_OVERCLAIM", "warn",
                                     f"原文为或然表述，译文用了确定性措辞：{'、'.join(sorted(set(bad))[:4])}。",
                                     _ctx_hedge(src), tgt[:160], "保留 may/suggest 的或然语气，勿升级为结论。"))
            elif re.search(r"\b(?:may|might|possibly|probably)\b", src, re.I):
                issues.append(_issue(uid, anchor, "HEDGE_REVIEW", "warn",
                                     "原文含推测性措辞，译文未匹配到常用限定词。",
                                     _ctx_hedge(src), tgt[:160], "逐句核对推测语气及其作用范围。"))

        # 6) 覆盖与长度
        en_words = len(re.findall(r"[A-Za-z][A-Za-z'\-]{1,}", src))
        zh_chars = len(CJK_RE.findall(tgt))
        symbols = sum(1 for ch in src if not ch.isalnum() and not ch.isspace())
        symbol_ratio = symbols / max(1, len(src))
        length_comparable = (kind not in ("heading", "caption", "formula", "table", "table_like")
                             and symbol_ratio < 0.08)
        if length_comparable and en_words >= 12 and zh_chars:
            ratio = zh_chars / en_words
            if ratio < 0.85:
                issues.append(_issue(uid, anchor, "LEN_SHORT", "warn",
                                     f"译文偏短（{zh_chars} 汉字 / {en_words} 英文词，比值 {ratio:.2f}），疑似漏译或概括。",
                                     src[:160], tgt[:160], "逐句对照补全信息点，不要概括。"))
            elif ratio > 3.2:
                issues.append(_issue(uid, anchor, "LEN_LONG", "warn",
                                     f"译文偏长（比值 {ratio:.2f}），可能存在解释性扩写。",
                                     src[:160], tgt[:200], "删去原文没有的判断与修饰。"))
        elif length_comparable and en_words >= 8 and zh_chars < max(4, 0.15 * en_words):
            issues.append(_issue(uid, anchor, "UNTRANSLATED", "error",
                                 "该段几乎未翻译。", src[:160], tgt[:80], "补译。"))

        if "⟦" in tgt:
            issues.append(_issue(uid, anchor, "PLACEHOLDER", "warn",
                                 "译文含不确定标记 ⟦…⟧，需人工确认。",
                                 "", _ctx(tgt, "⟦") or tgt[:120], "人工核对原件后替换标记。"))

        if len(tgt) > 24:
            seen_translations[tgt.strip()].append(uid)

    for tgt, uids in seen_translations.items():
        if len(uids) > 1:
            issues.append(_issue(uids[1], "", "DUPLICATE", "warn",
                                 f"与 {uids[0]} 译文完全相同，疑似复制粘贴。",
                                 "", tgt[:120], "逐段重译，保持段落一一对应。"))

    # 覆盖统计
    translated = [u for u in in_scope if (translations.get(u["unit_id"]) or {}).get("translation")]
    summary = {
        "units_total": len(in_scope),
        "units_translated": len(translated),
        "coverage": round(len(translated) / max(1, len(in_scope)), 4),
        "kinds": dict(Counter(u.get("kind", "body") for u in all_units)),
        "passthrough_units": len(all_units) - len(in_scope),
        "term_occurrences": term_occ_total,
        "term_violations": term_occ_bad,
        "term_consistency": round(1 - term_occ_bad / term_occ_total, 4) if term_occ_total else None,
        "numbers_checked": num_total,
        "numbers_missing": num_missing,
        "number_fidelity": round(1 - num_missing / num_total, 4) if num_total else None,
        "citations_checked": cit_total,
        "citations_missing": cit_missing,
        "citation_fidelity": round(1 - cit_missing / cit_total, 4) if cit_total else None,
        "negation_units": neg_units,
        "negation_issues": neg_bad,
        "negation_ok": round(1 - neg_bad / neg_units, 4) if neg_units else None,
        "issues_by_severity": dict(Counter(i["severity"] for i in issues)),
        "issues_by_code": dict(Counter(i["code"] for i in issues)),
    }
    summary["needs_human"] = [i for i in issues if i["severity"] in ("error", "warn")][:200]
    summary["auto_fixable"] = [i for i in issues if i["code"] == "TERM_VARIANT"]
    order = {"error": 0, "warn": 1, "info": 2}
    issues.sort(key=lambda i: (order.get(i["severity"], 3), i["unit_id"]))
    return issues, summary


def _issue(unit_id, anchor, code, severity, detail, source, translation, suggestion):
    return {"unit_id": unit_id, "anchor": anchor, "code": code, "severity": severity,
            "detail": detail, "source": source, "translation": translation,
            "suggestion": suggestion}


def _ctx(text, needle, width=60):
    if not needle:
        return ""
    i = text.find(needle)
    if i < 0:
        i = text.lower().find(needle.lower())
    if i < 0:
        return text[:width]
    return text[max(0, i - width // 2): i + len(needle) + width // 2].strip()


def _ctx_neg(text):
    m = NEG_EN.search(text)
    if not m:
        return text[:80]
    return text[max(0, m.start() - 30): m.end() + 40].strip()


def _ctx_hedge(text):
    m = HEDGE_EN.search(text)
    if not m:
        return text[:80]
    return text[max(0, m.start() - 30): m.end() + 40].strip()


# --------------------------------------------------------------------------- #
# 术语回填（确定性替换 + 变更留痕）
# --------------------------------------------------------------------------- #
def backfill(translations, terms, variants, apply=False, extra_map=None):
    """把已锁定的异译替换为规范译名；默认只做 dry-run，返回变更清单。"""
    canon = {}
    for t in terms:
        if t.get("status") not in ("locked", "seed-locked"):
            continue
        for var in variants.get(t["source"], []):
            if var and var != t["target"]:
                canon[var] = t["target"]
    for old, new in (extra_map or {}).items():
        if old and new and old != new:
            canon[old] = new

    changes = []
    for uid, rec in translations.items():
        tgt = rec.get("translation") or ""
        if not tgt:
            continue
        new = tgt
        for old, target in sorted(canon.items(), key=lambda kv: -len(kv[0])):
            if old in new:
                cnt = new.count(old)
                new = new.replace(old, target)
                changes.append({"unit_id": uid, "from": old, "to": target,
                                "count": cnt, "step": "backfill"})
        if new != tgt:
            rec["before_backfill"] = tgt
            rec["translation"] = new
            rec["backfilled"] = True
    return changes, apply
