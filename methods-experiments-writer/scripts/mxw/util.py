"""Shared helpers for the methods/experiments writing toolkit.

No third-party dependency except optional PyYAML (a tiny fallback parser is
provided so the toolkit runs on a bare Python 3.8+ image).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

# --------------------------------------------------------------------------
# text IO
# --------------------------------------------------------------------------

TEXT_EXT = {
    ".md", ".markdown", ".txt", ".rst", ".tex", ".json", ".yaml", ".yml",
    ".toml", ".ini", ".cfg", ".conf", ".env", ".py", ".sh", ".bash", ".js",
    ".ts", ".csv", ".tsv", ".log", ".out", ".err", ".sql", ".ipynb",
}

ENCODINGS = ("utf-8-sig", "utf-8", "gb18030", "latin-1")


def read_text(path, limit_chars=None):
    """Read a text file with a tolerant encoding fallback chain."""
    p = Path(path)
    raw = p.read_bytes()
    if limit_chars:
        raw = raw[: limit_chars * 4]
    for enc in ENCODINGS:
        try:
            txt = raw.decode(enc)
            return txt.replace("\r\n", "\n").replace("\r", "\n")
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def write_text(path, text):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return p


def sha256_file(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            b = fh.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()[:16]


def now_iso():
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%dT%H:%M:%S%z")


# --------------------------------------------------------------------------
# numbers
# --------------------------------------------------------------------------

# A numeral that is *not* glued to an identifier (A100, v2.1, ResNet-50, 3x)
# and not the first half of a dotted version (2.1.0 -> 2.1 is rejected).
NUM_RE = re.compile(
    r"(?<![A-Za-z0-9_.\-])"
    r"(?P<num>[-+]?(?:\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?)"
    r"(?!\.\d)"
    r"(?P<pct>\s?%)?"
    r"(?![\w])"
)

ANGLE_RE = re.compile(r"(?<![A-Za-z0-9])[-+]?\d+(?:\.\d+)?\s?°")

DURATION_RE = re.compile(
    r"(?:(?P<h>\d+)\s*(?:h|hr|hrs|hour|hours|小时))?"
    r"\s*(?:(?P<m>\d+)\s*(?:m|min|mins|minute|minutes|分))?"
    r"\s*(?:(?P<s>\d+(?:\.\d+)?)\s*(?:s|sec|secs|second|seconds|秒))?",
    re.I,
)


def parse_number(text):
    """Parse a numeral token to (float, is_percent). Returns (None, False)."""
    if text is None:
        return None, False
    s = str(text).strip().replace(",", "").replace(" ", "")
    pct = s.endswith("%")
    s = s.rstrip("%")
    try:
        v = float(s)
    except ValueError:
        return None, False
    if pct:
        v = v / 100.0
    return v, pct


def fmt_number(v):
    """Stable, minimal representation used for tables and prose."""
    if v is None:
        return "—"
    if abs(v) >= 1000 and float(v).is_integer():
        return f"{int(v)}"
    if v != 0 and (abs(v) < 1e-3 or abs(v) >= 1e6):
        mant, exp = f"{v:.6e}".split("e")
        mant = mant.rstrip("0").rstrip(".")
        return f"{mant}e{int(exp)}"
    s = f"{v:.6f}".rstrip("0").rstrip(".")
    return s if s not in ("", "-0") else "0"


def num_equal(a, b, rel=1e-6, abs_tol=1e-9):
    if a is None or b is None:
        return False
    return abs(a - b) <= max(abs_tol, rel * max(abs(a), abs(b)))


def parse_duration(text):
    """'2h13m', '2:13:41', '8034s' -> seconds (float) or None."""
    if not text:
        return None
    t = str(text).strip()
    m = re.fullmatch(r"(\d+):(\d{1,2}):(\d{1,2}(?:\.\d+)?)", t)
    if m:
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    m = re.fullmatch(r"(\d+):(\d{1,2})", t)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2))
    total = 0.0
    found = False
    for mm in DURATION_RE.finditer(t):
        g = mm.groupdict()
        if g["h"]:
            total += int(g["h"]) * 3600
            found = True
        if g["m"]:
            total += int(g["m"]) * 60
            found = True
        if g["s"]:
            total += float(g["s"])
            found = True
    if found:
        return total
    m = re.fullmatch(r"(\d+(?:\.\d+)?)", t)
    if m:
        return float(m.group(1))
    return None


def human_duration(seconds):
    if seconds is None:
        return "—"
    s = int(round(seconds))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    if h:
        return f"{h} h {m:02d} min"
    if m:
        return f"{m} min {sec:02d} s"
    return f"{sec} s"


# --------------------------------------------------------------------------
# small utilities
# --------------------------------------------------------------------------

def slugify(text, maxlen=64):
    s = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "-", str(text)).strip("-")
    return (s[:maxlen] or "item").lower()


def clip(text, n=160):
    t = re.sub(r"\s+", " ", str(text)).strip()
    return t if len(t) <= n else t[: n - 1] + "…"


def jdump(obj, path, indent=2):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as stage:
        pending = Path(stage) / path.name
        write_text(pending, json.dumps(obj, ensure_ascii=False, indent=indent) + "\n")
        os.replace(pending, path)


def jload(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def line_of_offset(text, offset):
    return text.count("\n", 0, offset) + 1


def rel_to(path, root):
    try:
        rel = str(Path(path).resolve().relative_to(Path(root).resolve()))
    except Exception:
        rel = str(path)
    return rel.replace("\\", "/")


def detect_lang(text):
    """Rough zh/en detector used to keep the deliverable in the case language."""
    if not text:
        return "en"
    zh = len(re.findall(r"[\u4e00-\u9fff]", text))
    en = len(re.findall(r"[A-Za-z]", text))
    if zh == 0:
        return "en"
    return "zh" if zh * 3 >= en else "en"


def ensure_dir(p):
    Path(p).mkdir(parents=True, exist_ok=True)
    return Path(p)


def yaml_load(text):
    if text.lstrip().startswith(("{", "[")):
        try:
            return json.loads(text)
        except ValueError:
            pass
    try:
        import yaml  # type: ignore
        return yaml.safe_load(text)
    except Exception:
        return _mini_yaml(text)


def _mini_yaml(text):
    """Extremely small YAML subset parser (nested maps + scalars).

    Only used when PyYAML is unavailable; documented as a degraded path.
    """
    lines = [(len(line) - len(line.lstrip()), line.strip())
             for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    if not lines:
        return {}

    def block(index, indent):
        is_list = lines[index][1].startswith("- ")
        result = [] if is_list else {}
        while index < len(lines) and lines[index][0] == indent:
            item = lines[index][1]
            index += 1
            if is_list:
                if not item.startswith("- "):
                    break
                item = item[2:].strip()
                if not re.match(r"[^:]+:\s|[^:]+:$", item):
                    result.append(_scalar(item))
                    continue
                record = {}
                result.append(record)
            else:
                record = result
            key, sep, val = item.partition(":")
            if not sep:
                continue
            if not val.strip() and index < len(lines) and lines[index][0] > indent:
                record[key.strip()], index = block(index, lines[index][0])
            else:
                record[key.strip()] = _scalar(val.strip())
            if is_list and index < len(lines) and lines[index][0] > indent:
                fields, index = block(index, lines[index][0])
                if isinstance(fields, dict):
                    record.update(fields)
        return result, index

    return block(0, lines[0][0])[0]


def _scalar(v):
    v = v.strip().strip("\"'")
    low = v.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "none", "~", ""):
        return None
    try:
        if re.fullmatch(r"[-+]?\d+", v):
            return int(v)
        if re.fullmatch(r"[-+]?\d*\.\d+(?:[eE][-+]?\d+)?", v):
            return float(v)
    except Exception:
        pass
    return v


def environ_snapshot():
    keys = ("CUDA_VISIBLE_DEVICES", "OMP_NUM_THREADS", "PYTHONHASHSEED")
    return {k: os.environ.get(k) for k in keys if os.environ.get(k)}
