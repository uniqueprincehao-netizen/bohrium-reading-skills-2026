"""Command line interface.

Exit codes
  0  finished, no blocking issue
  2  finished, but blocking gaps / lint / untraced numbers remain
  3  could not start (missing input, unusable state file)
"""
from __future__ import annotations

import argparse
import json
import sys

from . import pipeline, util


def _print(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def cmd_build(a):
    rep = pipeline.build(case_path=a.case, task_path=a.task, out_dir=a.out,
                         work_dir=a.work, force=a.force, lang=a.lang, num=a.num,
                         material_dirs=a.material_dir)
    _print(rep)
    return 0 if rep["status"] == "success" else 2


def cmd_check(a):
    rep = pipeline.check(a.out, a.work)
    _print(rep)
    if rep.get("error"):
        return 3
    return 0 if rep.get("pass_") else 2


def cmd_result(a):
    rep = pipeline.refresh_result(a.out, a.work, a.status)
    _print(rep)
    return 0 if not rep.get("error") else 3


def cmd_selftest(a):
    import importlib
    mods = ["caseio", "inventory", "extract", "ledger", "gaps", "lint",
            "numgate", "render", "result", "pipeline", "lexicon", "util"]
    ok = []
    for m in mods:
        try:
            importlib.import_module(f"mxw.{m}")
            ok.append(m)
        except Exception as exc:
            print(f"FAIL {m}: {exc}", file=sys.stderr)
            return 3
    # functional smoke test on a synthetic in-memory material set
    from .util import num_equal, parse_duration, parse_number
    assert num_equal(parse_number("1e-4")[0], 0.0001)
    assert abs(parse_duration("2h13m") - 7980) < 1
    print(json.dumps(dict(ok=True, modules=ok, python=sys.version.split()[0]),
                     ensure_ascii=False, indent=2))
    return 0


def cmd_inspect(a):
    from . import caseio, inventory
    case = caseio.load_case(a.case, a.task, a.material_dir)
    recs = inventory.build_inventory(case, util.ensure_dir(a.work) / "cache")
    _print(dict(case=case.to_dict(), summary=inventory.summarize(recs),
                files=[dict(rel=r["rel"], kind=r["kind"], chars=r["text_chars"],
                            extractor=r["extractor"], note=r["note"]) for r in recs]))
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="mxw",
        description="Methods & Experiments section writer: extract, audit, draft, gate.")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--case", default="/input/case.json", help="case.json path")
        sp.add_argument("--task", default="/input/task.md", help="task.md path")
        sp.add_argument("--out", default="/app/output", help="deliverable directory")
        sp.add_argument("--work", default="/app/work", help="scratch directory")
        sp.add_argument("--material-dir", action="append", default=None,
                        help="extra directory of materials (repeatable)")

    b = sub.add_parser("build", help="run the whole pipeline")
    common(b)
    b.add_argument("--force", action="store_true")
    b.add_argument("--lang", choices=["zh", "en"], default=None)
    b.add_argument("--num", default=None, help="section number, e.g. 3")
    b.set_defaults(func=cmd_build)

    c = sub.add_parser("check", help="re-run the number gate on the edited draft")
    c.add_argument("--out", default="/app/output")
    c.add_argument("--work", default="/app/work")
    c.set_defaults(func=cmd_check)

    r = sub.add_parser("result", help="refresh result.json after edits")
    r.add_argument("--out", default="/app/output")
    r.add_argument("--work", default="/app/work")
    r.add_argument("--status", choices=["success", "partial", "failed"], default=None)
    r.set_defaults(func=cmd_result)

    i = sub.add_parser("inspect", help="list materials and what we can read")
    common(i)
    i.set_defaults(func=cmd_inspect)

    s = sub.add_parser("selftest", help="verify the installation")
    s.set_defaults(func=cmd_selftest, out=None, work=None)

    a = p.parse_args(argv)
    try:
        return a.func(a)
    except KeyboardInterrupt:
        print(json.dumps({"error": "interrupted"}, ensure_ascii=False))
        return 3
    except Exception as exc:  # never surface a traceback to the harness
        import traceback
        print(json.dumps({
            "error": "unhandled", "type": type(exc).__name__, "msg": str(exc),
            "hint": "把该错误与 /app/output/audit.json（若已生成）一并反馈；"
                    "已完成的部分产物仍然有效。",
            "where": traceback.format_exc(limit=3).splitlines()[-2:],
        }, ensure_ascii=False, indent=2))
        return 3
