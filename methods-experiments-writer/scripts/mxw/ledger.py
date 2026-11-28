"""Parameter ledger: one record per canonical key, with every competing
observation kept.  Conflicts are surfaced, never silently resolved.
"""
from __future__ import annotations

from . import lexicon, util

CHANNEL_RANK = {"log": 5, "env": 4, "config": 3, "table": 2, "code": 1, "prose": 0}

# keys where a single scalar is expected and disagreement is meaningful
SCALAR_KINDS = {"num", "dur"}


class Ledger:
    def __init__(self):
        self.params = {}
        self.conflicts = []
        self.versions = {}
        self.environment = {}
        self.splits = []
        self.ratios = []
        self.metric_hits = []
        self.datasets = []

    # -- access ---------------------------------------------------------
    def get(self, key, default=None):
        rec = self.params.get(key)
        if rec is None:
            return default
        return rec["value"]

    def has(self, key):
        return key in self.params and self.params[key]["value"] not in (None, "", "—")

    def numeric(self, key):
        rec = self.params.get(key)
        return rec.get("value_num") if rec else None

    def to_dict(self):
        return dict(
            params={k: dict(v, sources=v["sources"]) for k, v in self.params.items()},
            conflicts=self.conflicts,
            versions=self.versions,
            environment=self.environment,
            splits=self.splits,
            ratios=self.ratios,
            metric_hits=self.metric_hits,
            datasets=self.datasets,
        )


def _norm_raw(s):
    return "".join(ch for ch in str(s).lower() if ch.isalnum())


def _display(obs):
    v = obs["value_raw"]
    if obs["kind"] == "dur" and obs.get("value_num"):
        return util.human_duration(obs["value_num"])
    if obs["key"] in ("train.precision",):
        low = v.lower()
        if low in ("float16", "half", "fp16"):
            return "FP16"
        if low in ("bfloat16", "bf16"):
            return "BF16"
        if low in ("float32", "fp32", "full"):
            return "FP32"
    if obs["key"] == "run.deterministic":
        return "是" if v.lower() in ("true", "1", "yes") else "否"
    return v


def _dedupe_conflicts(conflicts):
    seen, out = set(), []
    for c in conflicts:
        sig = (c["key"], str(c["value_a"]), str(c["value_b"]),
               c.get("source_a"), c.get("source_b"))
        if sig in seen:
            continue
        seen.add(sig)
        out.append(c)
    order = {"conflict": 0, "review": 1}
    out.sort(key=lambda c: (order.get(c["severity"], 9), c["key"]))
    return out


def build(observations, extras, datasets=None):
    led = Ledger()
    led.metric_hits = sorted(extras.get("metric_hits", []),
                             key=lambda x: x["metric"].lower())
    led.splits = extras.get("splits", [])
    led.ratios = extras.get("ratios", [])
    led.environment = extras.get("environment", {})
    led.datasets = datasets or []

    grouped = {}
    for o in observations:
        grouped.setdefault(o["key"], []).append(o)

    for key, obs_list in grouped.items():
        meta = lexicon.meta(key)
        # keep the strongest source but never drop the others
        obs_list.sort(key=lambda o: (-CHANNEL_RANK.get(o["channel"], 0),
                                     -o["confidence"]))
        best = obs_list[0]

        # ---------------- conflict detection ----------------
        if meta["kind"] in SCALAR_KINDS:
            nums = [(o, o.get("value_num")) for o in obs_list if o.get("value_num") is not None]
            base_o, base_v = nums[0] if nums else (None, None)
            for o, v in nums[1:]:
                if base_v is None or util.num_equal(v, base_v, rel=1e-6):
                    continue
                same_name = _norm_raw(o["key_raw"]) == _norm_raw(base_o["key_raw"])
                # a device/config difference under the same canonical key is a
                # real discrepancy; a different raw name may be a legitimately
                # different knob (per-device vs global batch), so it is only a
                # review item — unless one side is prose contradicting a
                # config/log/code value, which is always a hard conflict.
                chans = {base_o["channel"], o["channel"]}
                prose_vs_hard = "prose" in chans and bool(chans & {"log", "config", "env"})
                led.conflicts.append(dict(
                    key=key,
                    severity="conflict" if (same_name or prose_vs_hard) else "review",
                    value_a=base_o["value_raw"], value_b=o["value_raw"],
                    source_a=f'{base_o["source_file"]}#{base_o["locator"]}',
                    source_b=f'{o["source_file"]}#{o["locator"]}',
                    note=("同一参数名在多处取值不一致" if same_name
                          else "正文叙述与配置/日志取值不一致，正文按材料取值改写"
                          if prose_vs_hard else
                          "同义参数在不同来源取值不同，需作者确认口径"),
                    snippet_a=base_o["snippet"], snippet_b=o["snippet"],
                ))

        # ---------------- version special case ----------------
        if key == "env.framework_version":
            for o in obs_list:
                led.versions.setdefault(o["key_raw"].lower(), dict(
                    value=o["value_raw"], source=f'{o["source_file"]}#{o["locator"]}'))
            priority = [k for k in led.versions if k in ("torch", "pytorch", "tensorflow", "jax", "mindspore", "paddle")]
            if priority:
                best = next(o for o in obs_list if o["key_raw"].lower() == priority[0])

        led.params[key] = dict(
            key=key,
            label_zh=meta["label_zh"], label_en=meta["label_en"],
            value=_display(best),
            value_raw=best["value_raw"],
            value_num=best.get("value_num"),
            key_raw=best.get("key_raw", ""),
            unit=meta["unit"],
            kind=meta["kind"],
            element=meta["element"],
            channel=best["channel"],
            confidence=round(best["confidence"], 2),
            source=f'{best["source_file"]}#{best["locator"]}',
            sources=[dict(file=o["source_file"], locator=o["locator"],
                          value=o["value_raw"], channel=o["channel"],
                          snippet=o["snippet"]) for o in obs_list[:6]],
            n_sources=len(obs_list),
            snippet=best["snippet"],
        )

    # derive a total sample count only when every subset is known
    if led.splits and not led.has("data.size"):
        names = [s["subset"].lower().replace("validation", "val") for s in led.splits]
        same_file = len({s["source"] for s in led.splits}) == 1
        if same_file and sorted(names) == ["test", "train", "val"]:
            total = sum(s["size"] for s in led.splits)
            seen = []
            for s in led.splits:
                tag = f'{s["source"]}#{s["locator"]}'
                if tag not in seen:
                    seen.append(tag)
            srcs = "derived ← " + "; ".join(seen)
            led.params["data.size"] = dict(
                key="data.size", label_zh="样本总数", label_en="Total samples",
                value=str(total), value_raw=str(total), value_num=float(total),
                key_raw="split-sum", unit="samples", kind="num",
                element="data", channel="derived",
                confidence=0.7, source=srcs, sources=[], n_sources=len(led.splits),
                snippet="由各子集规模求和得到（derived）", derived=True)

    # split ratio derived from counts
    if led.ratios:
        r = led.ratios[0]
        led.params["data.split"] = dict(
            key="data.split", label_zh="划分比例", label_en="Split ratio",
            value=r["ratio"], value_raw=r["ratio"],
            value_num=None, key_raw="split-ratio", unit="—", kind="str",
            element="data",
            channel=r.get("channel", "table"),
            confidence=0.75 if r.get("channel") != "prose" else 0.55,
            source=f'{r["source"]}#{r["locator"]}',
            sources=[dict(file=r["source"], locator=r["locator"],
                          value=r["ratio"], channel=r.get("channel", "table"),
                          snippet=r["snippet"])],
            n_sources=1, snippet=r["snippet"])
    led.conflicts = _dedupe_conflicts(led.conflicts)
    return led


def table_rows(led, lang="zh", include_missing=True, missing_keys=None):
    """Rows for the parameter table, in canonical display order."""
    order = [k for k in lexicon.TABLE_ORDER if k in led.params]
    order += [k for k in led.params if k not in order]
    rows = []
    for k in order:
        rec = led.params[k]
        rows.append(dict(
            key=k,
            name=rec["label_zh"] if lang == "zh" else rec["label_en"],
            raw=rec["value_raw"] if rec["channel"] != "derived" else rec["value"],
            value=rec["value"],
            unit="—" if rec["kind"] == "dur" else rec["unit"],
            scope=_scope(rec),
            source=rec["source"],
            confidence=rec["confidence"],
            derived=rec.get("derived", False),
        ))
    if include_missing and missing_keys:
        for k in missing_keys:
            m = lexicon.meta(k)
            rows.append(dict(key=k, name=m["label_zh"] if lang == "zh" else m["label_en"],
                             raw="", value="[待确认]", unit=m["unit"],
                             scope="—", source="—", confidence=0.0, derived=False,
                             missing=True))
    return rows


def _scope(rec):
    el = rec.get("element", "params")
    return {"params": "训练", "setup": "实验设置", "data": "数据",
            "method": "模型", "repro": "复现", "baseline": "对照"}.get(el, "训练")
