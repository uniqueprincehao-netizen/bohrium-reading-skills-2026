"""Section composer.

Prose is assembled from ledger values through slots, never from free-typed
numbers.  A slot that cannot be resolved becomes an explicit marker and is
recorded, so the draft is always *complete and honest* rather than smooth and
invented.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import lexicon, util

SLOT_RE = re.compile(r"\{\{(p|case|ctx):([A-Za-z0-9_.\-]+)\}\}")


class Renderer:
    def __init__(self, led, ctx, brief, case, lang="zh"):
        self.led = led
        self.ctx = ctx or {}
        self.brief = brief or {}
        self.case = case
        self.lang = lang
        self.unresolved = []          # (slot, label, section)
        self.used_keys = set()
        self.conflicted = {c["key"] for c in led.conflicts if c["severity"] == "conflict"}

    # ------------------------------------------------------------------
    def val(self, key, section=""):
        """Render a parameter value, or a visible placeholder + record it."""
        rec = self.led.params.get(key)
        if rec and key not in self.conflicted and rec["value"] not in (None, ""):
            self.used_keys.add(key)
            return rec["value"]
        self.unresolved.append(dict(slot=f"p:{key}",
                                    label=lexicon.label(key, self.lang),
                                    section=section))
        return ("［待确认：%s］" % lexicon.label(key, "zh")) if self.lang == "zh" \
            else ("[TBC: %s]" % lexicon.label(key, "en"))

    def raw(self, key, section=""):
        rec = self.led.params.get(key)
        if rec:
            self.used_keys.add(key)
            return rec["value_raw"]
        return self.val(key, section)

    def has(self, key):
        return self.led.has(key)

    def expand(self, text, section=""):
        def sub(m):
            ns, key = m.group(1), m.group(2)
            if ns == "p":
                return self.val(key, section)
            if ns == "case":
                return str(getattr(self.case, key, "") or "")
            return str(self.ctx.get(key, ""))
        return SLOT_RE.sub(sub, text)


# --------------------------------------------------------------------------
# markdown helpers
# --------------------------------------------------------------------------

def md_table(headers, rows, aligns=None):
    aligns = aligns or ["---"] * len(headers)
    out = ["| " + " | ".join(headers) + " |",
           "|" + "|".join(aligns) + "|"]
    for r in rows:
        out.append("| " + " | ".join("" if c is None else str(c).replace("\n", " ")
                                     .replace("|", "\\|") for c in r) + " |")
    return "\n".join(out)


def _clean(rows):
    return [[("" if c is None else str(c)) for c in r] for r in rows]


SECTION_WORDS = ("方法", "实验", "结果", "引言", "讨论", "摘要", "参考文献",
                 "method", "experiment", "result", "introduction", "abstract",
                 "discussion", "reference", "appendix")


def _topic(t, lang="zh"):
    """A section heading picked up as the paper title would read as nonsense."""
    t = (t or "").strip().strip("#").strip()
    if not t or any(w in t.lower() for w in SECTION_WORDS) or len(t) < 3:
        return "目标任务" if lang == "zh" else "the target task"
    return t


# --------------------------------------------------------------------------
# body
# --------------------------------------------------------------------------

def build_body(r: Renderer, num="3"):
    if r.lang == "zh":
        return _body_zh(r, num)
    return _body_en(r, num)


def _measurements(r):
    if not r.led.metric_hits:
        return ""
    zh = r.lang == "zh"
    header = (["方法", "条件", "指标", "记录值", "来源"] if zh else
              ["Method", "Conditions", "Metric", "Recorded value", "Source"])
    rows = [[m.get("method", "—"), ", ".join(f"{k}={v}" for k, v in m.get("context", {}).items()),
             m["metric"], m["value"], f'{m["source"]}#{m["locator"]}'] for m in r.led.metric_hits]
    return md_table(header, rows)


def _step_rows(r):
    steps = r.ctx.get("steps") or []
    rows = []
    for i, s in enumerate(steps, 1):
        rows.append([s.get("id") or f"S{i}",
                     s.get("input") or "［待确认］",
                     s.get("operation") or "［待确认］",
                     s.get("output") or "［待确认］",
                     s.get("decision") or "—", s.get("source") or "—"])
    return rows


def _body_zh(r, num):
    L = []
    add = L.append
    title = r.brief.get("section_title") or "方法与实验"
    add(f"# {num} {title}\n")
    add("> 说明：本节所有数值均可回溯到材料（见附录 B 的事实—来源映射表）；"
        "标注「［待确认：…］」处为材料未覆盖、需作者补充的内容。\n")

    # ---------------- overview ----------------
    add(f"## {num}.1 方法概览\n")
    topic = _topic(r.ctx.get("topic"), r.lang)
    steps = r.ctx.get("steps") or []
    if r.has("model.name"):
        lead = (f"本文以 {r.val('model.name')} 为基础模型，围绕{topic}构建"
                if topic not in ("目标任务",) else
                f"本文以 {r.val('model.name')} 为基础模型，构建")
        add(lead + "从输入到预测的完整处理与训练流程。")
    else:
        add(f"本文构建处理与训练流程（方法名称［待确认］），围绕{topic}展开。")
    if steps:
        names = "、".join(s.get("name") or s.get("id") or f"步骤{i}"
                         for i, s in enumerate(steps, 1))
        add(f"整个流程分为 {len(steps)} 个阶段：{names}。各阶段的输入、操作、输出与判断条件"
            f"在 {num}.3 中逐条给出，以免把多步操作压缩为一句概括。\n")
    else:
        add(f"（流程的阶段划分［待确认］；{num}.3 给出待填写的步骤表。）\n")

    # ---------------- data ----------------
    add(f"## {num}.2 数据\n")
    add(f"### {num}.2.1 数据集\n")
    if r.has("data.name"):
        s = f"实验使用 {r.val('data.name')}"
        s += f"（版本 {r.val('data.version')}）" if r.has("data.version") else "（版本［待确认］）"
        s += f"，共 {r.val('data.size')} 条样本。" if r.has("data.size") else "，样本总量［待确认］。"
        add(s)
    else:
        add("实验所用数据集名称［待确认］，样本总量［待确认］。")
    dss = r.led.datasets
    if len(dss) > 1:
        add("除主数据集外，材料中还出现：" + "、".join(d["name"] for d in dss[:6]) +
            "；其用途与是否参与训练［待确认］。")
    if r.has("data.license"):
        add(f"数据许可与获取方式为 {r.val('data.license')}。")
    else:
        add("数据许可与获取方式［待确认］。")
    add("")

    add(f"### {num}.2.2 预处理\n")
    if r.has("data.preprocess"):
        add(f"材料记录的预处理为 {r.val('data.preprocess')}。")
    else:
        add("预处理的具体操作与顺序［待确认］；在补齐之前，本节的复现步骤不完整。")
        r.unresolved.append(dict(slot="p:data.preprocess", label="预处理", section="data"))
    add("")

    add(f"### {num}.2.3 数据划分\n")
    if r.has("data.split"):
        add(f"数据按 {r.val('data.split')}（训练:验证:测试）的比例划分为训练集、验证集与测试集。")
    else:
        add("训练/验证/测试的划分比例［待确认］。")
    if r.led.splits:
        det = "，".join(f"{s['subset']} {s['size']}" for s in r.led.splits[:4])
        add(f"各子集规模为 {det}（来源：{r.led.splits[0]['source']}）。")
    if r.has("data.split_seed"):
        add(f"材料记录的划分种子为 {r.val('data.split_seed')}。")
    else:
        add("划分所用随机种子［待确认］；若划分为固定文件列表，请注明「无需种子」。")
    add("")

    # ---------------- steps ----------------
    add(f"## {num}.3 方法步骤\n")
    add(f"### {num}.3.1 步骤总览\n")
    rows = _step_rows(r)
    if rows:
        add("")
        add(md_table(["步骤", "输入", "操作", "输出", "判断条件", "来源"], _clean(rows)))
    else:
        add("> ［待补］未从材料中抽取出可执行的步骤序列。请按 S1…Sn 填写下表；"
            "每步必须写明输入、操作、输出，含分支的步骤还需给出判断条件。\n")
        add(md_table(["步骤", "输入", "操作", "输出", "判断条件"],
                     [["S1", "", "", "", ""], ["S2", "", "", "", ""], ["S3", "", "", "", ""]]))
    add("")

    add(f"### {num}.3.2 各步说明\n")
    if steps:
        for i, s in enumerate(steps, 1):
            sid = s.get("id") or f"S{i}"
            add(f"**{sid}　{s.get('name') or ''}**  "
                f"输入为 {s.get('input') or '［待确认］'}；"
                f"执行 {s.get('operation') or '［待确认］'}；"
                f"输出 {s.get('output') or '［待确认］'}。"
                + (f"判断条件：{s['decision']}。" if s.get("decision") else ""))
            add("")
    else:
        add(f"各步说明随 {num}.3.1 一并补充。")
    add("")

    # ---------------- training ----------------
    add(f"## {num}.4 训练设置\n")
    parts = []
    if r.has("train.optimizer"):
        parts.append(f"优化器为 {r.val('train.optimizer')}")
    if r.has("train.learning_rate"):
        parts.append(f"学习率 {r.val('train.learning_rate')}")
    if r.has("train.weight_decay"):
        parts.append(f"权重衰减 {r.val('train.weight_decay')}")
    if r.has("train.batch_size"):
        parts.append(f"批大小 {r.val('train.batch_size')}")
    if r.has("train.grad_accum"):
        parts.append(f"梯度累积 {r.val('train.grad_accum')} 步")
    if parts:
        add("，".join(parts) + "。")
    else:
        add("优化器与主要超参数［待确认］。")
    if r.has("train.epochs"):
        epoch_s = f"训练固定 {r.val('train.epochs')} 轮"
    elif r.has("train.max_steps"):
        epoch_s = f"训练固定 {r.val('train.max_steps')} 步"
    else:
        epoch_s = "训练轮数/最大步数［待确认］"
    if r.has("train.early_stopping"):
        add(epoch_s + f"，材料记录的早停设置为 {r.val('train.early_stopping')}。")
    else:
        add(epoch_s + "；早停设置未报告。")
    if r.has("train.scheduler"):
        warm = ""
        if r.has("train.warmup"):
            raw = (r.led.params.get("train.warmup") or {}).get("key_raw", "")
            warm = (f"，预热比例为 {r.val('train.warmup')}" if "ratio" in raw.lower()
                    else f"，预热 {r.val('train.warmup')}")
        add(f"学习率调度采用 {r.val('train.scheduler')}{warm}。")
    if r.has("train.precision"):
        add(f"数值精度为 {r.val('train.precision')}。")
    if r.has("train.clip_grad"):
        add(f"梯度裁剪阈值 {r.val('train.clip_grad')}。")
    add("")
    add(f"随机性控制：主实验随机种子为 {r.val('run.seed')}；"
        f"每个配置重复 {r.val('run.repetitions')} 次。"
        if (r.has("run.seed") and r.has("run.repetitions")) else
        f"随机性控制：随机种子 {r.val('run.seed')}，重复次数 {r.val('run.repetitions')}。")
    add("")

    # ---------------- evaluation ----------------
    add(f"## {num}.5 评价协议\n")
    if r.has("eval.metrics"):
        add(f"评价指标为 {r.val('eval.metrics')}。")
    else:
        add("指标按下表所列。" if r.led.metric_hits else "评价指标［待确认］。")
    if r.has("eval.protocol"):
        add(f"模型选择与评估按以下协议执行：{r.val('eval.protocol')}。")
    else:
        add("模型选择标准与测试集使用方式［待确认］。")
    add(_measurements(r))
    add("")

    # ---------------- baselines ----------------
    add(f"## {num}.6 对照实验\n")
    bases = r.ctx.get("baselines") or []
    if bases:
        add("所列对照方法的版本、评估条件与调参预算如下。")
        add("")
        rows = [[b.get("name", ""), b.get("version") or "［待确认］",
                 b.get("budget") or "［待确认］", b.get("metric") or r.val("eval.metrics"),
                 b.get("n_runs") or "［待确认］", b.get("dispersion") or "［待确认］"]
                for b in bases]
        add(md_table(["方法", "版本/权重", "预算匹配", "指标", "运行次数", "离散度"], _clean(rows)))
    else:
        add("结果表已列出记录到的方法。版本、运行次数与可比条件仍待核实。" if r.led.metric_hits else "对照方法清单［待确认］。")
        add(md_table(["方法", "版本/权重", "预算匹配", "指标", "运行次数", "离散度"],
                     [["［待确认］", "", "", "", "", ""]]))
    add("")
    add("显著性：若报告方法间差异，需给出重复次数、离散度与检验方法；"
        "仅报单次最优值不足以支持比较结论。\n")

    # ---------------- implementation ----------------
    add(f"## {num}.7 实现细节\n")
    impl = []
    if r.has("env.gpu"):
        g = r.val("env.gpu")
        if r.has("env.gpu_count"):
            g += f" × {r.val('env.gpu_count')}"
        impl.append(f"训练在 {g} 上完成")
    else:
        impl.append("训练硬件［待确认］")
    if r.has("env.framework_version"):
        impl.append(f"框架为 {r.val('env.framework_version')}")
    if r.has("env.cuda"):
        impl.append(f"CUDA {r.val('env.cuda')}")
    if r.has("env.python"):
        impl.append(f"Python {r.val('env.python')}")
    if r.has("model.params"):
        impl.append(f"模型参数量 {r.val('model.params')}")
    add("；".join(impl) + "。")
    if r.has("repro.runtime"):
        add(f"单次完整训练耗时约 {r.val('repro.runtime')}。")
    add("")

    # ---------------- repro ----------------
    add(f"## {num}.8 可复现性清单\n")
    add(md_table(["项目", "内容", "来源"], _clean([
        ["代码版本", r.val("repro.commit") if r.has("repro.commit") else "［待确认］",
         r.led.params.get("repro.commit", {}).get("source", "—")],
        ["依赖清单", r.val("env.framework") if r.has("env.framework") else "［待确认］",
         r.led.params.get("env.framework", {}).get("source", "—")],
        ["框架版本", r.val("env.framework_version") if r.has("env.framework_version") else "［待确认］",
         r.led.params.get("env.framework_version", {}).get("source", "—")],
        ["数据获取", r.val("data.license") if r.has("data.license") else "［待确认］",
         r.led.params.get("data.license", {}).get("source", "—")],
        ["启动命令", r.val("repro.command") if r.has("repro.command") else "［待确认］",
         r.led.params.get("repro.command", {}).get("source", "—")],
        ["随机种子", r.val("run.seed"), r.led.params.get("run.seed", {}).get("source", "—")],
        ["重复次数", r.val("run.repetitions"), r.led.params.get("run.repetitions", {}).get("source", "—")],
    ])))
    add("")
    if r.has("repro.command"):
        add("复现命令：\n\n```bash\n" + str(r.val("repro.command")) + "\n```\n")

    # ---------------- limitations ----------------
    add(f"## {num}.9 限制条件\n")
    lims = r.ctx.get("limitations") or []
    if lims:
        for i, x in enumerate(lims, 1):
            add(f"{i}. {x}")
    else:
        add("限制条件［待确认］：需给出该方法的具体失效场景（数据规模、分布偏移、长尾类别、"
            "跨域迁移等），并说明在这些场景下指标下降的方向与量级；"
            "泛泛的「未来将进一步提升性能」不属于限制条件。")
    add("")
    return "\n".join(L)


def _body_en(r, num):
    L = []
    add = L.append
    title = r.brief.get("section_title") or "Method and Experimental Setup"
    add(f"# {num} {title}\n")
    add("> Every number below traces to a material file (see the fact-to-source map in "
        "Appendix B). Items marked [TBC: ...] are not covered by the materials and need "
        "author input.\n")

    add(f"## {num}.1 Overview\n")
    topic = _topic(r.ctx.get("topic"), r.lang)
    steps = r.ctx.get("steps") or []
    if r.has("model.name"):
        add(f"The method builds on {r.val('model.name')} and forms a complete "
            f"processing and training pipeline for {topic}.")
    else:
        add(f"The method forms a processing and training pipeline for {topic} "
            f"(method name [TBC]).")
    if steps:
        names = ", ".join(s.get("name") or s.get("id") or f"step {i}"
                          for i, s in enumerate(steps, 1))
        add(f"The pipeline runs through {len(steps)} stages: {names}. "
            f"Section {num}.3 gives the input, operation, output and decision "
            f"condition of each stage, so that no multi-step operation is collapsed "
            f"into a single sentence.\n")
    else:
        add(f"The stage decomposition is [TBC]; Section {num}.3 provides the step "
            f"table to be filled in.\n")

    add(f"## {num}.2 Data\n")
    add(f"### {num}.2.1 Datasets\n")
    if r.has("data.name"):
        s = f"We use {r.val('data.name')}"
        s += f" (version {r.val('data.version')})" if r.has("data.version") else " (version [TBC])"
        s += f", comprising {r.val('data.size')} samples." if r.has("data.size") else ", with [TBC] samples."
        add(s)
    else:
        add("The dataset name is [TBC] and its size is [TBC].")
    if r.has("data.license"):
        add(f"Licence and access: {r.val('data.license')}.")
    else:
        add("Licence and access route: [TBC].")
    add("")

    add(f"### {num}.2.2 Preprocessing\n")
    if r.has("data.preprocess"):
        add(f"Recorded preprocessing: {r.val('data.preprocess')}.")
    else:
        add("The preprocessing operations and their order are [TBC]; until supplied, the "
            "reproduction steps in this section are incomplete.")
    add("")

    add(f"### {num}.2.3 Splits\n")
    if r.has("data.split"):
        add(f"Data are partitioned into training, validation and test subsets at a ratio "
            f"of {r.val('data.split')} (train:validation:test).")
    else:
        add("The train/validation/test ratio is [TBC].")
    if r.led.splits:
        det = "; ".join(f"{s['subset']} {s['size']}" for s in r.led.splits[:4])
        add(f"Subset sizes: {det} (source: {r.led.splits[0]['source']}).")
    if r.has("data.split_seed"):
        add(f"The recorded split seed is {r.val('data.split_seed')}.")
    else:
        add("The seed used for splitting is [TBC]; if splits are fixed file lists, state "
            "that no seed is involved.")
    add("")

    add(f"## {num}.3 Method and Steps\n")
    add(f"### {num}.3.1 Step overview\n")
    rows = _step_rows(r)
    if rows:
        add("")
        add(md_table(["Step", "Input", "Operation", "Output", "Decision", "Source"], _clean(rows)))
    else:
        add("> [TBC] No executable step sequence could be extracted. Fill in S1..Sn below; "
            "each step needs an input, an operation and an output, plus a decision "
            "condition where the step branches.\n")
        add(md_table(["Step", "Input", "Operation", "Output", "Decision"],
                     [["S1", "", "", "", ""], ["S2", "", "", "", ""], ["S3", "", "", "", ""]]))
    add("")
    add(f"### {num}.3.2 Step details\n")
    if steps:
        for i, s in enumerate(steps, 1):
            sid = s.get("id") or f"S{i}"
            add(f"**{sid} {s.get('name') or ''}.** Input: {s.get('input') or '[TBC]'}. "
                f"Operation: {s.get('operation') or '[TBC]'}. "
                f"Output: {s.get('output') or '[TBC]'}."
                + (f" Decision: {s['decision']}." if s.get("decision") else ""))
            add("")
    else:
        add(f"Step details follow the table in {num}.3.1.")
    add("")

    add(f"## {num}.4 Training setup\n")
    parts = []
    if r.has("train.optimizer"):
        parts.append(f"optimiser {r.val('train.optimizer')}")
    if r.has("train.learning_rate"):
        parts.append(f"learning rate {r.val('train.learning_rate')}")
    if r.has("train.weight_decay"):
        parts.append(f"weight decay {r.val('train.weight_decay')}")
    if r.has("train.batch_size"):
        parts.append(f"batch size {r.val('train.batch_size')}")
    if r.has("train.grad_accum"):
        parts.append(f"gradient accumulation {r.val('train.grad_accum')} steps")
    add(("We train with " + ", ".join(parts) + ".") if parts
        else "The optimiser and main hyper-parameters are [TBC].")
    if r.has("train.epochs"):
        epoch_s = f"Training runs for {r.val('train.epochs')} epochs"
    elif r.has("train.max_steps"):
        epoch_s = f"Training runs for {r.val('train.max_steps')} steps"
    else:
        epoch_s = "The number of epochs or maximum steps is [TBC]"
    if r.has("train.early_stopping"):
        add(epoch_s + f". Recorded early-stopping setting: {r.val('train.early_stopping')}.")
    else:
        add(epoch_s + ". Early stopping is undocumented.")
    if r.has("train.scheduler"):
        warm = ""
        if r.has("train.warmup"):
            raw = (r.led.params.get("train.warmup") or {}).get("key_raw", "")
            warm = (f" with a warm-up ratio of {r.val('train.warmup')}"
                    if "ratio" in raw.lower() else f" with {r.val('train.warmup')} warm-up")
        add(f"The learning-rate schedule is {r.val('train.scheduler')}{warm}.")
    if r.has("train.precision"):
        add(f"Numerical precision: {r.val('train.precision')}.")
    add("")
    add(f"Each configuration is run {r.val('run.repetitions')} times with seed "
        f"{r.val('run.seed')}."
        if (r.has("run.seed") and r.has("run.repetitions")) else
        f"Seed: {r.val('run.seed')}; repetitions: {r.val('run.repetitions')}.")
    add("")

    add(f"## {num}.5 Evaluation protocol\n")
    add(f"Metrics: {r.val('eval.metrics')}." if r.has("eval.metrics")
        else "Recorded metrics are listed below." if r.led.metric_hits else "The evaluation metrics are [TBC].")
    add(f"Model selection and evaluation follow: {r.val('eval.protocol')}."
        if r.has("eval.protocol") else
        "Model selection and use of the test split are undocumented.")
    add(_measurements(r))
    add("")

    add(f"## {num}.6 Baselines\n")
    bases = r.ctx.get("baselines") or []
    if bases:
        add("Available baseline versions, metrics and budgets are listed below.")
        add("")
        rows = [[b.get("name", ""), b.get("version") or "[TBC]",
                 b.get("budget") or "[TBC]", b.get("metric") or r.val("eval.metrics"),
                 b.get("n_runs") or "[TBC]", b.get("dispersion") or "[TBC]"]
                for b in bases]
        add(md_table(["Method", "Version / weights", "Budget", "Metric", "n runs", "Dispersion"],
                     _clean(rows)))
    else:
        add("Method versions, replicate counts and comparable conditions require confirmation."
            if r.led.metric_hits else "The baseline list is [TBC].")
        add(md_table(["Method", "Version / weights", "Budget", "Metric", "n runs", "Dispersion"],
                     [["[TBC]", "", "", "", "", ""]]))
    add("")
    add("Significance: any reported gap must come with the number of runs, a dispersion "
        "estimate and the test used; a single best run does not support a comparative "
        "claim.\n")

    add(f"## {num}.7 Implementation details\n")
    impl = []
    if r.has("env.gpu"):
        g = r.val("env.gpu")
        if r.has("env.gpu_count"):
            g += f" x {r.val('env.gpu_count')}"
        impl.append(f"trained on {g}")
    else:
        impl.append("training hardware [TBC]")
    if r.has("env.framework_version"):
        impl.append(f"framework {r.val('env.framework_version')}")
    if r.has("env.cuda"):
        impl.append(f"CUDA {r.val('env.cuda')}")
    if r.has("env.python"):
        impl.append(f"Python {r.val('env.python')}")
    if r.has("model.params"):
        impl.append(f"{r.val('model.params')} parameters")
    add("; ".join(impl) + ".")
    if r.has("repro.runtime"):
        add(f"A full training run takes about {r.val('repro.runtime')}.")
    add("")

    add(f"## {num}.8 Reproducibility checklist\n")
    add(md_table(["Item", "Value", "Source"], _clean([
        ["Code version", r.val("repro.commit") if r.has("repro.commit") else "[TBC]",
         r.led.params.get("repro.commit", {}).get("source", "—")],
        ["Dependency manifest", r.val("env.framework") if r.has("env.framework") else "[TBC]",
         r.led.params.get("env.framework", {}).get("source", "—")],
        ["Framework version", r.val("env.framework_version") if r.has("env.framework_version") else "[TBC]",
         r.led.params.get("env.framework_version", {}).get("source", "—")],
        ["Data access", r.val("data.license") if r.has("data.license") else "[TBC]",
         r.led.params.get("data.license", {}).get("source", "—")],
        ["Launch command", r.val("repro.command") if r.has("repro.command") else "[TBC]",
         r.led.params.get("repro.command", {}).get("source", "—")],
        ["Seed", r.val("run.seed"), r.led.params.get("run.seed", {}).get("source", "—")],
        ["Repetitions", r.val("run.repetitions"),
         r.led.params.get("run.repetitions", {}).get("source", "—")],
    ])))
    add("")
    if r.has("repro.command"):
        add("Reproduction command:\n\n```bash\n" + str(r.val("repro.command")) + "\n```\n")

    add(f"## {num}.9 Limitations\n")
    lims = r.ctx.get("limitations") or []
    if lims:
        for i, x in enumerate(lims, 1):
            add(f"{i}. {x}")
    else:
        add("[TBC] State the concrete failure scenarios of this method (data scale, "
            "distribution shift, long-tail classes, cross-domain transfer) and the "
            "direction and size of the metric drop in each. Generic \"future work will "
            "improve performance\" statements do not count as limitations.")
    add("")
    return "\n".join(L)


# --------------------------------------------------------------------------
# appendices
# --------------------------------------------------------------------------

def build_param_appendix(led, lang="zh", missing=None):
    rows = []
    from .ledger import table_rows
    for r in table_rows(led, lang, include_missing=True, missing_keys=missing):
        rows.append([r["name"], r["value"], r["unit"], r["scope"], r["source"],
                     f'{r["confidence"]:.2f}'])
    head = (["参数", "取值", "单位", "作用对象", "来源（文件#定位）", "置信度"] if lang == "zh"
            else ["Parameter", "Value", "Unit", "Scope", "Source (file#locator)", "Conf."])
    return md_table(head, _clean(rows))


def build_source_appendix(led, lang="zh", ctx_rows=None):
    rows = []
    for k, rec in led.params.items():
        for s in rec["sources"]:
            rows.append([lexicon.label(k, lang), s["value"], s["channel"],
                         f'{s["file"]}#{s["locator"]}', util.clip(s["snippet"], 70)])
    if led.conflicts:
        for c in led.conflicts:
            rows.append(["⚠ " + lexicon.label(c["key"], lang),
                         f'{c["value_a"]} vs {c["value_b"]}', c["severity"],
                         f'{c["source_a"]} ↔ {c["source_b"]}', c["note"]])
    head = (["参数", "材料中的取值", "通道", "来源", "原文片段"] if lang == "zh"
            else ["Parameter", "Value in material", "Channel", "Source", "Snippet"])
    out = md_table(head, _clean(rows))
    if ctx_rows:
        sub = []
        for v in ctx_rows:
            sub.append([v["what"], util.fmt_number(v["value"]), "author",
                        v["where"], "作者声明，非材料来源" if lang == "zh" else
                        "author-declared, not material-sourced"])
        head2 = (["上下文描述", "取值", "通道", "来源", "说明"] if lang == "zh"
                 else ["Context item", "Value", "Channel", "Source", "Note"])
        title = ("\n\n**作者声明（`steps.yaml` / `baselines.yaml` / `limitations.md`，"
                 "非材料来源，需作者确认）**\n\n" if lang == "zh" else
                 "\n\n**Author-declared (`steps.yaml` / `baselines.yaml` / "
                 "`limitations.md`; not material-sourced, needs confirmation)**\n\n")
        out += title + md_table(head2, _clean(sub))
    return out


def build_dataset_table(led, lang="zh"):
    rows = []
    for d in led.datasets[:8]:
        rows.append([d["name"], "—", "—", f'{d["source"]}#{d.get("offset", "")}'])
    head = (["数据集", "版本", "规模/用途", "来源"] if lang == "zh"
            else ["Dataset", "Version", "Size / role", "Source"])
    return md_table(head, _clean(rows))
