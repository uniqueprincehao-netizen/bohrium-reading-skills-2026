"""np_selfcheck: prove the gates actually fire.

Runs the whole pipeline on a text fixture whose claims are deliberately wrong,
then asserts that each planted defect produced its named flag, that the one
correct claim came out as `supports`, and that the exported bundle parses.
Exit code 0 only when every assertion holds.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
FIXTURE = os.path.join(SKILL, "tests", "fixture_abstract.txt")
CLAIMS = os.path.join(SKILL, "tests", "flawed_claims.json")


def sh(args):
    p = subprocess.run([sys.executable] + args, capture_output=True, text=True)
    return p


def main():
    tmp = tempfile.mkdtemp(prefix="npr-selfcheck-")
    doc = os.path.join(tmp, "doc.json")
    bound = os.path.join(tmp, "bound.json")
    valid = os.path.join(tmp, "valid.json")
    issues = os.path.join(tmp, "issues.json")
    outdir = os.path.join(tmp, "out")
    results = []

    def check(name, ok, detail=""):
        results.append((name, ok, detail))
        print(f"  {'PASS' if ok else 'FAIL'}  {name}{('  ' + detail) if detail and not ok else ''}")

    p = sh([os.path.join(HERE, "np_extract.py"), "--pdf", FIXTURE, "--out", doc])
    check("extract: plain text fixture indexed", p.returncode == 0, p.stderr[-300:])
    d = json.load(open(doc, encoding="utf-8"))
    check("extract: sentences found", len(d["sentences"]) >= 10,
          f"{len(d['sentences'])} sentences")
    check("extract: abstract section detected",
          any(s["name"] == "abstract" for s in d["sections"]),
          str([s["name"] for s in d["sections"]]))

    p = sh([os.path.join(HERE, "np_bind.py"), "--doc", doc, "--claims", CLAIMS,
            "--out", bound])
    check("bind: runs on hostile input without crashing", p.returncode == 0,
          p.stderr[-400:])
    p = sh([os.path.join(HERE, "np_validate.py"), "--bound", bound, "--out", valid,
            "--issues", issues])
    check("validate: runs", p.returncode == 0, p.stderr[-400:])

    b = json.load(open(bound, encoding="utf-8"))
    v = json.load(open(valid, encoding="utf-8"))
    by_claim = {}
    for i in v["validation"]["issues"]:
        by_claim.setdefault(i.get("claim_id"), set()).add(i["code"])
    for c in b["claims"]:
        for i in c.get("issues") or []:
            by_claim.setdefault(c["claim_id"], set()).add(i["code"])
    codes_all = {i["code"] for i in v["validation"]["issues"]}
    for c in b["claims"]:
        codes_all |= {i["code"] for i in c.get("issues") or []}

    planted = json.load(open(CLAIMS, encoding="utf-8"))["claims"]
    for c in planted:
        want = c["expect"]
        if want == "supports":
            ev = next(x for x in b["claims"] if x["claim_id"] == c["claim_id"])["evidence"]
            got = ev[0]["support"] if ev else "none"
            check(f"{c['claim_id']}: correct claim classified as supports",
                  got == "supports", f"got {got}")
        elif want == "DUPLICATE_CLAIM":
            check("T02: duplicate detected", "DUPLICATE_CLAIM" in codes_all)
        else:
            check(f"{c['claim_id']}: {want} raised", want in by_claim.get(c["claim_id"], set()),
                  f"got {sorted(by_claim.get(c['claim_id'], []))}")

    checks = {c["claim_id"]: c for c in b["claims"]}
    t09 = checks["T09"]["evidence"]
    check("T09: fabricated quote yields no evidence span", not t09)
    t05 = checks["T05"]["evidence"]
    check("T05: polarity contradiction classified as contradicts",
          bool(t05) and t05[0]["support"] == "contradicts",
          str(t05[0]["support"]) if t05 else "no evidence")

    p = sh([os.path.join(HERE, "np_export.py"), "--validated", valid, "--doc", doc,
            "--outdir", outdir])
    check("export: runs", p.returncode == 0, p.stderr[-400:])
    ok_files = all(os.path.exists(os.path.join(outdir, f)) for f in
                   ("nanopubs.trig", "nanopubs.jsonld", "claims.csv", "result.json"))
    check("export: bundle files present", ok_files)
    jl = json.load(open(os.path.join(outdir, "nanopubs.jsonld"), encoding="utf-8"))
    check("export: JSON-LD parses and has graphs", len(jl["@graph"]) >= 3)
    trig = open(os.path.join(outdir, "nanopubs.trig"), encoding="utf-8").read()
    check("export: TriG has all four graph types",
          all(k in trig for k in ("np:hasAssertion", "np:hasProvenance",
                                  "np:hasPublicationInfo", "#assertion")))

    res = json.load(open(os.path.join(outdir, "result.json"), encoding="utf-8"))
    check("result: status is not 'success' when errors exist",
          res["status"] in {"partial", "stuck"}, res["status"])

    # provenance completeness gate
    check("validate: provenance gate reacts to a missing year",
          any(i["code"] == "PROVENANCE_INCOMPLETE" for i in v["validation"]["issues"])
          or bool(b["paper"].get("year")),
          "no PROVENANCE_INCOMPLETE and no year recorded")

    # Non-significant outcomes, magnitudes, and units must survive binding.
    from np_bind import polarity_check, quantity_check
    observed = "The coating increased reflectance by 18%."
    check("an affirmative observation cannot support a negated claim",
          not polarity_check({"polarity": "negative"}, observed, ["no", "not"])["consistent"])
    for incorrect in ({"value": 8, "unit": "%"}, {"value": 18, "unit": "mg"}):
        check(f"reject quantity {incorrect} against 18%",
              not quantity_check({"quantities": [incorrect]}, observed)["ok"])
    head_count = sum(row["@id"].endswith("#Head") for row in jl["@graph"])
    check("one RDF head graph per published assertion",
          head_count == len(res["nanopublications"]) > 0)
    check("unbound claim omitted from RDF export and retained for review",
          "T09" in res["boundaries"]["weak_or_unsupported"] and
          len(res["nanopublications"]) < len(res["claims"]))

    failed = [r for r in results if not r[1]]
    print(f"\n[np_selfcheck] {len(results) - len(failed)}/{len(results)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
