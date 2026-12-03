#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""End-to-end smoke tests for academic-polish.

Three scenarios mirror the three failure types the skill exists for:
  A  an abstract rewritten so hedges and data silently disappear
  B  a manuscript whose core term drifts between sections
  C  a Chinese-to-English grant text that keeps its literal-translation habits

Each scenario runs the real script (ingest/terms/check) in a temp dir and
asserts which rules must fire. Texts are synthetic and deliberately short.

    python3 tests/smoke.py            # exit 0 when all pass
"""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "scripts", "polish.py")


def run(work, *args):
    cmd = [sys.executable, SCRIPT] + list(args) + ["--work", work]
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")


def scenario(name, src, pol, meta, termbase=None, expect_hard=(), expect_soft=(), clean=False):
    work = tempfile.mkdtemp(prefix="polish_")
    try:
        io.open(os.path.join(work, "source.txt"), "w", encoding="utf-8").write(src)
        io.open(os.path.join(work, "polished.md"), "w", encoding="utf-8").write(pol)
        json.dump(meta, io.open(os.path.join(work, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False)
        if termbase:
            io.open(os.path.join(work, "termbase.csv"), "w", encoding="utf-8", newline="").write(termbase)
        proc = run(work, "check")
        rep = json.load(io.open(os.path.join(work, "checks.json"), encoding="utf-8"))
        fired = {f["rule"] for f in rep["flags"]}
        hard = {f["rule"] for f in rep["flags"] if f["severity"] == "hard"}
        missing = [r for r in expect_hard if r not in hard] + [r for r in expect_soft if r not in fired]
        ok = not missing and (not clean or (not hard and proc.returncode == 0))
        print("%-4s %-28s hard=%-2d soft=%-2d rules=%s%s"
              % ("PASS" if ok else "FAIL", name, rep["summary"]["hard"], rep["summary"]["soft"],
                 ",".join(sorted(fired)) or "-",
                 "" if ok else "  MISSING:" + ",".join(missing)))
        return ok
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main():
    results = []

    # A. hedges + numbers stripped by a full rewrite
    a_src = ("Deep learning may improve lesion detection in medical imaging. "
             "We analysed 1,248 images from 3 hospitals and obtained an AUC of 0.91 (95% CI 0.88-0.94) [12]. "
             "The improvement was modest and requires validation in a larger sample.")
    a_bad = ("Deep learning improves lesion detection in medical imaging. "
             "We analysed 1,248 images from 3 hospitals and obtained an AUC of 0.91. "
             "The improvement proves that the method is superior.")
    results.append(scenario(
        "A hedge/number loss (en)", a_src, a_bad,
        {"case_id": "A", "source_lang": "en", "target_lang": "en", "genre": "journal_abstract_en",
         "contract_fields": []},
        expect_hard=["R1", "R2", "R4"]))

    # A'. a faithful minimal edit must NOT raise hard flags
    a_good = ("Deep learning may improve lesion detection in medical imaging. "
              "We analysed 1,248 images from 3 hospitals and obtained an AUC of 0.91 (95% CI 0.88-0.94) [12]. "
              "The improvement was modest and requires validation in a larger sample.")
    results.append(scenario(
        "A' faithful edit passes", a_src, a_good,
        {"case_id": "A2", "source_lang": "en", "target_lang": "en", "genre": "journal_abstract_en",
         "contract_fields": []}, clean=True))

    # B. term drift between sections
    b_src = ("## 1 引言\n网络韧性是风险扰动下运输系统维持功能的能力。\n\n"
             "## 2 方法\n本文用抗毁性指标衡量网络韧性，并以网络韧性下降幅度作为输出。")
    b_bad = ("## 1 引言\n网络韧性是风险扰动下运输系统维持功能的能力。\n\n"
             "## 2 方法\n本文用抗毁性指标衡量抗毁性，并以抗毁性下降幅度作为输出。")
    results.append(scenario(
        "B term drift (zh)", b_src, b_bad,
        {"case_id": "B", "source_lang": "zh", "target_lang": "zh", "genre": "journal_section",
         "contract_fields": []},
        termbase="canonical,variants,abbr,definition,note\n网络韧性,抗毁性,,,全文统一\n",
        expect_hard=["R6"]))

    # C. Chinese source translated into Chinglish, one clause left untranslated
    c_src = ("随着新能源产业的快速发展，供应链优化具有重要意义。本文主要研究了中欧班列的风险传播，"
             "对3条走廊的1,286条运单进行了分析。结果表明，延误风险可能沿走廊传导。")
    c_bad = ("With the rapid development of the new energy industry, the optimization of the supply chain "
             "has important significance. This paper mainly studies the risk propagation of the China-Europe "
             "Railway Express, and make an analysis of 1,286 waybills of 3 corridors. The results show that "
             "the delay risk may be transmitted along the corridor. 但仍需进一步验证。")
    results.append(scenario(
        "C chinglish + residue (zh->en)", c_src, c_bad,
        {"case_id": "C", "source_lang": "zh", "target_lang": "en", "genre": "grant_proposal",
         "contract_fields": []},
        expect_hard=["R15"], expect_soft=["R11"]))

    # D. a corrupted formula must be caught even when prose looks fine
    d_src = "模型为 $y=ax+b$ ，样本量 $n=32$ ，见式\\eqref{eq:1}。"
    d_bad = "模型为 $y=ax$ ，样本量 $n=32$ ，见式\\eqref{eq:1}。"
    results.append(scenario(
        "D protected math changed", d_src, d_bad,
        {"case_id": "D", "source_lang": "zh", "target_lang": "zh", "genre": "journal_section",
         "contract_fields": []},
        expect_hard=["R0"]))

    results.append(scenario(
        "F swapped group durations",
        "Group A required 12 min. Group B required 24 min.",
        "Group A required 24 min. Group B required 12 min.",
        {"source_lang": "en", "target_lang": "en"}, expect_hard=["R1"]))
    results.append(scenario(
        "G changed sign/comparison",
        "The change was −3 kg. The comparison yielded P < 0.05.",
        "The change was 3 kg. The comparison yielded P > 0.05.",
        {"source_lang": "en", "target_lang": "en"}, expect_hard=["R1"]))

    print("\n%d/%d scenarios passed" % (sum(results), len(results)))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
