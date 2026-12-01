"""np_validate: whole-set quality gates over bound claims.

Each gate is a rule with a written basis, so a rejected claim can be argued
with. Nothing here rewrites the reader's claim: problems are reported, and the
report is what a reviewer checks against the page.
"""

from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import np_common as C
import np_candidates as CAND

# Scope markers come in two kinds. Population/setting markers change the truth
# conditions and are worth a warning; object-partition markers ("in the
# provenance graph") label which sub-object was counted and are informational.
POP_SCOPE_PAT = re.compile(
    r"\b(?:in|for|among|within|across)\s+"
    r"(mice|rats|humans?|patients|adults?|children|males?|females?|cells?|"
    r"cell lines?|in vitro|in vivo|animals?|samples?|trials?|cohorts?|"
    r"n\s*=\s*\d+)", re.I)
PART_SCOPE_PAT = re.compile(
    r"\b(?:in|of)\s+(the\s+)?([\w:-]+(?:\s+[\w:-]+)?)\s+"
    r"(graphs?|positions?|part|section)\b", re.I)
HEDGE_FACTOR = 0.08
SPLIT_CUE = re.compile(r";|,\s+(?:and|whereas|but|while)\s+", re.I)
PROV_REQUIRED = ["title", "year", "filename", "sha256"]


def sem_key(c):
    return (C.canon_key(c.get("subject") or ""), c.get("relation"),
            C.canon_key(c.get("object") or ""), tuple(sorted(C.canon_key(x) for x in c.get("conditions") or [])))


def claim_scope_markers(text):
    return ([m.group(0).lower() for m in POP_SCOPE_PAT.finditer(text or "")],
            [m.group(0).lower() for m in PART_SCOPE_PAT.finditer(text or "")])


def too_broad(c):
    """A claim is too broad when it carries more than one independently
    falsifiable predicate, i.e. its text still contains coordination."""
    text = c.get("claim_text") or ""
    qs = c.get("quantities") or []
    units = {str(q.get("unit")) for q in qs if q.get("unit")}
    reasons = []
    if SPLIT_CUE.search(text):
        reasons.append("coordinated clauses in claim text")
    cues = CAND.find_cues(text, _cue_rows())
    preds = {h["relation"] for h in cues if h["family"] not in {"quantitative"}}
    if len(preds) > 1:
        reasons.append(f"multiple predicates: {sorted(preds)}")
    if len(units) > 1:
        reasons.append(f"multiple units: {sorted(units)}")
    if len(text.split()) > 45:
        reasons.append(f"{len(text.split())} words")
    return reasons


_ROWS = None


def _cue_rows():
    global _ROWS
    if _ROWS is None:
        lex = C.load_lexicon(os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "vocab", "relations.yaml"))
        _ROWS = CAND.cue_table(lex)
    return _ROWS


def validate(paper, claims):
    issues = [{**issue, "claim_id": c["claim_id"]} for c in claims
              for issue in c.get("issues", [])]
    for c in claims:
        cid = c["claim_id"]
        ev = c.get("evidence") or []
        if not ev:
            issues.append({"claim_id": cid, "code": "EVIDENCE_INSUFFICIENT",
                           "severity": "error",
                           "message": "no verified evidence span for this claim",
                           "basis": {"binding_status": c.get("binding_status")},
                           "suggested_fix": "quote the supporting sentence verbatim "
                                            "or mark the claim unsupported"})
            continue
        best = max(ev, key=lambda e: e.get("support_score", 0))
        span = best["quote"]
        # 1. too broad
        reasons = too_broad(c)
        if reasons:
            issues.append({"claim_id": cid, "code": "CLAIM_TOO_BROAD",
                           "severity": "error",
                           "message": "claim carries more than one assertion",
                           "basis": {"reasons": reasons},
                           "suggested_fix": "split into atomic claims, one predicate each"})
        # 2. scope / condition preservation
        for cond in c.get("conditions") or []:
            toks = [t for t in C.content_tokens(cond)]
            span_toks = set(C.tokens(span))
            miss = [t for t in toks if not C.has_token(t, span_toks)]
            numeric_miss = [t for t in miss if t.isdigit()]
            if numeric_miss or len(miss) > max(1, len(toks) // 3):
                issues.append({"claim_id": cid, "code": "CONDITION_NOT_IN_EVIDENCE",
                               "severity": "warn",
                               "message": f"condition '{cond}' is not stated in the span",
                               "basis": {"missing_tokens": miss,
                                         "anchor": best["locator"]["anchor"]},
                               "suggested_fix": "cite the span that states the condition, "
                                                "or drop the condition from the claim"})
        claim_ctx = (c.get("claim_text", "") + " " +
                     " ".join(c.get("conditions") or []))
        cl_tokens = C.token_set(claim_ctx)
        ev_pop, ev_part = claim_scope_markers(span)
        lost_pop = [m for m in ev_pop if m not in claim_ctx.lower()
                    and not all(t in cl_tokens for t in C.tokens(m)[1:])]
        if lost_pop:
            issues.append({"claim_id": cid, "code": "SCOPE_LOST", "severity": "warn",
                           "message": "evidence restricts the finding to a population or "
                                      "setting that the claim does not mention",
                           "basis": {"markers_in_evidence": lost_pop,
                                     "anchor": best["locator"]["anchor"]},
                           "suggested_fix": "copy the restriction into conditions[]"})
        named = [m for m in ev_part
                 if all(C.has_token(t, cl_tokens) for t in C.tokens(m)[-2:])]
        if ev_part and not named and len(ev_part) >= 2:
            issues.append({"claim_id": cid, "code": "SCOPE_PARTITION_UNSTATED",
                           "severity": "info",
                           "message": "the span splits its numbers across named parts "
                                      "(graphs/positions) and the claim names none",
                           "basis": {"markers_in_evidence": ev_part,
                                     "anchor": best["locator"]["anchor"]},
                           "suggested_fix": "name the graph/position in the claim object "
                                            "if the number is specific to it"})
        # 3. subject confusion
        subj_toks = set(C.content_tokens(c.get("subject") or ""))
        span_toks = C.token_set(span)
        if subj_toks:
            hit = len([t for t in subj_toks
                       if t in span_toks or C.has_token(t, span_toks)]) / len(subj_toks)
            if hit < 0.5:
                issues.append({"claim_id": cid, "code": "SUBJECT_CONFUSION",
                               "severity": "warn",
                               "message": "the claim's subject is not the subject of the "
                                          "evidence sentence",
                               "basis": {"subject_token_overlap": round(hit, 2),
                                         "anchor": best["locator"]["anchor"]},
                               "suggested_fix": "restate the subject as the span states it, "
                                                "or bind a span where this subject acts"})
        # 4. low support
        if best.get("support_score", 0) < 0.55 or best.get("support") == "insufficient":
            issues.append({"claim_id": cid, "code": "EVIDENCE_INSUFFICIENT",
                           "severity": "warn",
                           "message": "evidence span only weakly supports the claim",
                           "basis": {"support_score": best.get("support_score"),
                                     "anchor": best["locator"]["anchor"]}})
        # 5. inference disclosed?
        if best.get("evidence_type") == "background" and c.get("asserts_own_result"):
            issues.append({"claim_id": cid, "code": "OWN_RESULT_FROM_BACKGROUND",
                           "severity": "warn",
                           "message": "claim is presented as this paper's result but the "
                                      "evidence is background text",
                           "basis": {"anchor": best["locator"]["anchor"]}})
    # 6. provenance completeness
    for f in PROV_REQUIRED:
        if not paper.get(f):
            issues.append({"claim_id": None, "code": "PROVENANCE_INCOMPLETE",
                           "severity": "warn",
                           "message": f"source field '{f}' is missing or null",
                           "basis": {"field": f, "value": paper.get(f)},
                           "suggested_fix": "fill from the PDF front matter or the "
                                            "case.json metadata"})
    # 7. duplicates
    seen = {}
    for c in claims:
        k = full_key(c)
        if k in seen:
            issues.append({"claim_id": c["claim_id"], "code": "DUPLICATE_CLAIM",
                           "severity": "warn",
                           "message": f"duplicates {seen[k]}",
                           "basis": {"same_canonical_text": k[:120]},
                           "suggested_fix": "drop or merge the duplicate"})
        else:
            seen[k] = c["claim_id"]
    # 8. conflicts on the same subject-relation-object
    buckets = {}
    for c in claims:
        buckets.setdefault(sem_key(c), []).append(c)
    conflicts = []
    for k, group in buckets.items():
        if len(group) < 2:
            continue
        pols = {c.get("polarity", "positive") for c in group}
        vals = {tuple(sorted(str(q.get("value")) for q in (c.get("quantities") or [])))
                for c in group}
        if len(pols) > 1 or len(vals) > 1:
            conflicts.append({"key": list(k), "claims": [c["claim_id"] for c in group],
                              "polarities": sorted(pols),
                              "value_sets": [list(v) for v in vals]})
            issues.append({"claim_id": group[0]["claim_id"], "code": "CLAIM_CONFLICT",
                           "severity": "warn",
                           "message": "same subject/relation/object asserted with "
                                      "different polarity or value",
                           "basis": {"group": [c["claim_id"] for c in group],
                                     "polarities": sorted(pols)},
                           "suggested_fix": "keep both with distinct conditions, or "
                                            "resolve against the source"})
    # 9. confidence
    blocked_ids = {issue.get("claim_id") for issue in issues if issue["severity"] == "error"}
    for c in claims:
        ev = c.get("evidence") or []
        best = max(ev, key=lambda e: e.get("support_score", 0)) if ev else None
        hedged = any(re.search(r"\b" + re.escape(h) + r"\b", best["quote"], re.I)
                     for h in _hedges()) if best else False
        score = (best or {}).get("support_score", 0) - (HEDGE_FACTOR if hedged else 0)
        if c["claim_id"] in blocked_ids:
            score = min(score, 0.49)
        level = "high" if score >= 0.8 else ("medium" if score >= 0.6 else "low")
        c["confidence"] = {
            "level": level,
            "score": round(max(0.0, score), 3),
            "basis": (f"verbatim match={best['match']}, support={best['support_score']}, "
                      f"anchors={best['checks']['anchor_coverage']}, "
                      f"evidence_type={best['evidence_type']}"
                      + (", hedge words in span" if hedged else "")) if best else
                     "no evidence span",
        }
    return issues, conflicts


_H = None


def _hedges():
    global _H
    if _H is None:
        lex = C.load_lexicon(os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "vocab", "relations.yaml"))
        _H = [str(h).lower() for h in (lex.get("hedges") or []) if isinstance(h, str)]
    return _H


def full_key(claim):
    """Keep assertions with different entity roles or measured quantities separate."""
    def normalize(text):
        return " ".join(C.normalize_text(text or "").casefold().split())

    quantities = tuple(sorted((str(q.get("comparator") or "="), str(q.get("value")),
                               str(q.get("unit") or "")) for q in claim.get("quantities") or []))
    return (normalize(claim.get("claim_text")),
            claim.get("relation"), normalize(claim.get("subject")), normalize(claim.get("object")),
            tuple(sorted(normalize(c) for c in claim.get("conditions") or [])),
            claim.get("polarity", "positive"),
            claim.get("claim_type"), claim.get("asserts_own_result", True), quantities)


def dedupe(claims):
    groups = {}
    for claim in claims:
        key = full_key(claim)
        groups.setdefault(key if key[0] else (claim["claim_id"],), []).append(claim)
    kept, dropped = [], []
    for group in groups.values():
        winner = max(group, key=lambda row: (
            any(e.get("support") == "supports" for e in row.get("evidence", []))
            and not any(i.get("severity") == "error" for i in row.get("issues", [])),
            max((e.get("support_score", 0) for e in row.get("evidence", [])), default=0)))
        winner = dict(winner, evidence=list(winner.get("evidence") or []))
        spans = {(e["locator"]["page"], e["locator"]["char_start"], e["locator"]["char_end"])
                 for e in winner["evidence"]}
        for row in group:
            if row["claim_id"] == winner["claim_id"]:
                continue
            added = 0
            if not any(i.get("severity") == "error" for i in row.get("issues", [])):
                for evidence in row.get("evidence", []):
                    loc = evidence["locator"]
                    key = (loc["page"], loc["char_start"], loc["char_end"])
                    if evidence.get("support") == "supports" and key not in spans:
                        spans.add(key)
                        added += 1
                        winner["evidence"].append(dict(evidence, evidence_id=f"{winner['claim_id']}-merged-{len(spans)}"))
            dropped.append({"claim_id": row["claim_id"], "kept": winner["claim_id"],
                            "reason": "same assertion, roles, polarity, conditions and quantities",
                            "evidence_added": added, "original_issues": row.get("issues", [])})
        kept.append(winner)
    return kept, dropped


def summarize(claims, issues):
    by_code = {}
    for i in issues:
        by_code[i["code"]] = by_code.get(i["code"], 0) + 1
    levels = {}
    for c in claims:
        lv = (c.get("confidence") or {}).get("level", "unset")
        levels[lv] = levels.get(lv, 0) + 1
    return {
        "claims": len(claims),
        "with_verified_evidence": sum(1 for c in claims if c.get("evidence")),
        "issues_by_code": dict(sorted(by_code.items())),
        "errors": sum(1 for i in issues if i["severity"] == "error"),
        "warnings": sum(1 for i in issues if i["severity"] == "warn"),
        "info": sum(1 for i in issues if i["severity"] == "info"),
        "confidence_levels": levels,
        "mean_support": round(
            sum(max([e.get("support_score", 0)
                     for e in (c.get("evidence") or [])] or [0])
                for c in claims) / max(1, len(claims)), 3),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="Quality gates over bound claims")
    ap.add_argument("--bound", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--issues", default=None)
    args = ap.parse_args(argv)

    data = C.load_json(args.bound)
    paper = data.get("paper") or {}
    claims = data.get("claims") or []
    claims, dropped = dedupe(claims)
    issues, conflicts = validate(paper, claims)
    for d in dropped:
        issues.append({"claim_id": d["claim_id"], "code": "DUPLICATE_CLAIM",
                       "severity": "warn",
                       "message": f"Merged repeated assertion into {d['kept']}",
                       "basis": d,
                       "suggested_fix": "keep one claim and merge any extra evidence"})
    data["claims"] = claims
    data["validation"] = {"issues": issues, "conflicts": conflicts,
                          "dropped_duplicates": dropped,
                          "summary": summarize(claims, issues)}
    C.save_json(args.out, data)
    if args.issues:
        C.save_json(args.issues, {"issues": issues, "conflicts": conflicts,
                                  "summary": data["validation"]["summary"]})
    s = data["validation"]["summary"]
    print(f"[np_validate] claims={s['claims']} errors={s['errors']} "
          f"warnings={s['warnings']} mean_support={s['mean_support']} "
          f"dropped_dupes={len(dropped)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
