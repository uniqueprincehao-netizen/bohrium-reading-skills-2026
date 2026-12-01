"""Number gate.

Every numeral that appears in the finished section must resolve to one of:
  * a ledger value (exact, or a legitimate rounding of one),
  * a derived value with a stated formula,
  * a structural token (heading index, figure/table/section reference,
    citation bracket, version string, step ordinal).

Anything else is reported with file position and surrounding sentence.  This is
what stops a fluent paragraph from quietly inventing a learning rate.
"""
from __future__ import annotations

import re

from . import lexicon, util

# contexts where a numeral is structural, not a reported quantity
STRUCTURAL_PATTERNS = [
    re.compile(r"(?:figure|fig\.?|table|tab\.?|section|sec\.?|eq\.?|equation|"
               r"algorithm|appendix|step|stage|phase|chapter|sect\.?)\s*\.?\s*$", re.I),
    re.compile(r"(?:图|表|第|步骤|阶段|节|式|算法|附录)\s*$"),
    re.compile(r"\[\s*\d+(?:\s*[-,–]\s*\d+)*\s*\]\s*$"),
    re.compile(r"(?:v|version\s*)\s*$", re.I),
    re.compile(r"^\s*#{1,6}\s*\d+(?:\.\d+)*\s*$"),
]

CITE_BRACKET = re.compile(r"\[[0-9,\-\u2013 ]{1,30}\]")


def _decimals(tok):
    tok = tok.replace(",", "")
    if "." in tok:
        frac = tok.split(".")[1]
        frac = re.sub(r"[eE].*$", "", frac)
        return len(frac)
    if "e" in tok.lower():
        return 0
    return 0


def named_parameters(line):
    """Find explicit assignments without treating every nearby number as a parameter."""
    aliases = []
    for key, spec in lexicon.CANON.items():
        if spec["kind"] != "num":
            continue
        labels = [spec["label_zh"], spec["label_en"], *spec["aliases"]]
        if key == "train.epochs":
            labels = [x for x in labels if x.casefold() != "epoch"]
        aliases.extend((label, key) for label in labels)
    for label, key in sorted(aliases, key=lambda item: -len(item[0])):
        pattern = rf"(?<![A-Za-z0-9_.]){re.escape(label)}\s*(?:=|:|：|为|设为|was set to|was)\s*"
        for match in re.finditer(pattern, line, re.I):
            yield match.end(), key


class Gate:
    def __init__(self, ledger, extra_values=None, derived=None):
        self.allowed = []
        self.params = ledger.params
        self.conflict_keys = {x.get("key") for x in getattr(ledger, "conflicts", [])}
        for k, rec in ledger.params.items():
            for v in (rec.get("value_num"),):
                if v is not None:
                    self.allowed.append((float(v), k))
            # also accept the raw token if numeric-looking
            raw = str(rec.get("value_raw") or "")
            n, _ = util.parse_number(raw)
            if n is not None:
                self.allowed.append((n, k))
        for s in ledger.splits:
            self.allowed.append((float(s["size"]), f'split:{s["subset"]}'))
        for r in ledger.ratios:
            for p in r["parts"]:
                self.allowed.append((float(p), "ratio"))
        for m in ledger.metric_hits:
            n, _ = util.parse_number(m["value"])
            if n is not None:
                self.allowed.append((n, f'metric:{m["metric"]}'))
        # a duration printed as "2 h 38 min" is one quantity written with two
        # tokens; both components are legitimate
        for k, rec in ledger.params.items():
            if rec.get("kind") == "dur" and rec.get("value_num"):
                s = float(rec["value_num"])
                for v in (s, s / 3600.0, float(int(s // 3600)),
                          (s % 3600) / 60.0, float(int((s % 3600) // 60)),
                          s % 60.0):
                    self.allowed.append((v, f"{k}:dur"))
        for v, lab in (extra_values or []):
            self.allowed.append((float(v), lab))
        self.derived = derived or {}   # value -> formula description

    def match(self, value, token, parameter=None):
        d = _decimals(token)
        for v, lab in self.allowed:
            if parameter and lab != parameter:
                continue
            if util.num_equal(value, v, rel=1e-9, abs_tol=1e-12):
                return lab
            # Round only a displayed decimal, never an integer count or an
            # exponent. parse_number has already handled percent notation.
            if "." in token and "e" not in token.lower() and 0 < d <= 8:
                if round(v, d) == value:
                    return lab
        for v, formula in (() if parameter else self.derived.items()):
            if util.num_equal(value, float(v), rel=1e-9):
                return f"derived:{formula}"
        return None

    def scan(self, text, source="draft.md"):
        results = []
        for lineno, line in enumerate(text.split("\n"), 1):
            # a heading index ("## 3.2 Data") is structure, not a quantity
            masked = re.sub(r"^(#{1,6}\s+)(\d+(?:\.\d+)*)",
                            lambda m: m.group(1) + " " * len(m.group(2)), line)
            # Numbered list markers and explicit section references are structural.
            masked = re.sub(r"^\s*\d+\.(?=\s)", lambda m: " " * len(m.group()), masked)
            masked = re.sub(r"\b\d+(?:\.\d+)+(?=\s*中逐条|\s*给出|\s*一并)", lambda m: " " * len(m.group()), masked)
            masked = CITE_BRACKET.sub(lambda m: " " * len(m.group(0)), masked)
            assignments = dict(named_parameters(masked))
            for m in util.NUM_RE.finditer(masked):
                tok = m.group("num")
                pct = bool(m.group("pct"))
                val, _ = util.parse_number(tok + ("%" if pct else ""))
                if val is None:
                    continue
                prefix = masked[: m.start()]
                if any(p.search(prefix) for p in STRUCTURAL_PATTERNS):
                    results.append(dict(token=tok + ("%" if pct else ""), value=val,
                                        line=lineno, status="structural",
                                        source=source, context=util.clip(line, 120)))
                    continue
                parameter = assignments.get(m.start())
                lab = self.match(val, tok, parameter) if parameter not in self.conflict_keys else None
                if parameter and not lab:
                    expected = self.params.get(parameter, {})
                    results.append(dict(token=tok + ("%" if pct else ""), value=val,
                                        line=lineno, status="unmatched", key=parameter,
                                        expected=expected.get("value"), expected_source=expected.get("source"),
                                        source=source, context=util.clip(line, 120)))
                    continue
                if lab:
                    results.append(dict(token=tok + ("%" if pct else ""), value=val,
                                        line=lineno, status="matched", key=lab,
                                        source=source, context=util.clip(line, 120)))
                else:
                    results.append(dict(token=tok + ("%" if pct else ""), value=val,
                                        line=lineno, status="unmatched", key=None,
                                        source=source, context=util.clip(line, 120)))
        return results

    def report(self, text, source="draft.md"):
        rows = self.scan(text, source)
        unmatched = [r for r in rows if r["status"] == "unmatched"]
        matched = [r for r in rows if r["status"] == "matched"]
        structural = [r for r in rows if r["status"] == "structural"]
        return dict(
            total=len(rows), matched=len(matched), structural=len(structural),
            unmatched=len(unmatched),
            pass_=not unmatched,
            offenders=unmatched,
            matched_keys=sorted({r.get("key") for r in matched if r.get("key")}),
        )
