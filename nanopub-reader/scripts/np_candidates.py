"""np_candidates: deterministic worklist for claim atomization.

The model is good at judging what a sentence means and bad at counting
characters. This script does the counting: it indexes every sentence with its
locator, flags relation cues / quantities / hedges, and pre-splits coordinated
sentences into clause-level candidates. The reader then promotes candidates to
claims, and `np_bind` verifies them. Nothing here decides truth.
"""

from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import np_common as C

DEFAULT_SECTIONS = ["abstract", "introduction", "related_work", "methods",
                    "results", "discussion", "conclusion", "body", "figure", "table"]
COORD = [
    (r";\s+", "semicolon"),
    (r",?\s+whereas\s+", "contrast"),
    (r",?\s+while\s+", "contrast"),
    (r",?\s+but\s+", "contrast"),
    (r",?\s+and\s+", "coordination"),
    (r",?\s+as well as\s+", "coordination"),
    (r",?\s+respectively\b", "respectively"),
]
CITE = re.compile(r"\[\d+(?:\s*[,–-]\s*\d+)*\]|\(\s*[A-Z][A-Za-z\u00c0-\u024f-]+"
                  r"(?:\s+(?:et al\.?|and|&)\s*[A-Za-z\u00c0-\u024f-]*)?,?\s*(?:19|20)\d{2}[a-z]?\s*\)")


def cue_table(lex):
    rows = []
    for rid, spec in (lex.get("relations") or {}).items():
        for cue in spec.get("cues") or []:
            rows.append({"relation": rid, "cue": cue,
                         "family": spec.get("family"),
                         "strength": spec.get("strength", 0),
                         "label": spec.get("label", rid)})
    rows.sort(key=lambda r: -len(r["cue"]))
    return rows


def find_cues(text, rows):
    low = text.lower()
    hits = []
    for r in rows:
        cue = r["cue"].lower()
        start = 0
        while True:
            pos = low.find(cue, start)
            if pos < 0:
                break
            before = low[pos - 1] if pos else " "
            after = low[pos + len(cue)] if pos + len(cue) < len(low) else " "
            if not before.isalnum() and not after.isalnum():
                hits.append({**r, "start": pos, "end": pos + len(cue)})
            start = pos + 1
    # keep the longest cue for each overlapping region
    hits.sort(key=lambda h: (h["start"], -len(h["cue"])))
    kept = []
    for h in hits:
        if kept and h["start"] < kept[-1]["end"]:
            continue
        kept.append(h)
    return kept


def split_offsets(text):
    """Character ranges of clause-level segments (offsets within `text`)."""
    marks = [0]
    for pat, _kind in COORD:
        for m in re.finditer(pat, text, re.I):
            marks.append(m.end())
    marks = sorted(set(marks))
    segments = []
    for i, start in enumerate(marks):
        end = marks[i + 1] if i + 1 < len(marks) else len(text)
        seg = text[start:end].strip()
        if len(seg.split()) < 4:
            continue
        segments.append({"start": start, "end": end, "text": seg})
    return segments


def score(sec, cues, quants, hedges, cites):
    s = 0.0
    if quants:
        s += 2.0
    if cues:
        s += 2.0 + 0.5 * (len(cues) - 1)
    if not hedges:
        s += 1.0
    if 20 <= len(sec.split()) <= 45:
        s += 1.0
    if sec.lower().startswith(("however", "therefore", "thus", "in contrast")):
        s -= 0.5
    if cites:
        s -= 0.5
    return round(s, 2)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build a claim candidate worklist")
    ap.add_argument("--doc", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--vocab", default=os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "vocab", "relations.yaml"))
    ap.add_argument("--sections", default=",".join(DEFAULT_SECTIONS))
    ap.add_argument("--atomize", action="store_true",
                    help="also emit clause-level candidates for long sentences")
    ap.add_argument("--min-score", type=float, default=0.0)
    args = ap.parse_args(argv)

    doc = C.load_json(args.doc)
    lex = C.load_lexicon(args.vocab)
    rows = cue_table(lex)
    negs = [str(n).lower() for n in (lex.get("negations") or []) if isinstance(n, str)]
    hedges = [str(h).lower() for h in (lex.get("hedges") or []) if isinstance(h, str)]
    want = {s.strip() for s in args.sections.split(",") if s.strip()}

    out = []
    for s in doc["sentences"]:
        if s["section"] not in want:
            continue
        text = s["text"]
        cues = find_cues(text, rows)
        quants = C.quantities(text)
        hd = [h for h in hedges if re.search(rf"\b{re.escape(h)}\b", text, re.I)]
        ng = [n for n in negs if re.search(rf"\b{re.escape(n)}\b", text, re.I)]
        ct = [m.group(0) for m in CITE.finditer(text)]
        base = {
            "sid": s["sid"], "page": s["page"], "section": s["section"],
            "anchor": f"p{s['page']}:c{s['char_start']}-{s['char_end']}",
            "char_start": s["char_start"], "char_end": s["char_end"],
            "text": text, "relations": cues, "quantities": quants,
            "hedges": hd, "negations": ng, "citation_markers": ct,
            "words": len(text.split()),
        }
        base["score"] = score(text, cues, quants, hd, ct)
        if base["score"] >= args.min_score:
            out.append(base)
        if args.atomize and (len(cues) > 1 or re.search(r";|,\s+and\s+", text, re.I)):
            for i, seg in enumerate(split_offsets(text)):
                if seg["text"] == text:
                    continue
                sc = find_cues(seg["text"], rows)
                sq = C.quantities(seg["text"])
                out.append({
                    "sid": s["sid"], "page": s["page"], "section": s["section"],
                    "anchor": f"p{s['page']}:c{s['char_start'] + seg['start']}-"
                              f"{s['char_start'] + seg['end']}",
                    "char_start": s["char_start"] + seg["start"],
                    "char_end": s["char_start"] + seg["end"],
                    "text": seg["text"], "relations": sc, "quantities": sq,
                    "hedges": hd, "negations": ng, "citation_markers": ct,
                    "words": len(seg["text"].split()),
                    "clause_of": s["sid"], "clause_index": i,
                    "score": score(seg["text"], sc, sq, hd, ct) - 0.2,
                })
    out.sort(key=lambda r: (-r["score"], r["page"], r["char_start"]))
    C.dump_jsonl(args.out, out)
    print(f"[np_candidates] {len(out)} candidates from {len(doc['sentences'])} "
          f"sentences -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
