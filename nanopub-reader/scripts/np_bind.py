"""np_bind: attach every claim to the minimal span of source text that
supports it, and refuse to pretend when it cannot.

The reader supplies a claim and (optionally) a candidate quote. This script
locates the quote in the canonical page text, computes the locator itself,
measures anchor coverage, checks the relation strength against the cue that is
actually present, checks polarity and numbers, and scores support. A quote that
cannot be found becomes an issue -- never a silently accepted citation.
"""

from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import np_common as C
import np_candidates as CAND

SECTION_EVIDENCE_TYPE = {
    "figure": "figure_table", "table": "figure_table",
    "abstract": "direct", "results": "direct", "discussion": "direct",
    "conclusion": "direct", "methods": "direct",
    "introduction": "background", "related_work": "background",
    "front": "background", "references": "background",
}
OWN_RESULT_SECTIONS = {"abstract", "results", "discussion", "conclusion"}


def lex_data(vocab_path):
    lex = C.load_lexicon(vocab_path)
    rows = CAND.cue_table(lex)
    fam = {k: v for k, v in (lex.get("family_strength") or {}).items()}
    axis = set(lex.get("strength_axis") or [])
    negs = [str(n).lower() for n in (lex.get("negations") or []) if isinstance(n, str)]
    return rows, fam, axis, negs


def page_index(doc):
    return {p["page"]: p for p in doc["pages"]}


def sentences_on(doc, page, start, end):
    return [s for s in doc["sentences"]
            if s["page"] == page and s["char_end"] > start and s["char_start"] < end]


def locate(doc, pages, quote, hint=None):
    if isinstance(hint, str) and hint.isdigit():
        hint = int(hint)
    if hint is not None and (type(hint) is not int or hint not in pages):
        return {"found": False, "match": "wrong_page", "coverage": 0}
    matches = []
    best = None
    for pno in ([hint] if hint is not None else pages):
        page = pages[pno]
        res = C.find_quote(page["text"], quote)
        if res.get("found"):
            matches.append({**res, "page": pno})
            if res["match"] == "exact":
                if page["text"].find(C.normalize_text(quote).strip(), res["start"] + 1) >= 0:
                    return {"found": False, "match": "ambiguous", "coverage": 0}
        elif res.get("match") == "partial" and (best is None or res["coverage"] > best["coverage"]):
            best = {**res, "page": pno}
    if len(matches) > 1:
        return {"found": False, "match": "ambiguous", "coverage": 0}
    return matches[0] if matches else best or {"found": False, "match": "none", "coverage": 0}


def anchor_tokens(claim):
    parts = [claim.get("subject") or "", claim.get("object") or ""]
    toks = []
    for p in parts:
        toks.extend(C.content_tokens(p))
    return list(dict.fromkeys(toks))


def coverage(anchors, span):
    """Anchor coverage with line-break hyphenation folded away, so 'cre-ative'
    in the PDF still counts as the claim's 'creative'."""
    if not anchors:
        return 1.0, []
    span_toks = C.token_set(span)
    hit = [a for a in anchors
           if a in span_toks or any(a in t for t in span_toks)
           or C.has_token(a, span_toks)]
    missing = [a for a in anchors if a not in hit]
    return len(hit) / len(anchors), missing


def best_sentence(doc, page, start, end, anchors):
    cands = sentences_on(doc, page, start, end)
    if not cands:
        return None
    scored = []
    for s in cands:
        cov, missing = coverage(anchors, s["text"])
        scored.append((cov, -len(missing), -len(s["text"]), s))
    return max(scored, key=lambda row: row[:3])[3]


def relation_check(claim, span, cue_rows, fam_strength, axis):
    declared = claim.get("relation") or ""
    hits = CAND.find_cues(span, cue_rows)
    declared_fam = ""
    for r in cue_rows:
        if r["relation"] == declared:
            declared_fam = r["family"]
            break
    families = {h["family"] for h in hits}
    out = {"declared": declared, "declared_family": declared_fam,
           "cues_found": [{"relation": h["relation"], "cue": h["cue"],
                           "family": h["family"]} for h in hits],
           "declared_strength": fam_strength.get(declared_fam, 0),
           "max_cue_strength": max([fam_strength.get(f, 0) for f in families],
                                   default=0)}
    on_axis = declared_fam in axis
    axis_cues = [fam_strength.get(f, 0) for f in families if f in axis]
    out["on_strength_axis"] = on_axis
    out["upgraded"] = bool(on_axis and axis_cues
                           and out["declared_strength"] > max(axis_cues))
    out["cue_supports_declared"] = any(h["relation"] == declared for h in hits)
    return out


def polarity_check(claim, span, negs):
    claim_neg = (claim.get("polarity") or "positive") == "negative"
    span_neg = any(re.search(rf"\b{re.escape(n)}\b", span, re.I) for n in negs)
    if claim.get("relation") == "NO_DIFFERENCE":
        span_neg = span_neg or bool(re.search(r"\b(no|not|without)\b", span, re.I))
    return {"claim_negative": claim_neg, "evidence_negative": span_neg,
            "consistent": claim_neg == span_neg}


def quantity_check(claim, span):
    qs = list(claim.get("quantities") or [])
    for field in ("claim_text", "subject", "object", "conditions"):
        value = claim.get(field) or ""
        text = " ".join(value) if isinstance(value, list) else value
        for match in re.finditer(r"(?<![\w.])([<>≤≥=]?\s*[+-]?\d+(?:\.\d+)?)(?![\w]|\.\d|\s*%)", text):
            token = match.group(1).strip()
            comparator = token[0] if token[0] in "<>≤≥=" else "="
            number = token.removeprefix(comparator).strip()
            if not any(str(q.get("value")) == number for q in qs):
                qs.append({"value": number, "comparator": comparator})
        for match in re.finditer(r"(?<![\w.])([+-]?\d+(?:\.\d+)?)\s*%", text):
            if not any(str(q.get("value")) == match.group(1) and q.get("unit") == "%" for q in qs):
                qs.append({"value": match.group(1), "unit": "%"})
    if not qs:
        return {"checked": 0, "missing": [], "ok": True}
    missing = []
    text = C.normalize_text(span)
    for q in qs:
        raw = q.get("value")
        raw = str(raw if raw is not None else q.get("raw", "")).strip()
        if not raw:
            missing.append(q)
            continue
        token = re.escape(raw)
        if re.fullmatch(r"[+-]?\d+(?:\.0+)?", raw):
            integer = int(raw.split(".")[0])
            token = re.escape(str(integer)) + r"(?:\.0+)?"
            names = [word for word, value in C.NUM_WORDS.items() if value == integer]
            if names:
                token = "(?:" + "|".join([token, *names]) + ")"
        unit = str(q.get("unit") or "").strip()
        comparator = str(q.get("comparator") or "=").strip()
        comp = {"<=": r"(?:<=|≤)", ">=": r"(?:>=|≥)", "=": ""}.get(
            comparator, re.escape(comparator))
        # A match cannot start inside a signed number, inequality or decimal.
        pattern = rf"(?<![\w.,+\-<>=≤≥]){comp}\s*{token}(?!\d|\.\d)"
        if unit:
            units = r"(?:%|percent\b|per cent\b)" if unit.lower() in {"%", "percent", "per cent"} else re.escape(unit)
            pattern += rf"\s*{units}(?![\w/])"
        else:
            pattern += r"(?![\w])"
        matches = re.finditer(pattern, text)
        if not any(comp or not re.search(r"[<>≤≥]\s*$", text[:m.start()]) for m in matches):
            missing.append(q)
    return {"checked": len(qs), "missing": missing, "ok": not missing}


def support_score(cov, rel, pol, qty, etype, match):
    """Weighted mean over the checks that *apply* to this claim, so a claim with
    no number is not penalised against one that has one."""
    if rel["cue_supports_declared"]:
        rel_s = 1.0
    elif rel["cues_found"]:
        rel_s = 0.7
    elif rel["declared_family"] in {"quantitative", "structural", "methodological"}:
        rel_s = 0.7
    else:
        rel_s = 0.3
    parts = [(0.40, cov), (0.25, rel_s), (0.15, 1.0 if pol["consistent"] else 0.0)]
    if qty["checked"]:
        parts.append((0.15, 1.0 if qty["ok"] else 0.0))
    parts.append((0.10, 1.0 if etype == "direct" else 0.5))
    num = sum(w * v for w, v in parts)
    den = sum(w for w, _ in parts)
    s = num / den
    if match == "squeezed":
        s -= 0.02
    return round(max(0.0, min(1.0, s)), 3)


def classify(score, rel, pol, qty):
    if not pol["consistent"] or not qty["ok"]:
        return "contradicts"
    if rel["upgraded"]:
        return "partially_supports"
    if score >= 0.80:
        return "supports"
    if score >= 0.55:
        return "partially_supports"
    return "insufficient"


def bind_claim(doc, pages, claim, cue_rows, fam_strength, axis, negs, idx):
    cid = claim.get("claim_id") or f"c{idx:03d}"
    text = (claim.get("claim_text") or "").strip()
    anchors = anchor_tokens(claim)
    evidence_out, issues = [], []
    quotes = claim.get("evidence") or []
    if not all(isinstance(claim.get(field), str) and claim[field].strip()
               for field in ("claim_text", "subject", "relation", "object")):
        issues.append({"code": "INCOMPLETE_ASSERTION", "severity": "error",
                       "message": "claim_text, subject, relation and object are required"})
    if not quotes:
        issues.append({"code": "EVIDENCE_MISSING", "severity": "error",
                       "message": "claim has no evidence entry",
                       "basis": "claims[].evidence empty"})
    for qi, ev in enumerate(quotes):
        quote = ev.get("quote") if isinstance(ev, dict) else str(ev)
        hint = ev.get("page_hint") if isinstance(ev, dict) else None
        if not quote:
            continue
        anchor = ev.get("anchor") if isinstance(ev, dict) else None
        if anchor:
            match = re.fullmatch(r"p(\d+):c(\d+)-(\d+)", str(anchor))
            if match:
                pno, start, end = map(int, match.groups())
                offset_text = pages.get(pno, {}).get("text", "")
                if 0 <= start < end <= len(offset_text) and offset_text[start:end] == C.normalize_text(quote).strip():
                    loc = {"found": True, "match": "exact", "page": pno, "start": start, "end": end}
                else:
                    loc = {"found": False, "match": "anchor_mismatch"}
            else:
                loc = {"found": False, "match": "invalid_anchor"}
        else:
            loc = locate(doc, pages, quote, hint)
        if not loc.get("found"):
            partial = loc.get("match") == "partial"
            issues.append({
                "code": "EVIDENCE_NOT_FOUND" if not partial else "EVIDENCE_PARTIAL_MATCH",
                "severity": "error",
                "message": (f"could not uniquely verify the quote ({loc.get('match')})"
                            if not partial else
                            f"only {loc.get('coverage', 0):.0%} of the quote matches the source"),
                "basis": {"quote": quote[:200], "match": loc.get("match"),
                          "coverage": loc.get("coverage"),
                          "candidate_span": _peek(doc, pages, loc)},
                "suggested_fix": "copy the sentence verbatim from doc.json, or mark the "
                                 "claim as unsupported"})
            continue
        pno = loc["page"]
        page = pages[pno]
        start, end = loc["start"], loc["end"]
        verbatim = page["text"][start:end]
        sents = sentences_on(doc, pno, start, end)
        section = sents[0]["section"] if sents else "body"
        cov, missing = coverage(anchors, verbatim)
        rel = relation_check(claim, verbatim, cue_rows, fam_strength, axis)
        pol = polarity_check(claim, verbatim, negs)
        qty = quantity_check(claim, verbatim)
        etype = SECTION_EVIDENCE_TYPE.get(section, "direct")
        sc = support_score(cov, rel, pol, qty, etype, loc["match"])
        # minimality: is one sentence enough?
        bs = best_sentence(doc, pno, start, end, anchors)
        minimal = None
        n_sent = len(sents)
        if n_sent > 1 and bs is not None:
            bcov, _ = coverage(anchors, bs["text"])
            short = bs["text"]
            short_rel = relation_check(claim, short, cue_rows, fam_strength, axis)
            short_pol = polarity_check(claim, short, negs)
            short_qty = quantity_check(claim, short)
            short_tokens = C.token_set(short)
            conditions_preserved = all(C.has_token(token, short_tokens)
                                       for condition in (claim.get("conditions") or [])
                                       for token in C.content_tokens(condition))
            if (bcov >= max(0.9, cov) and short_pol["consistent"] and short_qty["ok"]
                    and not short_rel["upgraded"] and conditions_preserved
                    and (not rel["cue_supports_declared"] or short_rel["cue_supports_declared"])):
                minimal = {"quote": bs["text"], "sid": bs["sid"],
                           "anchor": f"p{pno}:c{bs['char_start']}-{bs['char_end']}"}
                issues.append({
                    "code": "EVIDENCE_NOT_MINIMAL", "severity": "info",
                    "message": f"quote spans {n_sent} sentences; one sentence already "
                               f"covers {bcov:.0%} of the claim anchors",
                    "basis": {"minimal_quote": bs["text"][:300],
                              "anchor": minimal["anchor"]},
                    "suggested_fix": "replace the quote with the minimal span"})
        bbox = _bbox(page, start, end)
        evidence_out.append({
            "evidence_id": f"{cid}-e{qi + 1}",
            "quote": verbatim,
            "locator": {"page": pno, "char_start": start, "char_end": end,
                        "anchor": f"p{pno}:c{start}-{end}",
                        "block_id": sents[0]["block_id"] if sents else None,
                        "sentence_ids": [s["sid"] for s in sents],
                        "section": section, "bbox": bbox,
                        "object_id": next((b.get("object_id") for b in page["blocks"]
                                           if b["char_start"] <= start < b["char_end"]), None)},
            "match": loc["match"],
            "evidence_type": etype,
            "support": classify(sc, rel, pol, qty),
            "support_score": sc,
            "checks": {"anchor_coverage": round(cov, 3), "anchors_missing": missing,
                       "relation": rel, "polarity": pol,
                       "quantities": qty,
                       "sentences_spanned": n_sent},
            "minimal_span": minimal,
            "provenance_note": f"verbatim slice of {doc['source']['filename']} "
                               f"p{pno} [{start},{end})",
        })
        if cov < 0.6:
            issues.append({"code": "EVIDENCE_ANCHOR_MISSING", "severity": "warn",
                           "message": f"only {cov:.0%} of subject/object anchors occur "
                                      f"in the span",
                           "basis": {"missing": missing, "anchor": f"p{pno}:c{start}-{end}"},
                           "suggested_fix": "widen the quote to the sentence that names "
                                            "the subject and object"})
        if rel["upgraded"]:
            issues.append({"code": "RELATION_UPGRADE", "severity": "error",
                           "message": f"claim asserts {rel['declared']} "
                                      f"(strength {rel['declared_strength']}) but the span "
                                      f"only carries "
                                      f"{sorted({c['relation'] for c in rel['cues_found']}) or 'no cue'}",
                           "basis": {"anchor": f"p{pno}:c{start}-{end}",
                                     "cues_found": rel["cues_found"]},
                           "suggested_fix": "downgrade the relation to the cue that is "
                                            "actually present"})
        if not pol["consistent"]:
            issues.append({"code": "POLARITY_MISMATCH", "severity": "error",
                           "message": "claim polarity does not match the evidence span",
                           "basis": {"anchor": f"p{pno}:c{start}-{end}",
                                     "claim_negative": pol["claim_negative"],
                                     "evidence_negative": pol["evidence_negative"]}})
        if not qty["ok"]:
            issues.append({"code": "NUMBER_NOT_IN_EVIDENCE", "severity": "error",
                           "message": "claim states a number that does not occur in the span",
                           "basis": {"missing": qty["missing"],
                                     "anchor": f"p{pno}:c{start}-{end}",
                                     "numbers_in_span": [q["raw"] for q in C.quantities(verbatim)]}})
        if etype == "background" and claim.get("asserts_own_result", True) and \
                section in {"introduction", "related_work"}:
            issues.append({"code": "CITATION_AS_EVIDENCE", "severity": "warn",
                           "message": "evidence sits in introduction/related work; check that "
                                      "the claim is not attributing another paper's finding to "
                                      "this paper",
                           "basis": {"anchor": f"p{pno}:c{start}-{end}", "section": section}})
    return {
        "claim_id": cid,
        "claim_text": text,
        "subject": claim.get("subject"), "relation": claim.get("relation"),
        "object": claim.get("object"),
        "conditions": claim.get("conditions") or [],
        "polarity": claim.get("polarity") or "positive",
        "claim_type": claim.get("claim_type"),
        "quantities": claim.get("quantities") or [],
        "asserts_own_result": bool(claim.get("asserts_own_result", True)),
        "evidence": evidence_out,
        "binding_status": ("bound" if evidence_out else "unbound"),
        "issues": issues,
    }


def _peek(doc, pages, loc):
    if not loc.get("page"):
        return None
    t = pages[loc["page"]]["text"]
    s, e = loc.get("start", 0), loc.get("end", 0)
    return t[max(0, s - 40):min(len(t), e + 40)]


def _bbox(page, start, end):
    for b in page["blocks"]:
        if b["char_end"] <= start or b["char_start"] >= end:
            continue
        ys = [ln["bbox"] for ln in b["lines"]
              if ln["char_end"] > start and ln["char_start"] < end and ln["bbox"]]
        if ys:
            return [min(y[0] for y in ys), min(y[1] for y in ys),
                    max(y[2] for y in ys), max(y[3] for y in ys)]
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description="Bind claims to evidence spans")
    ap.add_argument("--doc", required=True)
    ap.add_argument("--claims", required=True, help="claims draft json")
    ap.add_argument("--out", required=True)
    ap.add_argument("--report", default=None)
    ap.add_argument("--vocab", default=os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "vocab", "relations.yaml"))
    ap.add_argument("--strict", action="store_true", help="exit 4 on error-level issues")
    args = ap.parse_args(argv)

    doc = C.load_json(args.doc)
    draft = C.load_json(args.claims)
    claims = draft.get("claims") if isinstance(draft, dict) else draft
    paper = dict(doc["source"])
    if isinstance(draft, dict) and isinstance(draft.get("paper"), dict):
        paper.update({k: v for k, v in draft["paper"].items()
                      if k in {"title", "authors", "year", "doi", "arxiv_id"} and v not in (None, "")})
    pages = page_index(doc)
    cue_rows, fam_strength, axis, negs = lex_data(args.vocab)

    bound, all_issues = [], []
    if not isinstance(claims, list) or any(not isinstance(claim, dict) for claim in claims):
        raise SystemExit("Draft must contain an array of claim objects.")
    assigned = [claim.get("claim_id") or f"c{i:03d}" for i, claim in enumerate(claims, start=1)]
    if any(not isinstance(cid, str) for cid in assigned) or len(set(assigned)) != len(assigned):
        raise SystemExit("Give each draft claim a separate string claim_id.")
    for i, claim in enumerate(claims, start=1):
        b = bind_claim(doc, pages, claim, cue_rows, fam_strength, axis, negs, i)
        bound.append(b)
        all_issues.extend({**iss, "claim_id": b["claim_id"]} for iss in b["issues"])

    errs = [i for i in all_issues if i["severity"] == "error"]
    report = {
        "tool": C.TOOL_NAME, "version": C.TOOL_VERSION, "method": C.METHOD_VERSION,
        "generated_at": C.now_utc(),
        "document": {"filename": doc["source"]["filename"],
                     "sha256": doc["source"].get("sha256"),
                     "pages": doc["source"].get("pages")},
        "summary": {"claims": len(bound),
                    "bound": sum(1 for b in bound if b["evidence"]),
                    "unbound": sum(1 for b in bound if not b["evidence"]),
                    "errors": len(errs),
                    "warnings": sum(1 for i in all_issues if i["severity"] == "warn"),
                    "info": sum(1 for i in all_issues if i["severity"] == "info")},
        "issues": all_issues,
    }
    C.save_json(args.out, {"paper": paper, "claims": bound,
                           "binding_summary": report["summary"]})
    if args.report:
        C.save_json(args.report, report)
    print(f"[np_bind] claims={len(bound)} bound={report['summary']['bound']} "
          f"errors={len(errs)} warnings={report['summary']['warnings']}")
    if errs:
        for e in errs[:5]:
            print(f"  ERROR {e['claim_id']} {e['code']}: {e['message']}", file=sys.stderr)
    return 4 if (args.strict and errs) else 0


if __name__ == "__main__":
    raise SystemExit(main())
