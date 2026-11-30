#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""selftest.py -- prove the harness works in this environment on the bundled example.

    python3 scripts/selftest.py            # 20-60 s, needs a TeX engine
    python3 scripts/selftest.py --no-tex   # only the static checks (audit/scan)

It copies examples/minimal to a temp dir, runs audit + build on the broken source,
applies the known repair, rebuilds, and compares with examples/minimal/expected.json.
Exit code 0 = all assertions passed. Stdlib only; imports lex.py from the same folder.
"""
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lex  # noqa: E402

EX = HERE.parent / "examples" / "minimal"


def check(results, name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print("  %s %s%s" % ("PASS" if ok else "FAIL", name, (" -- " + str(detail)) if detail else ""))


def main():
    no_tex = "--no-tex" in sys.argv
    ex = json.loads((EX / "expected.json").read_text(encoding="utf-8"))
    fix_ns = {}
    exec((EX / "fix.py").read_text(encoding="utf-8"), fix_ns)
    work = Path(tempfile.mkdtemp(prefix="lex-selftest-"))
    shutil.copy(EX / "refs.bib", work / "refs.bib")
    (work / "main.tex").write_text((EX / "broken.tex").read_text(encoding="utf-8"), encoding="utf-8")
    results = []

    print("1) scan")
    s = lex.scan(work)
    check(results, "main found", s.get("ok") and s["main"] == "main.tex", s.get("main"))

    print("2) audit (static)")
    a = lex.audit(work)
    errs = [f["check"] for f in a["findings"] if f["level"] == "error"]
    warns = [f["check"] for f in a["findings"] if f["level"] == "warn"]
    for e in ex["audit_errors"]:
        check(results, "audit reports %s" % e, e in errs, errs)
    for w in ex["audit_warns"]:
        check(results, "audit warns %s" % w, w in warns, warns)
    at = next((f.get("at") for f in a["findings"] if f["check"] == "unescaped_special"), None)
    check(results, "location is file:line", bool(at and re.match(r"main\.tex:12$", at)), at)

    if no_tex:
        return report(results, work)

    print("3) build (broken)")
    b = lex.build(work)
    roots = [(e["class"], e["line"]) for e in b["errors"] if e.get("likely_root")]
    check(results, "verdict is errors", b["verdict"] == "errors", b["verdict"])
    for pair in ex["build_roots"]:
        check(results, "root error %s at line %s" % tuple(pair), tuple(pair) in roots, roots)
    adv = " ".join(x for e in b["errors"] for x in e.get("advice", []))
    check(results, "advice names the fix", "\\_" in adv, adv[:80])
    if b.get("content_check", {}) and b["content_check"].get("available"):
        cov0 = b["content_check"]["coverage"]
    else:
        cov0 = None

    print("4) apply known repair and rebuild")
    src = (work / "main.tex").read_text(encoding="utf-8")
    for old, new in fix_ns["EDITS"]:
        assert old in src, old
        src = src.replace(old, new)
    (work / "main.tex").write_text(src, encoding="utf-8")
    b2 = lex.build(work)
    af = ex["after_fix"]
    check(results, "verdict clean", b2["verdict"] == af["verdict"], b2["verdict"])
    check(results, "bibtex ran", bool(b2["bib"]) and b2["bib"][0]["rc"] == 0, b2["bib"])
    check(results, "citations resolved", b2["warnings"]["undefined_cite"] == af["undefined_cite"], b2["warnings"]["undefined_cite"])
    check(results, "PDF has pages", (b2["pdf"] or {}).get("pages", 0) >= 1, (b2["pdf"] or {}).get("pages"))
    cov = (b2.get("content_check") or {}).get("coverage")
    if cov is not None:
        check(results, "content coverage >= %.2f" % af["content_min"], cov >= af["content_min"], cov)
    if cov0 is not None and cov is not None:
        print("     content coverage before repair: %.2f -> after: %.2f" % (cov0, cov))
    check(results, "evidence files written", all((work / ".lex" / f).exists() for f in ("build.json", "build_report.md", "provenance.json")))
    return report(results, work)


def report(results, work):
    failed = [r for r in results if not r[1]]
    print("\n%d checks, %d failed. work dir: %s" % (len(results), len(failed), work))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
