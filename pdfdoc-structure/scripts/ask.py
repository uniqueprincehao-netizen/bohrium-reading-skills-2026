#!/usr/bin/env python3
"""Answer a question from a parsed result, with the page it came from.

The point is not to be a chatbot.  It is to make every answer falsifiable: the
top passages are returned verbatim with page + bbox, and when no passage is close
enough the answer says so instead of producing something plausible.

    python3 scripts/ask.py --result out/result.json --query "BLEU on WMT14"
    python3 scripts/ask.py --result out/result.json --query "..." --json
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys

STOP = set("""a an the of in on at to for from by with and or is are was were be been
this that these those it its as we our they their which what how does do did
paper results table figure show shows shown reported using used can may""".split())


def _tokens(s):
    s = s.lower()
    s = re.sub(r"[^0-9a-z\u4e00-\u9fff.%+-]+", " ", s)
    out = []
    for w in s.split():
        if len(w) <= 1 and not w.isdigit():
            continue
        if w in STOP:
            continue
        out.append(w)
    # CJK: bigrams, because whitespace tokenisation does not apply
    cjk = re.findall(r"[\u4e00-\u9fff]+", s)
    for run in cjk:
        out.extend(run[i:i + 2] for i in range(max(1, len(run) - 1)))
    return out


class BM25:
    def __init__(self, docs, k1=1.4, b=0.72):
        self.docs = docs
        self.tf = []
        self.df = {}
        self.len = []
        for d in docs:
            toks = _tokens(d)
            counts = {}
            for t in toks:
                counts[t] = counts.get(t, 0) + 1
            self.tf.append(counts)
            self.len.append(len(toks))
            for t in counts:
                self.df[t] = self.df.get(t, 0) + 1
        self.N = max(1, len(docs))
        self.avg = sum(self.len) / self.N if self.N else 1.0
        self.k1, self.b = k1, b

    def scores(self, query):
        qt = _tokens(query)
        out = []
        for i in range(self.N):
            s = 0.0
            for t in qt:
                f = self.tf[i].get(t, 0)
                if not f:
                    continue
                df = self.df.get(t, 0) or 1
                idf = math.log(1 + (self.N - df + 0.5) / (df + 0.5))
                denom = f + self.k1 * (1 - self.b + self.b * self.len[i] / (self.avg or 1))
                s += idf * f * (self.k1 + 1) / denom
            out.append(s)
        return out


def _corpus(res):
    docs, meta = [], []
    for b in res.get("blocks", []):
        if b["kind"] in ("header", "footer"):
            continue
        text = b["text"]
        if len(text) < 3:
            continue
        docs.append(text)
        meta.append({"type": "block", "page": b["page"], "bbox": b["bbox"],
                     "kind": b["kind"], "id": b.get("id"), "order": b.get("order")})
    for ti, t in enumerate(res.get("tables", [])):
        rows = [" | ".join(c for c in row) for row in t["grid"]]
        text = (t.get("caption") or {}).get("text", "") + "\n" + "\n".join(rows)
        docs.append(text)
        meta.append({"type": "table", "page": t["page"], "bbox": t["bbox"],
                     "kind": "table", "id": f"table{ti+1}", "order": None})
    for ei, e in enumerate(res.get("equations", [])):
        docs.append(e.get("latex_like") or e.get("raw_text", ""))
        meta.append({"type": "equation", "page": e["page"], "bbox": e["bbox"],
                     "kind": "equation", "id": f"eq{ei+1}", "order": e.get("order")})
    return docs, meta


def answer(res, query, top_k=5):
    docs, meta = _corpus(res)
    if not docs:
        return {"query": query, "answer": None, "evidence": [],
                "uncertainty": "the parsed result contains no text blocks"}
    bm = BM25(docs)
    sc = bm.scores(query)
    ranked = sorted(range(len(docs)), key=lambda i: -sc[i])[:top_k]
    best = ranked[0] if ranked else None
    if best is not None and meta[best]["type"] != "table":
        # A short heading wins BM25 on length alone ("2 Method" for "which method
        # has the lowest latency?").  If a table covers at least as many distinct
        # query terms, the table is the better evidence, because it carries values.
        qt = set(_tokens(query))
        def matched(i):
            st = set(_tokens(docs[i]))
            return len(st & qt)
        for j in ranked:
            if meta[j]["type"] == "table" and sc[j] > 0 and matched(j) >= matched(best):
                best = j
                break
    evidence = [
        {"page": meta[i]["page"], "bbox": meta[i]["bbox"], "kind": meta[i]["kind"],
         "type": meta[i]["type"], "id": meta[i]["id"], "score": round(sc[i], 3),
         "text": docs[i][:1200]}
        for i in ranked if sc[i] > 0
    ]
    if best is None or sc[best] <= 0.0:
        return {
            "query": query,
            "answer": None,
            "evidence": [],
            "uncertainty": "no passage in this document matches the question terms; "
                           "the question may be about content that is not in the text "
                           "layer (a figure, or a page that failed OCR)",
        }
    uncertainty = None if sc[best] >= 2.0 else (
        "weak match (score %.2f): verify the passage before quoting it" % sc[best])
    scope = "sentence"

    if meta[best]["type"] == "table":
        # Table evidence is returned as rows, not as a "sentence": a row is the
        # unit a reader checks, and a decimal point is not a sentence boundary.
        t = res["tables"][int(meta[best]["id"][5:]) - 1]
        grid = [r for r in t["grid"] if any((c or "").strip() for c in r)]
        rows = [" | ".join((c or "").strip() for c in r) for r in grid]
        first_col = [(set(_tokens(r[0])) if r else set()) for r in t["grid"]]
        qterms = set(_tokens(query))
        hits = [i for i, fc in enumerate(first_col) if fc & qterms]
        if hits and hits != [0]:
            picked = [rows[0]] + [rows[i] for i in hits if i != 0][:6]
            scope = "table_rows(header+matching)"
        else:
            picked = rows[:13]
            scope = "table_rows(all)"
            uncertainty = (uncertainty or "") + ("; " if uncertainty else "") + \
                "no row label matches the question; the whole table is given so the value can be read off"
        ans_sentence = "\n".join(picked)
        if re.search(r"\b(lowest|highest|most|least|best|worst|maximum|minimum|max|min)\b", query, re.I):
            uncertainty = (uncertainty or "") + ("; " if uncertainty else "") + \
                "the question asks for a superlative, which needs the values compared; the rows are quoted, the comparison is not done"

    else:
        passage = docs[best]
        qterms = set(_tokens(query))
        # Prose is cut on sentence enders that are followed by a capital / CJK
        # char / bracket: a decimal point is not a sentence boundary.
        units = [s.strip() for s in
                 re.split(r"(?<=[.!?。])\s+(?=[A-Z\u4e00-\u9fff\[“(])", passage)]
        # rare query terms weigh more: "accuracy" appears in every row of a table,
        # "baseline" only in the row that answers the question
        def idf(t):
            return math.log(1 + bm.N / (1 + bm.df.get(t, 0)))
        ans_sentence = max(units, key=lambda u: sum(idf(t) for t in qterms if t in _tokens(u)))

    return {
        "query": query,
        "answer": ans_sentence,
        "answer_anchor": {"page": meta[best]["page"], "bbox": meta[best]["bbox"],
                          "id": meta[best]["id"], "type": meta[best]["type"]},
        "evidence": evidence,
        "extractive_only": True,
        "answer_scope": scope,
        "uncertainty": uncertainty,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--result", required=True)
    ap.add_argument("--query", required=True)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    res = json.load(open(a.result, encoding="utf-8"))
    out = answer(res, a.query)
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out["answer"] else 2
    print(out["answer"] or "(no supporting passage)")
    for ev in out["evidence"][:3]:
        print(f"  - p{ev['page']} [{ev['kind']}] {ev['text'][:120]}")
    if out.get("uncertainty"):
        print("  uncertainty:", out["uncertainty"])
    return 0 if out["answer"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
