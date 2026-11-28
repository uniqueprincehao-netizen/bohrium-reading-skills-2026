#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run.py -- 单一入口，按子命令分发；不依赖当前工作目录。

    python3 <skill>/scripts/run.py prepare  --input /input --work /app/work
    python3 <skill>/scripts/run.py assemble --work /app/work --notes /app/work/notes.json \
            --output /app/output --case /input/case.json --task /input/task.md
    python3 <skill>/scripts/run.py verify   --result /app/output/result.json --work /app/work
    python3 <skill>/scripts/run.py selftest

存在的意义：Agent 的工作目录未必是 Skill 目录，直接 `python scripts/prepare.py`
会因相对路径失败。这里统一把脚本目录加入 sys.path，再把参数原样转交。
"""

import os
import runpy
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MAP = {
    "prepare": "prepare.py",
    "assemble": "assemble.py",
    "verify": "verify_result.py",
    "selftest": "selftest.py",
}


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    cmd = sys.argv[1]
    if cmd not in MAP:
        print(f"未知子命令：{cmd}；可用：{', '.join(MAP)}")
        return 2
    sys.path.insert(0, HERE)
    sys.argv = [os.path.join(HERE, MAP[cmd])] + sys.argv[2:]
    runpy.run_path(sys.argv[0], run_name="__main__")
    return 0


if __name__ == "__main__":
    sys.exit(main())
