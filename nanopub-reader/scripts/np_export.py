"""np_export: bound+validated claims -> nanopublication bundle.

Outputs, all machine-readable without post-processing:
  nanopubs.jsonld   one nanopublication per claim (assertion / provenance / pubinfo)
  nanopubs.trig     the same graph in TriG
  claims.csv        flat table for spreadsheets and review
  claims.json       the internal record with every check
  result.json       run status, evidence boundaries, uncertainty, artifacts
  figures/          support chart + evidence crops (when a bbox is available)

Nothing is rounded away: every number written here comes from the checks
performed upstream, and every failure is written out rather than filtered.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from urllib.parse import quote
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import np_common as C

NS = "https://w3id.org/np-reader/ns#"
EX = "https://w3id.org/np-reader/id/"


def np_id(claim, paper):
    assertion = {key: claim.get(key) for key in ("subject", "relation", "object", "polarity")}
    assertion["claim"] = C.canon_key(claim.get("claim_text") or "")
    assertion["conditions"] = sorted(claim.get("conditions") or [])
    assertion["quantities"] = claim.get("quantities") or []
    basis = json.dumps([assertion, paper.get("sha256") or paper.get("doi") or paper.get("arxiv_id"),
                        C.METHOD_VERSION], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "np:sha256-" + hashlib.sha256(basis.encode("utf-8")).hexdigest()[:24]


def lit(s):
    if s is None:
        return None
    s = str(s).replace("\\", "\\\\").replace('"', '\\"')
    s = s.replace("\n", "\\n").replace("\r", " ").replace("\t", " ")
    return f'"{s}"'


def paper_uri(paper):
    if paper.get("doi"):
        return "https://doi.org/" + str(paper["doi"]).strip()
    if paper.get("arxiv_id"):
        return "https://arxiv.org/abs/" + str(paper["arxiv_id"]).strip()
    return EX + "source/" + (paper.get("sha256") or "unknown")[:16]


def build_nanopub(claim, paper):
    npuri = f"{EX}{np_id(claim, paper).replace('np:sha256-', 'np-')}"
    assertion_g = npuri + "#assertion"
    prov_g = npuri + "#provenance"
    pub_g = npuri + "#pubinfo"
    cid = quote(str(claim["claim_id"]), safe="")
    curi = f"{assertion_g}-claim-{cid}"
    best = None
    evs = claim.get("evidence") or []
    if evs:
        best = max(evs, key=lambda e: e.get("support_score", 0))

    triples = []
    triples.append((curi, "rdf:type", "npr:Claim"))
    triples.append((curi, "rdfs:label", lit(claim.get("claim_text"))))
    if claim.get("subject"):
        triples.append((curi, "npr:subject", lit(claim["subject"])))
    if claim.get("relation"):
        triples.append((curi, "npr:relation", f"npr:{claim['relation']}"))
    if claim.get("object"):
        triples.append((curi, "npr:object", lit(claim["object"])))
    for cond in claim.get("conditions") or []:
        triples.append((curi, "npr:condition", lit(cond)))
    triples.append((curi, "npr:polarity", lit(claim.get("polarity", "positive"))))
    if claim.get("claim_type"):
        triples.append((curi, "npr:claimType", f"npr:{claim['claim_type']}"))
    for q in claim.get("quantities") or []:
        node = f"{assertion_g}-q-{cid}-{len(triples)}"
        triples.append((curi, "npr:quantity", f"<{node}>"))
        triples.append((node, "rdf:type", "npr:Quantity"))
        if q.get("value") is not None:
            triples.append((node, "npr:value", lit(q["value"])))
        if q.get("unit"):
            triples.append((node, "npr:unit", lit(q["unit"])))
        if q.get("comparator") and q["comparator"] != "=":
            triples.append((node, "npr:comparator", lit(q["comparator"])))
    conf = claim.get("confidence") or {}
    if conf:
        triples.append((curi, "npr:confidenceLevel", lit(conf.get("level"))))
        triples.append((curi, "npr:confidenceScore", str(conf.get("score"))))
        triples.append((curi, "npr:confidenceBasis", lit(conf.get("basis"))))
    for ev in evs:
        euri = f"{assertion_g}-ev-{quote(str(ev['evidence_id']), safe='')}"
        triples.append((curi, "npr:evidence", f"<{euri}>"))
        triples.append((euri, "rdf:type", "npr:Evidence"))
        triples.append((euri, "npr:quote", lit(ev["quote"])))
        triples.append((euri, "npr:page", str(ev["locator"]["page"])))
        triples.append((euri, "npr:charStart", str(ev["locator"]["char_start"])))
        triples.append((euri, "npr:charEnd", str(ev["locator"]["char_end"])))
        triples.append((euri, "npr:anchor", lit(ev["locator"]["anchor"])))
        triples.append((euri, "npr:section", lit(ev["locator"].get("section"))))
        triples.append((euri, "npr:evidenceType", f"npr:{ev['evidence_type']}"))
        triples.append((euri, "npr:support", f"npr:{ev['support']}"))
        triples.append((euri, "npr:supportScore", str(ev["support_score"])))
        triples.append((euri, "npr:match", lit(ev["match"])))
        if ev.get("locator", {}).get("sentence_ids"):
            for sid in ev["locator"]["sentence_ids"]:
                triples.append((euri, "npr:sentenceId", lit(sid)))

    prov = [
        (assertion_g, "prov:wasDerivedFrom", f"<{paper_uri(paper)}>"),
        (assertion_g, "prov:wasGeneratedBy", f"<{prov_g}-activity>"),
        (prov_g + "-activity", "rdf:type", "prov:Activity"),
        (prov_g + "-activity", "prov:used", f"<{paper_uri(paper)}>"),
        (prov_g + "-activity", "prov:endedAtTime", lit(paper.get("_generated_at"))),
        (prov_g + "-activity", "prov:wasAssociatedWith",
         lit(f"{C.TOOL_NAME} {C.TOOL_VERSION}")),
        (prov_g + "-activity", "npr:method", lit(C.METHOD_VERSION)),
        (paper_uri(paper), "dcterms:title", lit(paper.get("title"))),
        (paper_uri(paper), "dcterms:identifier",
         lit(paper.get("doi") or paper.get("arxiv_id") or paper.get("sha256"))),
    ]
    for auth in (paper.get("authors") or [])[:12]:
        prov.append((paper_uri(paper), "dcterms:creator", lit(auth)))
    if paper.get("year"):
        prov.append((paper_uri(paper), "dcterms:issued", lit(paper["year"])))
    if paper.get("arxiv_id"):
        prov.append((paper_uri(paper), "npr:arxivId", lit(paper["arxiv_id"])))
    prov.append((paper_uri(paper), "npr:fileSha256", lit(paper.get("sha256"))))
    prov.append((prov_g, "npr:sourceTextHash",
                 lit((paper.get("_doc_id") or "").replace("sha256:", ""))))

    head = [
        (npuri, "rdf:type", "np:Nanopublication"),
        (npuri, "np:hasAssertion", f"<{assertion_g}>"),
        (npuri, "np:hasProvenance", f"<{prov_g}>"),
        (npuri, "np:hasPublicationInfo", f"<{pub_g}>"),
    ]
    pub = [
        (npuri, "dcterms:created", lit(paper.get("_generated_at"))),
        (npuri, "pav:createdBy", f"<{EX}tool/nanopub-reader-{C.TOOL_VERSION}>"),
        (npuri, "npr:schemaVersion", lit(C.SCHEMA_VERSION)),
        (npuri, "npr:sourceDocument", lit(paper.get("filename"))),
    ]
    triples, prov, pub = ([row for row in rows if row[2] is not None] for rows in (triples, prov, pub))
    return {"id": npuri, "head_graph": npuri + "#Head", "head": head, "assertion_graph": assertion_g,
            "provenance_graph": prov_g, "pubinfo_graph": pub_g,
            "assertion": triples, "provenance": prov, "pubinfo": pub}


def to_trig(nps):
    pref = """@prefix np: <http://www.nanopub.org/nschema#> .
@prefix npr: <https://w3id.org/np-reader/ns#> .
@prefix prov: <http://www.w3.org/ns/prov#> .
@prefix dcterms: <http://purl.org/dc/terms/> .
@prefix pav: <http://purl.org/pav/> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

"""
    out = [pref]
    for np in nps:
        for key in ("head", "assertion", "provenance", "pubinfo"):
            gname = key
            out.append(f"<{np[gname + '_graph']}> {{\n")
            for s, p, o in np[key]:
                if o is None:
                    continue
                subj = s if s.startswith("<") else f"<{s}>"
                out.append(f"  {subj} {p} {o} .\n")
            out.append("}\n\n")
    return "".join(out)


PREFIXES = {
    "np": "http://www.nanopub.org/nschema#",
    "npr": NS,
    "prov": "http://www.w3.org/ns/prov#",
    "dcterms": "http://purl.org/dc/terms/",
    "pav": "http://purl.org/pav/",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
}


def expand(qname):
    if qname.startswith("<"):
        return qname.strip("<>")
    if ":" in qname:
        pre, _, local = qname.partition(":")
        if pre in PREFIXES:
            return PREFIXES[pre] + local
    return qname


def jsonld_term(o):
    """Literal -> native JSON value; IRI -> {"@id": ...}; CURIE -> expanded IRI."""
    if isinstance(o, str) and o.startswith('"'):
        try:
            return json.loads(o)
        except Exception:  # noqa: BLE001
            return o.strip('"')
    if isinstance(o, str) and ":" in o:
        return {"@id": expand(o)}
    if "." in o:
        return {"@value": o, "@type": "http://www.w3.org/2001/XMLSchema#decimal"}
    return int(o)


def to_jsonld(nps, paper):
    ctx = {k: v for k, v in PREFIXES.items()}
    ctx.update({"subject": {"@id": "npr:subject"},
                "object": {"@id": "npr:object"},
                "relation": {"@id": "npr:relation", "@type": "@id"},
                "evidence": {"@id": "npr:evidence", "@type": "@id"},
                "claimText": {"@id": "rdfs:label"}})
    graph = []
    for np in nps:
        for key in ("head", "assertion", "provenance", "pubinfo"):
            nodes = {}
            for subj, pred, obj in np[key]:
                if obj is None:
                    continue
                node = nodes.setdefault(subj, {"@id": subj})
                k = "@type" if pred == "rdf:type" else pred
                val = expand(obj) if k == "@type" else jsonld_term(obj)
                if k in node:
                    node[k] = node[k] + [val] if isinstance(node[k], list) else [node[k], val]
                else:
                    node[k] = val
            graph.append({"@id": np[key + "_graph"], "@graph": list(nodes.values())})
    return {"@context": ctx, "@graph": graph}


def write_csv(path, claims):
    cols = ["claim_id", "claim_text", "subject", "relation", "object",
            "conditions", "polarity", "claim_type", "confidence", "support_score",
            "evidence_page", "evidence_anchor", "evidence_type", "support",
            "match", "quote", "issues"]
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for c in claims:
            evs = c.get("evidence") or []
            best = max(evs, key=lambda e: e.get("support_score", 0)) if evs else None
            w.writerow([
                c["claim_id"], c.get("claim_text"), c.get("subject"),
                c.get("relation"), c.get("object"),
                "; ".join(c.get("conditions") or []), c.get("polarity"),
                c.get("claim_type"), (c.get("confidence") or {}).get("level"),
                (best or {}).get("support_score"),
                (best or {}).get("locator", {}).get("page"),
                (best or {}).get("locator", {}).get("anchor"),
                (best or {}).get("evidence_type"), (best or {}).get("support"),
                (best or {}).get("match"), (best or {}).get("quote"),
                "; ".join(sorted({i["code"] for i in c.get("_issues", [])})),
            ])


def figure_support(path, claims, summary):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.ticker import MaxNLocator
    except Exception as exc:  # noqa: BLE001
        return None, f"matplotlib unavailable: {exc}"
    ids = [c["claim_id"] for c in claims]
    scores = [max([e.get("support_score", 0)
                   for e in (c.get("evidence") or [])] or [0]) for c in claims]
    colors = ["#c0392b" if s < 0.55 else "#e67e22" if s < 0.8 else "#27ae60"
              for s in scores]
    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(11, 0.34 * max(4, len(ids)) + 1.6),
        gridspec_kw={"width_ratios": [1.5, 1]})
    ax1.barh(ids[::-1], scores[::-1], color=colors[::-1], height=0.68)
    for y, v in zip(range(len(scores)), scores[::-1]):
        ax1.text(min(v + 0.012, 1.0), y, f"{v:.2f}", va="center", fontsize=7,
                 color="#2c3e50")
    ax1.axvline(0.8, ls="--", lw=1, color="#7f8c8d")
    ax1.axvline(0.55, ls=":", lw=1, color="#7f8c8d")
    ax1.set_xlim(0, 1.02)
    ax1.set_xlabel("evidence support score (0-1)")
    ax1.set_title(f"Claim-evidence support  (mean {summary.get('mean_support')})",
                  fontsize=11)
    ax1.tick_params(labelsize=8)
    codes = list((summary.get("issues_by_code") or {}).keys())
    vals = [summary["issues_by_code"][k] for k in codes]
    if 0 < len(codes) <= 2:
        ax2.axis("off")
        ax2.set_title("quality flags by code", fontsize=11)
        for i, (k, v) in enumerate(zip(codes, vals)):
            ax2.text(0.02, 0.55 - i * 0.12, f"{k}  x{v}", fontsize=9,
                     color="#2c3e50", family="monospace")
        ax2.text(0.02, 0.2, f"{sum(vals)} flag(s) total", fontsize=9, color="#7f8c8d")
    elif codes:
        ax2.barh(codes[::-1], vals[::-1], color="#34495e", height=0.5)
        ax2.set_xlim(0, max(vals) * 1.28 if max(vals) else 1)
        ax2.xaxis.set_major_locator(MaxNLocator(integer=True))
        for y, v in zip(range(len(vals)), vals[::-1]):
            ax2.text(v + 0.02, y, str(v), va="center", fontsize=8, color="#2c3e50")
        ax2.set_title("quality flags by code", fontsize=11)
        ax2.tick_params(labelsize=8)
    else:
        ax2.text(0.5, 0.5, "no quality flags raised", ha="center", va="center",
                 fontsize=10, color="#27ae60")
        ax2.axis("off")
    fig.patch.set_facecolor("white")
    fig.tight_layout()
    fig.savefig(path, dpi=170, facecolor="white")
    plt.close(fig)
    return path, None


def figure_crops(outdir, doc, claims, limit=8):
    """Render the page region that carries each claim's best evidence, so a
    reviewer can see the highlighted span instead of trusting an offset."""
    try:
        try:
            import pymupdf  # type: ignore
        except Exception:  # noqa: BLE001
            import fitz as pymupdf  # type: ignore
    except Exception as exc:  # noqa: BLE001
        return [], f"pymupdf unavailable: {exc}"
    src = doc["source"].get("path")
    if not src or not os.path.exists(src):
        return [], "source PDF not found; crops skipped"
    made = []
    os.makedirs(outdir, exist_ok=True)
    pdff = pymupdf.open(src)
    for c in claims[:limit]:
        evs = c.get("evidence") or []
        if not evs:
            continue
        best = max(evs, key=lambda e: e.get("support_score", 0))
        loc = best["locator"]
        bbox = loc.get("bbox")
        if not bbox:
            continue
        page = pdff[loc["page"] - 1]
        r = pymupdf.Rect(bbox)
        r = pymupdf.Rect(max(0, r.x0 - 6), max(0, r.y0 - 8),
                         min(page.rect.x1, r.x1 + 6), min(page.rect.y1, r.y1 + 8))
        annot = page.add_highlight_annot(r)
        annot.set_colors(stroke=(1, 0.85, 0.2))
        annot.update()
        pix = page.get_pixmap(clip=r, dpi=150)
        out = os.path.join(outdir, f"{c['claim_id']}_{loc['anchor'].replace(':', '_')}.png")
        pix.save(out)
        page.delete_annot(annot)
        made.append(out)
    pdff.close()
    return made, None


def main(argv=None):
    ap = argparse.ArgumentParser(description="Export a nanopublication bundle")
    ap.add_argument("--validated", required=True)
    ap.add_argument("--doc", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--case", default=None)
    ap.add_argument("--no-figures", action="store_true")
    args = ap.parse_args(argv)

    data = C.load_json(args.validated)
    doc = C.load_json(args.doc)
    paper = dict(data.get("paper") or doc["source"])
    paper["_generated_at"] = C.now_utc()
    paper["_doc_id"] = doc.get("doc_id")
    claims = data.get("claims") or []
    validation = data.get("validation") or {}
    issues = validation.get("issues") or []
    summary = validation.get("summary") or {}

    os.makedirs(args.outdir, exist_ok=True)
    by_claim = {}
    for i in issues:
        by_claim.setdefault(i.get("claim_id"), []).append(i)
    for c in claims:
        c["_issues"] = by_claim.get(c["claim_id"], [])

    supported = [c["claim_id"] for c in claims
                 if not any(i["severity"] == "error" for i in c.get("issues", []))
                 and any(e.get("support") == "supports" for e in c.get("evidence", []))
                 and not any(e.get("support") == "contradicts" for e in c.get("evidence", []))]
    nps = [build_nanopub(c, paper) for c in claims if c["claim_id"] in supported]
    trig = to_trig(nps)
    with open(os.path.join(args.outdir, "nanopubs.trig"), "w", encoding="utf-8") as fh:
        fh.write(trig)
    C.save_json(os.path.join(args.outdir, "nanopubs.jsonld"),
                to_jsonld(nps, paper))
    write_csv(os.path.join(args.outdir, "claims.csv"), claims)
    C.save_json(os.path.join(args.outdir, "claims.json"),
                {"paper": {k: v for k, v in paper.items() if not k.startswith("_")},
                 "claims": claims, "validation": validation})

    figs, fig_errors = [], []
    if not args.no_figures:
        os.makedirs(os.path.join(args.outdir, "figures"), exist_ok=True)
        p, err = figure_support(os.path.join(args.outdir, "figures",
                                             "claim_support.png"), claims, summary)
        if p:
            figs.append(p)
        if err:
            fig_errors.append(err)
        crops, err2 = figure_crops(os.path.join(args.outdir, "figures", "evidence"),
                                  doc, claims)
        figs.extend(crops)
        if err2:
            fig_errors.append(err2)

    errors = [i for i in issues if i["severity"] == "error"]
    bound = [c for c in claims if c.get("evidence")]
    if not claims:
        status, reason = "stuck", "no claims were produced from the material"
    elif errors:
        status, reason = "partial", f"{len(errors)} error-level issues require review"
    elif len(supported) < len(claims):
        status, reason = "partial", "some claims lack sufficient support for publication"
    else:
        status, reason = "success", "all claims have supporting source spans"
    weak = [c["claim_id"] for c in claims if c["claim_id"] not in supported]
    uncertainty = []
    if doc["text_layer"]["quality"] != "good":
        uncertainty.append(
            f"text layer quality is '{doc['text_layer']['quality']}' "
            f"({doc['text_layer'].get('chars_per_page')} chars/page); spans may be "
            f"fragmented and OCR should be checked before reuse")
    uncertainty.append(
        "section boundaries are detected from typography and heading vocabulary; "
        "check the section label on any evidence quoted from an unnumbered heading")
    uncertainty.append(
        f"claim selection is a reading judgement: {len(claims)} claims cover the "
        f"selected observations; completeness depends on the case scope")
    if fig_errors:
        uncertainty.append("figure generation degraded: " + "; ".join(fig_errors))
    for w in doc["extraction"].get("warnings") or []:
        uncertainty.append(w)
    uncertainty.append(
        "numbers are compared literally (no unit conversion): 1.2e6 and 1200000 "
        "count as different, and support_score is a weighted mean, not a probability")
    uncertainty = list(dict.fromkeys(uncertainty))  # no duplicate caveats

    result = {
        "case_id": (C.load_json(args.case).get("case_id")
                    if args.case and os.path.exists(args.case) else
                    doc["source"].get("arxiv_id") or doc["source"].get("doi")),
        "task": ("Decompose the paper's conclusions into atomic, individually "
                 "verifiable claims; bind each to its minimal supporting span; "
                 "export machine-readable nanopublications."),
        "status": status,
        "status_reason": reason,
        "run": {
            "tool": C.TOOL_NAME, "version": C.TOOL_VERSION,
            "method": C.METHOD_VERSION, "schema": C.SCHEMA_VERSION,
            "generated_at": paper["_generated_at"],
            "pipeline": ["np_extract", "np_candidates", "np_bind",
                         "np_validate", "np_export"],
            "model_role": "reader proposes claims; scripts verify, score and export",
            "reproduce": "python scripts/np_run.py --case case.json --claims claims.draft.json",
        },
        "material": {
            "filename": doc["source"]["filename"],
            "sha256": doc["source"].get("sha256"),
            "pages": doc["source"].get("pages"),
            **{k: paper.get(k) for k in ("title", "authors", "year", "doi", "arxiv_id")},
            "text_layer": doc["text_layer"],
            "sections_detected": [s["name"] for s in doc["sections"]],
            "sentences_indexed": len(doc["sentences"]),
        },
        "summary": {**summary, "nanopublications": len(nps),
                    "bound_claims": len(bound)},
        "claims": claims,
        "nanopublications": nps,
        "quality": {"issues": issues, "conflicts": validation.get("conflicts") or [],
                    "dropped_duplicates": validation.get("dropped_duplicates") or []},
        "boundaries": {
            "supported": supported,
            "weak_or_unsupported": weak,
            "not_reported": [i for i in issues if i["code"] in
                             {"EVIDENCE_NOT_FOUND", "EVIDENCE_MISSING",
                              "EVIDENCE_INSUFFICIENT"}],
            "unresolved": [i for i in issues if i["code"] in
                           {"SCOPE_LOST", "SUBJECT_CONFUSION", "CLAIM_TOO_BROAD",
                            "CONDITION_NOT_IN_EVIDENCE", "CLAIM_CONFLICT"}],
        },
        "uncertainty": uncertainty,
        "artifacts": {
            "result_json": os.path.join(args.outdir, "result.json"),
            "nanopubs_jsonld": os.path.join(args.outdir, "nanopubs.jsonld"),
            "nanopubs_trig": os.path.join(args.outdir, "nanopubs.trig"),
            "claims_csv": os.path.join(args.outdir, "claims.csv"),
            "claims_json": os.path.join(args.outdir, "claims.json"),
            "figures": figs,
        },
    }
    C.save_json(os.path.join(args.outdir, "result.json"), result)
    print(f"[np_export] status={status} nanopubs={len(nps)} figures={len(figs)} "
          f"-> {args.outdir}")
    for e in fig_errors:
        print(f"  figure note: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
