#!/usr/bin/env python3
"""Entry point.  Usage:
    python scripts/mxw.py build --case /input/case.json --task /input/task.md
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mxw.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
