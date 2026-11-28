"""Element extraction.

Every observation keeps: the raw key, its canonical key, the value as written,
a parsed numeric value when applicable, and a locator that a reviewer can jump
to (file + line, or file + cell).  Nothing enters the ledger without one.
"""
from __future__ import annotations

import json
import csv
import io
import math
import re
from pathlib import Path

from . import lexicon, util
from .util import read_text

CONF = {"log": 0.92, "config": 0.86, "env": 0.9, "table": 0.72,
        "code": 0.60, "prose": 0.40}

KV_RE = re.compile(
    r"^\s{0,8}[-*•]?\s*(?P<k>[A-Za-z_][A-Za-z0-9_.\-/ ]{0,56}?)\s*(?:=|:|：|→|\t)\s*(?P<v>.+?)\s*$")

ARG_RE = re.compile(
    r"""add_argument\(\s*[r]?["'](?P<flag>--?[A-Za-z0-9_\-]+)["'](?P<body>[^)]{0,400})""",
    re.S)
DEFAULT_RE = re.compile(r"""default\s*=\s*(?P<v>[^,)]+)""")
CONST_RE = re.compile(r"^(?P<k>[A-Z][A-Z0-9_]{2,})\s*(?::[^=]+)?=\s*(?P<v>.+?)\s*$")
SEED_RE = re.compile(
    r"(?:manual_seed|set_seed|seed_everything|random_state|np\.random\.seed|"
    r"torch\.manual_seed|tf\.random\.set_seed|setGlobalSeed)\s*\(?\s*=?\s*(?P<v>\d{1,10})")
SHELL_FLAG_RE = re.compile(r"--(?P<k>[A-Za-z0-9_\-]+)[ =](?P<v>[-+]?[\w.\/:]+)")

GPU_RE = re.compile(
    r"\b(NVIDIA\s+[A-Z0-9][A-Z0-9\-]{1,20}(?:-?\d+GB|SXM\d?)?|"
    r"A100(?:-SXM4)?(?:-\d+GB)?|H100(?:-\d+GB)?|V100(?:-\d+GB)?|RTX\s?\d{4}\s?\w*|"
    r"Tesla\s+[A-Z]\d+|Ascend\s?\d+[A-Z]?|MLU\d+|TPU\s?v\d[a-z]?)\b")
CPU_RE = re.compile(r"\b(Intel\s+Xeon[\w\s\-]{0,20}|AMD\s+EPYC[\w\s\-]{0,20}|"
                    r"Intel\(R\)\s+Xeon\(R\)[\w\s\-]{0,20})")
MEM_RE = re.compile(r"\b(\d{1,3}(?:\.\d+)?)\s?(GB|GiB|G)\b(?:\s+(?:of\s+)?(?:GPU\s+)?memory)?")
TIME_RE = re.compile(
    r"(?:total\s+(?:training\s+)?time|wall[\s\-]?clock|elapsed|runtime|耗时|总时长)"
    r"\s*[:=]?\s*(?P<v>[0-9][0-9hmsHMS:.\s]{0,14}(?:\u5c0f\u65f6|\u5206\u949f|\u79d2)?)", re.I)
BEST_RE = re.compile(
    r"(?:best|final|peak)\s*(?:valid|val|dev|test)?\s*(?P<metric>[A-Za-z][\w\-]{1,18})"
    r"\s*[:=]\s*(?P<v>[-+]?0?\.\d+|[-+]?\d+(?:\.\d+)?%?)", re.I)
COMMIT_RE = re.compile(r"\b(?:commit|revision|git\s+sha)\s*[:=# ]\s*([0-9a-f]{7,40})\b", re.I)
# library versions must look like a version (at least one dot), and the library
# name may not sit right after '=' or ':' (that is a device id such as cuda:0)
VERSION_LINE_RE = re.compile(
    r"(?<![A-Za-z0-9_=:])"
    r"\b(torch|pytorch|tensorflow|transformers|jax|numpy|scikit-learn|sklearn|"
    r"cuda|cudnn|python|apex|deepspeed|vllm|xgboost|lightgbm)"
    r"\s*(?:==|=|:|\uff1a|\s)\s*([0-9]+(?:\.[0-9]+)+[0-9A-Za-z.\-+]*)", re.I)
SPLIT_RATIO_RE = re.compile(r"\b(\d{1,2})\s*[:：/]\s*(\d{1,2})\s*[:：/]\s*(\d{1,2})\b")
SPLIT_N_RE = re.compile(
    r"(train|training|val|valid|validation|dev|test|训练|验证|测试)\w*\s*(?:set|split|集)?"
    r"\s*(?:size|count|n)?\s*[:=为]?\s*([\d,]{2,12})", re.I)

PROSE_PATTERNS = [
    (re.compile(r"(?:batch\s*size|批大小|批次大小)(?:of|为|是|[:=])?\s*([\d,]+)", re.I), "train.batch_size"),
    (re.compile(r"(?:learning\s*rate|学习率)(?:of|为|是|[:=])?\s*([0-9.eE\-+]+)", re.I), "train.learning_rate"),
    (re.compile(r"(?:weight\s*decay|权重衰减)(?:of|为|是|[:=])?\s*([0-9.eE\-+]+)", re.I), "train.weight_decay"),
    (re.compile(r"(?:trained|training|训练)(?:for|了|共)?\s*(\d{1,4})\s*(?:epochs?|轮)", re.I), "train.epochs"),
    (re.compile(r"(?:dropout)(?:of|为|是|[:=])?\s*(0?\.\d+)", re.I), "train.dropout"),
    (re.compile(r"(?:seed|种子)(?:of|为|是|[:=])?\s*(\d{1,10})", re.I), "run.seed"),
    (re.compile(r"(?:repeat\w*|run|重复)\D{0,8}(\d{1,3})\s*(?:times|次|runs)", re.I), "run.repetitions"),
]


def _obs(key_raw, value_raw, channel, rel, locator, snippet, unit=None, kind=None):
    key = lexicon.canonicalize(key_raw)
    if key is None:
        return None
    meta = lexicon.meta(key)
    raw = str(value_raw).strip().strip("\"'")
    if raw.lower() in lexicon.NULLISH:
        return None
    num, pct = util.parse_number(raw)
    if num is None and meta["kind"] == "dur":
        num = util.parse_duration(raw)
    if num is None and meta["kind"] in ("num", "dur"):
        m = re.search(r"[-+]?\d+(?:\.\d+)?", raw)
        if m:
            num = float(m.group(0))
    return dict(
        key=key, key_raw=str(key_raw).strip(), channel=channel,
        value_raw=raw,
        value_num=num,
        is_percent=pct,
        unit=unit or meta["unit"],
        kind=meta["kind"],
        source_file=rel, locator=locator, snippet=util.clip(snippet, 140),
        confidence=CONF.get(channel, 0.5),
    )


# --------------------------------------------------------------------------
# config
# --------------------------------------------------------------------------

def _flatten(obj, prefix="", out=None, depth=0):
    out = {} if out is None else out
    if depth > 6:
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            key = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, (dict, list)) and not isinstance(v, str):
                _flatten(v, key, out, depth + 1)
            else:
                out[key] = v
    elif isinstance(obj, list):
        out[prefix] = obj
    else:
        out[prefix] = obj
    return out


def scan_config(text, rel):
    obs = []
    flat = {}
    suffix = Path(rel).suffix.lower()
    if suffix in (".yaml", ".yml", ".json", ".toml"):
        try:
            data = json.loads(text) if suffix == ".json" else util.yaml_load(text)
            if isinstance(data, (dict, list)):
                flat = _flatten(data)
        except Exception:
            flat = {}
    if not flat:
        section = ""
        for i, line in enumerate(text.split("\n"), 1):
            if re.match(r"^\s*\[[^\]]+\]\s*$", line):
                section = line.strip().strip("[]")
                continue
            m = KV_RE.match(line)
            if not m:
                continue
            k = f"{section}.{m.group('k')}" if section else m.group("k")
            flat[k] = m.group("v")
    for k, v in flat.items():
        if isinstance(v, bool):
            v = "true" if v else "false"
        if isinstance(v, (list, dict)):
            v = "; ".join(str(x) for x in v) if isinstance(v, list) else str(v)
        o = _obs(k, v, "config", rel, f"key:{k}", f"{k} = {v}")
        if o:
            obs.append(o)
    return obs


# --------------------------------------------------------------------------
# code
# --------------------------------------------------------------------------

def scan_code(text, rel):
    obs = []
    lines = text.split("\n")
    # argparse defaults: scan the whole text so multi-line signatures keep their
    # true line number (a per-line pass drifted by one and mislabelled snippets)
    for m in ARG_RE.finditer(text):
        flag = m.group("flag").lstrip("-").replace("-", "_")
        dm = DEFAULT_RE.search(m.group("body"))
        if not dm:
            continue
        line_no = text.count("\n", 0, m.start()) + 1
        snippet = lines[line_no - 1] if 0 < line_no <= len(lines) else m.group(0)[:120]
        o = _obs(flag, dm.group("v").strip(), "code", rel, f"L{line_no}", snippet)
        if o:
            obs.append(o)
    for i, line in enumerate(lines, 1):
        m = CONST_RE.match(line)
        if m and not line.lstrip().startswith("#"):
            o = _obs(m.group("k"), m.group("v").rstrip(","), "code", rel,
                     f"L{i}", util.clip(line, 120))
            if o:
                obs.append(o)
        m = SEED_RE.search(line)
        if m:
            o = _obs("seed", m.group("v"), "code", rel, f"L{i}", util.clip(line, 120))
            if o:
                obs.append(o)
        if re.search(r"\.(sh|bash)$", rel) or "python " in line or "torchrun" in line:
            for fm in SHELL_FLAG_RE.finditer(line):
                o = _obs(fm.group("k"), fm.group("v"), "code", rel, f"L{i}", util.clip(line, 120))
                if o:
                    obs.append(o)
        # dtype / device literals
        for pat, key in ((r"torch\.(float16|bfloat16|float32|half)", "precision"),
                         (r"['\"]((?:cuda|cpu|mps)(?::\d+)?)['\"]", "device")):
            lm = re.search(pat, line)
            if lm:
                o = _obs(key, lm.group(1), "code", rel, f"L{i}", util.clip(line, 120))
                if o:
                    obs.append(o)
    return obs


# --------------------------------------------------------------------------
# logs
# --------------------------------------------------------------------------

def scan_log(text, rel):
    obs, extra = [], {}
    lines = text.split("\n")
    for i, line in enumerate(lines, 1):
        if not line.strip():
            continue
        m = KV_RE.match(line)
        if m and "http" not in m.group("v")[:8]:
            o = _obs(m.group("k"), m.group("v"), "log", rel, f"L{i}", line)
            if o:
                obs.append(o)
        for pat, key in ((GPU_RE, "gpu"), (CPU_RE, "cpu")):
            gm = pat.search(line)
            if gm and not any(x["key"] == key for x in obs[-3:] if x["key"]):
                o = _obs(key, gm.group(1).strip(), "log", rel, f"L{i}", line)
                if o:
                    obs.append(o)
        for vm in VERSION_LINE_RE.finditer(line):
            lib = vm.group(1).lower()
            key = "cuda" if lib.startswith("cuda") else ("python" if lib == "python" else "framework_version")
            o = _obs(key, f"{lib} {vm.group(2)}" if key != "cuda" else vm.group(2),
                     "log", rel, f"L{i}", line)
            if o:
                o["key_raw"] = lib
                obs.append(o)
        tm = TIME_RE.search(line)
        if tm:
            secs = util.parse_duration(tm.group("v"))
            if secs:
                o = _obs("runtime", tm.group("v").strip(), "log", rel, f"L{i}", line)
                if o:
                    o["value_num"] = secs
                    o["kind"] = "dur"
                    obs.append(o)
        bm = BEST_RE.search(line)
        if bm:
            extra.setdefault("metric_hits", []).append(
                dict(metric=bm.group("metric"), value=bm.group("v"), source=rel, locator=f"L{i}"))
        cm = COMMIT_RE.search(line)
        if cm:
            o = _obs("commit", cm.group(1), "log", rel, f"L{i}", line)
            if o:
                obs.append(o)
        em = re.search(r"\bepoch\s+(\d+)\s*/\s*(\d+)", line, re.I)
        if em:
            o = _obs("epochs", em.group(2), "log", rel, f"L{i}", line)
            if o:
                obs.append(o)
    return obs, extra


# --------------------------------------------------------------------------
# tables
# --------------------------------------------------------------------------

_ROW_ID = {"model", "method", "baseline", "variant", "算法", "模型", "方法"}
_ROW_CONTEXT = {"split", "subset", "dataset", "seed", "run", "group", "fold", "数据集", "划分", "组别"}
_SCORE_HEADER = re.compile(
    r"(?:(?:train|test|val|validation)[ _-])?(?:accuracy|acc|precision|recall|f1(?:[ _-]score)?|"
    r"macro[ _-]f1|micro[ _-]f1|auc|auroc|ap|map|mae|rmse|mse|loss|score|准确率|召回率|精确率|得分)"
    r"(?:[ _-]?(?:mean|sd|std|平均值))?(?:\s*\(%\))?$", re.I)


def scan_table(text, rel):
    """Keep measurements scoped to their row, including quoted CSV values."""
    if not text.strip():
        return [], []
    first = text.splitlines()[0]
    if first.strip().startswith("|"):
        data = [[v.strip() for v in line.strip().strip("|").split("|")]
                for line in text.splitlines()]
    else:
        data = csv.reader(io.StringIO(text), delimiter="\t" if "\t" in first else ",")
    rows = iter(data)
    header = [h.strip().lstrip("\ufeff") for h in next(rows, [])]
    cols = [h.lower() for h in header]
    id_col = next((i for i, h in enumerate(cols) if h in _ROW_ID), None)
    metrics = [i for i, h in enumerate(cols) if _SCORE_HEADER.fullmatch(h)]
    long_metric = next((i for i, h in enumerate(cols) if h in ("metric", "指标")), None)
    long_value = next((i for i, h in enumerate(cols) if h in ("value", "score", "取值", "数值")), None)
    is_results = id_col is not None and (metrics or (long_metric is not None and long_value is not None))
    obs, measurements = [], []
    for rownum, row in enumerate(rows, 2):
        if len(row) != len(header) or not any(cell.strip(" |-:") for cell in row):
            continue
        if is_results:
            context = {h: row[i].strip() for i, h in enumerate(header) if cols[i] in _ROW_CONTEXT}
            entries = ([(row[long_metric], long_value)] if long_metric is not None and long_value is not None
                       else [(header[i], i) for i in metrics])
            for name, i in entries:
                value = row[i].strip()
                n, _ = util.parse_number(value)
                if n is not None and math.isfinite(n):
                    measurements.append(dict(method=row[id_col].strip(), metric=name.strip(), value=value,
                                             context=context, source=rel, locator=f"row{rownum}:{header[i]}"))
            continue
        for h, c in zip(header, row):
            o = _obs(h, c.strip(), "table", rel, f"row{rownum}", ", ".join(row))
            if o:
                obs.append(o)
    return obs, measurements


# --------------------------------------------------------------------------
# prose (existing manuscript) — claims to cross-check, not to trust
# --------------------------------------------------------------------------

def scan_prose(text, rel):
    obs = []
    for i, line in enumerate(text.split("\n"), 1):
        for pat, key in PROSE_PATTERNS:
            for m in pat.finditer(line):
                o = _obs(key, m.group(1), "prose", rel, f"L{i}", line)
                if o:
                    obs.append(o)
    return obs


# --------------------------------------------------------------------------
# structured extras: splits, hardware, versions, metrics
# --------------------------------------------------------------------------

def scan_splits(records, obs_all):
    """Split ratios and per-subset sizes, with provenance."""
    splits, ratios = [], []
    for rec in records:
        text = rec.get("_text") or ""
        for i, line in enumerate(text.split("\n"), 1):
            for m in SPLIT_RATIO_RE.finditer(line):
                vals = [int(m.group(1)), int(m.group(2)), int(m.group(3))]
                if sum(vals) in (10, 100, 1) or abs(sum(vals) - 100) <= 2 or sum(vals) == 10:
                    ratios.append(dict(ratio=":".join(str(v) for v in vals),
                                       parts=vals, source=rec["rel"],
                                       channel=("prose" if rec["kind"] in ("manuscript", "notes")
                                                else "table"),
                                       locator=f"L{i}", snippet=util.clip(line, 120)))
            for m in SPLIT_N_RE.finditer(line):
                name = m.group(1).lower()
                n = int(m.group(2).replace(",", ""))
                if n < 5:
                    continue
                splits.append(dict(subset=name, size=n, source=rec["rel"],
                                   channel=("prose" if rec["kind"] in ("manuscript", "notes")
                                            else "log"),
                                   locator=f"L{i}", snippet=util.clip(line, 120)))
    dedup = {}
    for s in splits:
        k = (s["subset"], s["size"])
        dedup.setdefault(k, s)
    return list(dedup.values()), ratios


def scan_environment(records):
    env = {}
    for rec in records:
        text = rec.get("_text") or ""
        for line in text.split("\n"):
            gm = GPU_RE.search(line)
            if gm and "gpu" not in env:
                env["gpu"] = dict(value=gm.group(1).strip(), source=rec["rel"], snippet=util.clip(line, 100))
            cm = CPU_RE.search(line)
            if cm and "cpu" not in env:
                env["cpu"] = dict(value=cm.group(1).strip(), source=rec["rel"], snippet=util.clip(line, 100))
            vm = VERSION_LINE_RE.search(line)
            if vm:
                k = vm.group(1).lower()
                env.setdefault(k, dict(value=f"{k} {vm.group(2)}", source=rec["rel"],
                                       snippet=util.clip(line, 100)))
    return env


def run_all(records):
    """Dispatch every readable record to its scanner."""
    obs, extras = [], dict(metric_hits=[], splits=[], ratios=[], environment={})
    for rec in records:
        text = rec.get("_text") or ""
        if not text.strip():
            continue
        kind, rel = rec["kind"], rec["rel"]
        if kind == "env":
            # a requirements/environment file is itself the evidence that an
            # environment manifest exists
            o = _obs("framework", rec["name"], "env", rel, "file", rec["name"])
            if o:
                obs.append(o)
            obs += scan_config(text, rel)
        elif kind == "config":
            obs += scan_config(text, rel)
        elif kind == "code":
            obs += scan_code(text, rel)
        elif kind == "log":
            o, ex = scan_log(text, rel)
            obs += o
            extras["metric_hits"] += ex.get("metric_hits", [])
        elif kind == "table":
            table_obs, scores = scan_table(text, rel)
            obs += table_obs
            extras["metric_hits"] += scores
        elif kind in ("manuscript", "notes", "paper"):
            obs += scan_prose(text, rel)
    splits, ratios = scan_splits(records, obs)
    extras["splits"], extras["ratios"] = splits, ratios
    extras["environment"] = scan_environment(records)
    return obs, extras
