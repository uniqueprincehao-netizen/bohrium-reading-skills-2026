#!/usr/bin/env python3
"""run_all.py — 一条命令跑完 ingest → lint → build_result → check。

用法:
  python3 run_all.py [--case /input/case.json] [--work /app/work] [--out /app/output]
                     [--lang auto|zh|en] [--strict] [--ingest-only]

行为:
  * 先 ingest（幂等，不覆盖已有台账与草稿）。
  * 若 work/draft.md 仍是模板骨架或为空白，只做 ingest 并打印"下一步清单"，退出码 3。
  * 否则依次跑 lint 与 build_result，最后跑 --check，整体退出码取最差者。

这是给人与 Agent 共用的入口：Agent 只需在写完后调一次，就能拿到完整的
result.json + change_log.md + 机检报告，不必记四条命令。
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run(cmd: list[str], label: str) -> int:
    print(f"\n=== {label} ===", flush=True)
    print("$ " + " ".join(cmd), flush=True)
    try:
        return subprocess.call(cmd)
    except FileNotFoundError:
        print(f"[run_all] 找不到解释器或脚本：{cmd[0]}", file=sys.stderr)
        return 127


def is_skeleton(path: Path) -> bool:
    try:
        t = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return True
    body = t.replace("\n", " ")
    return not t.strip() or ("本注释块后交付" in body) or ("P1 领域锚点" in body)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--work", default="/app/work" if Path("/app").exists() else "./work")
    ap.add_argument("--out", default="/app/output" if Path("/app").exists() else "./output")
    ap.add_argument("--lang", default="auto", choices=["auto", "zh", "en"])
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--ingest-only", action="store_true")
    a = ap.parse_args()

    py = sys.executable or "python3"
    work, out = Path(a.work), Path(a.out)

    rc = run([py, str(HERE / "ingest.py"), "--case", a.case, "--work", str(work),
              "--out", str(out), "--lang", a.lang], "1/3 ingest")
    if rc not in (0, 2):
        return rc

    draft = work / "draft.md"
    if a.ingest_only or is_skeleton(draft):
        print("\n[run_all] 草稿仍是骨架或未创建，停在 ingest。下一步：", flush=True)
        print("  1) 读 work/manifest.json 的 plan 与 materials")
        print("  2) 写 work/evidence_ledger.json（从材料抄事实/数字/图表）")
        print("  3) 写 work/citation_ledger.json（每篇被引工作一行，标 verified）")
        print("  4) 写 work/comparison_matrix.md（2–3 组，每组 ≥2 篇）")
        print("  5) 写 work/gap_derivation.json 与 work/contribution_binding.json")
        print("  6) 写 work/draft.md，然后重跑本命令")
        return 3

    lint_cmd = [py, str(HERE / "lint.py"), "--work", str(work), "--lang", a.lang, "--fix-loop"]
    if a.strict:
        lint_cmd.append("--strict")
    rc_lint = run(lint_cmd, "2/3 lint")
    rc_build = run([py, str(HERE / "build_result.py"), "--work", str(work), "--out", str(out),
                    "--case", a.case], "3/3 build_result")
    rc_check = run([py, str(HERE / "build_result.py"), "--work", str(work), "--out", str(out),
                    "--check"], "check")

    worst = max(rc_lint, rc_build, rc_check)
    print("\n[run_all] 汇总: lint=%s build=%s check=%s -> exit %s" % (rc_lint, rc_build, rc_check, worst))
    if worst != 0:
        print("[run_all] 未全绿：按 lint 的 hint 改，或把问题写进 human_confirmation 并降级 status")
    return worst


if __name__ == "__main__":
    sys.exit(main())
