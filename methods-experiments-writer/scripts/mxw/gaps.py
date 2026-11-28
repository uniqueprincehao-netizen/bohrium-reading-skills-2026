"""Six-element gap audit.

Each rule states what a methods/experiments section must contain, how to tell
whether the materials support it, and — when they do not — the exact question
to put to the author plus the placeholder that keeps the draft honest.
"""
from __future__ import annotations

from . import lexicon

# severity: block  -> cannot be written truthfully, draft must carry a marker
#           review -> writable but the gap weakens reproducibility
#           soft   -> nice to have
RULES = [
    # ---------------- E1 steps ----------------
    dict(id="E1-01", element="steps", keys=["model.name"], severity="block",
         need_zh="方法/模型名称", need_en="method or model name",
         q_zh="材料中未见明确的方法或模型名称。请给出本文方法的正式名称及其与已有方法的区别（一句话）。",
         q_en="No explicit method/model name was found. Provide the formal name of the proposed method and one sentence on how it differs from existing work.",
         ph_zh="本文方法（名称待确认）", ph_en="the proposed method (name to be confirmed)",
         look_zh="方法章节标题、摘要、图表标题", look_en="method heading, abstract, figure captions"),
    dict(id="E1-02", element="steps", keys=["__steps__"], severity="block",
         need_zh="可执行步骤序列", need_en="ordered step list",
         q_zh="请按执行顺序给出方法的关键步骤，每步写明输入、操作、输出；若某步含判断分支，请写出判断条件。",
         q_en="List the key steps in execution order, each with its input, operation and output; state the decision condition for any branch.",
         ph_zh="步骤序列待补充", ph_en="step sequence to be supplied",
         look_zh="代码主流程、实验记录、方法草图", look_en="main script flow, lab notes, method sketch"),
    dict(id="E1-03", element="steps", keys=["__steps_io__"], severity="block",
         need_zh="每步的输入/输出/判断条件", need_en="per-step input/output/decision",
         q_zh="现有步骤描述缺少输入、输出或判断条件。请逐条补齐，避免把多步操作压成一句话。",
         q_en="The step descriptions lack inputs, outputs or decision conditions. Fill them in per step rather than compressing several operations into one sentence.",
         ph_zh="（输入/输出待确认）", ph_en="(input/output to be confirmed)",
         look_zh="函数签名、数据流", look_en="function signatures, data flow"),
    dict(id="E1-04", element="steps", keys=["data.preprocess"], severity="block",
         need_zh="预处理流程", need_en="preprocessing pipeline",
         q_zh="未找到数据预处理的具体操作（分词/归一化/去重/过滤阈值等）。请给出顺序与参数。",
         q_en="No concrete preprocessing operations were found (tokenisation, normalisation, deduplication, filter thresholds). Provide the order and parameters.",
         ph_zh="预处理细节待确认", ph_en="preprocessing details to be confirmed",
         look_zh="dataloader、预处理脚本", look_en="dataloader, preprocessing scripts"),

    # ---------------- E2 setup ----------------
    dict(id="E2-01", element="setup", keys=["env.framework_version"], severity="block",
         need_zh="框架及版本", need_en="framework and version",
         q_zh="材料中未见深度学习框架的版本号。请提供（如 torch==2.1.0），或以 requirements.txt / pip freeze 输出替代。",
         q_en="No framework version was found. Provide it (e.g. torch==2.1.0) or attach requirements.txt / pip freeze output.",
         ph_zh="[框架版本待确认]", ph_en="[framework version TBC]",
         look_zh="requirements.txt、环境日志首行", look_en="requirements.txt, first lines of the run log"),
    dict(id="E2-02", element="setup", keys=["env.gpu"], severity="review",
         need_zh="GPU 型号", need_en="GPU model",
         q_zh="未找到训练所用 GPU 型号与显存。请确认（可从 nvidia-smi 日志获取）。",
         q_en="The GPU model and memory were not found. Confirm from nvidia-smi output.",
         ph_zh="[GPU 型号待确认]", ph_en="[GPU TBC]",
         look_zh="nvidia-smi、启动日志", look_en="nvidia-smi, launch log"),
    dict(id="E2-03", element="setup", keys=["env.gpu_count"], severity="soft",
         need_zh="GPU 数量", need_en="GPU count",
         q_zh="请确认单次实验所用 GPU 卡数（影响与基线的算力可比性）。",
         q_en="Confirm the number of GPUs per run (affects compute-budget comparability with baselines).",
         ph_zh="[卡数待确认]", ph_en="[GPU count TBC]",
         look_zh="启动命令中的 CUDA_VISIBLE_DEVICES", look_en="CUDA_VISIBLE_DEVICES in the launch command"),
    dict(id="E2-04", element="setup", keys=["run.seed"], severity="block",
         need_zh="随机种子", need_en="random seed",
         q_zh="未找到随机种子设置。请给出主实验种子，并说明是否对数据划分、初始化、采样分别设种。",
         q_en="No random seed was found. Give the seed used and whether data split, initialisation and sampling are seeded separately.",
         ph_zh="[种子待确认]", ph_en="[seed TBC]",
         look_zh="train.py、config、日志首行", look_en="train.py, config, first log lines"),
    dict(id="E2-05", element="setup", keys=["run.repetitions", "eval.n_runs"], severity="block",
         need_zh="重复次数", need_en="number of repetitions",
         q_zh="未找到重复实验次数。请说明每个配置重复几次、报告均值还是中位数、是否给出标准差。",
         q_en="The number of repetitions was not found. State runs per configuration, whether mean or median is reported, and whether dispersion is given.",
         ph_zh="[重复次数待确认]", ph_en="[runs TBC]",
         look_zh="结果表脚注、日志目录数量", look_en="table footnotes, number of log directories"),
    dict(id="E2-06", element="setup", keys=["eval.metrics"], severity="block",
         need_zh="评价指标", need_en="evaluation metrics",
         q_zh="未找到明确的评价指标定义。请给出主指标与其计算口径（含平均方式 macro/micro）。",
         q_en="No explicit metric definition was found. Give the primary metric and its computation (including macro/micro averaging).",
         ph_zh="[指标待确认]", ph_en="[metric TBC]",
         look_zh="评估脚本、结果表表头", look_en="evaluation script, result table headers"),
    dict(id="E2-07", element="setup", keys=["eval.protocol"], severity="review",
         need_zh="模型选择/评估协议", need_en="model selection protocol",
         q_zh="请说明模型选择依据（验证集早停？固定轮数？测试集是否只评估一次？）。",
         q_en="Explain model selection (early stopping on validation? fixed epochs? is the test set evaluated once?).",
         ph_zh="在验证集上选择模型，测试集仅评估一次（待确认）",
         ph_en="models selected on the validation split, test evaluated once (to be confirmed)",
         look_zh="训练脚本中的 best-checkpoint 逻辑", look_en="best-checkpoint logic in the training script"),
    dict(id="E2-08", element="setup", keys=["train.epochs", "train.max_steps"], severity="block",
         need_zh="训练时长/停止条件", need_en="training length / stopping criterion",
         q_zh="未找到训练轮数或最大步数。请给出停止条件（固定轮数/早停耐心值/按验证指标）。",
         q_en="Epochs or max steps were not found. Give the stopping criterion (fixed epochs / early-stopping patience / validation-based).",
         ph_zh="[训练轮数待确认]", ph_en="[epochs TBC]",
         look_zh="config、训练日志的 epoch 进度", look_en="config, epoch progress in the log"),

    # ---------------- E3 params ----------------
    dict(id="E3-01", element="params", keys=["__numeric_count__"], severity="review",
         need_zh="足量可核对的数值参数（≥6）", need_en="enough verifiable numeric parameters (>=6)",
         q_zh="可从材料中回溯的数值参数少于 6 个，参数表偏薄。请补充优化器超参、正则项与评估设置。",
         q_en="Fewer than six traceable numeric parameters were found. Add optimiser hyper-parameters, regularisation and evaluation settings.",
         ph_zh="[参数不足]", ph_en="[insufficient parameters]",
         look_zh="config、命令行、日志", look_en="config, CLI flags, logs"),
    dict(id="E3-02", element="params", keys=["__conflicts__"], severity="block",
         need_zh="参数取值无冲突", need_en="no conflicting parameter values",
         q_zh="同一参数在不同来源取值不一致（见冲突清单）。请确认以哪一处为准，并说明是否为不同实验配置。",
         q_en="The same parameter takes different values across sources (see conflict list). Confirm which one governs, and whether they belong to different configurations.",
         ph_zh="[取值冲突待裁决]", ph_en="[value conflict to be adjudicated]",
         look_zh="冲突清单中的两侧来源", look_en="both sides listed in the conflict table"),

    # ---------------- E4 data ----------------
    dict(id="E4-01", element="data", keys=["data.name"], severity="block",
         need_zh="数据集名称", need_en="dataset name",
         q_zh="未识别出数据集名称。请给出正式名称与出处（论文/仓库链接）。",
         q_en="No dataset name could be identified. Give the formal name and provenance (paper/repository link).",
         ph_zh="[数据集名称待确认]", ph_en="[dataset TBC]",
         look_zh="数据目录、README", look_en="data directory, README"),
    dict(id="E4-02", element="data", keys=["data.version"], severity="review",
         need_zh="数据集版本", need_en="dataset version",
         q_zh="未标注数据集版本/发布号。请确认（同一数据集不同版本会导致无法复现）。",
         q_en="No dataset version/release is stated. Confirm it — different releases break reproduction.",
         ph_zh="[版本待确认]", ph_en="[version TBC]",
         look_zh="下载脚本、数据卡", look_en="download script, dataset card"),
    dict(id="E4-03", element="data", keys=["data.size"], severity="block",
         need_zh="数据规模", need_en="dataset size",
         q_zh="未找到样本总量或各子集规模。请给出划分后的样本数。",
         q_en="Total or per-split sample counts were not found. Give the counts after splitting.",
         ph_zh="[规模待确认]", ph_en="[size TBC]",
         look_zh="数据统计日志、表格", look_en="dataset statistics log, tables"),
    dict(id="E4-04", element="data", keys=["data.split"], severity="block",
         need_zh="划分比例与方式", need_en="split ratio and method",
         q_zh="未找到训练/验证/测试的划分比例。请给出比例、划分方式（随机/按时间/按主体）与是否分层。",
         q_en="The train/val/test ratio was not found. Give the ratio, the split method (random/temporal/grouped) and whether it is stratified.",
         ph_zh="[划分待确认]", ph_en="[split TBC]",
         look_zh="数据准备脚本、表格", look_en="data prep script, tables"),
    dict(id="E4-05", element="data", keys=["data.split_seed"], severity="review",
         need_zh="划分随机种子", need_en="split seed",
         q_zh="未说明数据划分所用随机种子。请确认，或说明划分为固定文件列表（无需种子）。",
         q_en="The seed used for splitting is not stated. Confirm it, or state that splits come from fixed file lists.",
         ph_zh="[划分种子待确认]", ph_en="[split seed TBC]",
         look_zh="split 生成脚本", look_en="split-generation script"),
    dict(id="E4-06", element="data", keys=["data.license"], severity="soft",
         need_zh="数据许可与获取方式", need_en="license / access",
         q_zh="未说明数据的许可协议与获取方式。请补充（影响可复现性与合规）。",
         q_en="The data licence and access route are unstated. Add them — they affect reproducibility and compliance.",
         ph_zh="[许可待确认]", ph_en="[licence TBC]",
         look_zh="数据卡、官网", look_en="dataset card, homepage"),

    # ---------------- E5 baseline ----------------
    dict(id="E5-01", element="baseline", keys=["__baselines__"], severity="block",
         need_zh="对照方法", need_en="baselines",
         q_zh="未找到对照方法清单。请给出至少一个基线的名称、来源与版本/权重。",
         q_en="No baseline list was found. Give at least one baseline with its provenance and version/checkpoint.",
         ph_zh="[对照方法待确认]", ph_en="[baselines TBC]",
         look_zh="结果表、对比实验记录", look_en="result tables, comparison runs"),
    dict(id="E5-02", element="baseline", keys=["__baseline_budget__"], severity="review",
         need_zh="对照条件（算力/预算是否同）", need_en="matched budget",
         q_zh="请说明基线是否在同等算力与调参预算下运行；若直接引用原论文数值，请注明。",
         q_en="State whether baselines ran under the same compute and tuning budget; if numbers are quoted from the original papers, say so.",
         ph_zh="在同等调参预算下复现（待确认）", ph_en="re-run under a matched tuning budget (to be confirmed)",
         look_zh="基线复现脚本、原论文", look_en="baseline scripts, original papers"),
    dict(id="E5-03", element="baseline", keys=["__baseline_stat__"], severity="block",
         need_zh="结果统计方式（均值±标准差、运行数）", need_en="aggregation (mean±std, n runs)",
         q_zh="对比结果未给出离散度或运行次数。请补充均值±标准差与 n，并说明显著性检验方法（若有）。",
         q_en="Comparison results lack dispersion or run counts. Add mean±std with n, and the significance test if any.",
         ph_zh="（均值±标准差，n 待确认）", ph_en="(mean±std, n TBC)",
         look_zh="结果表脚注", look_en="result table footnotes"),

    # ---------------- E6 repro ----------------
    dict(id="E6-01", element="repro", keys=["repro.commit"], severity="review",
         need_zh="代码版本", need_en="code version",
         q_zh="未找到代码提交号或发布版本。请提供 commit hash 或仓库 tag。",
         q_en="No commit hash or release tag was found. Provide one.",
         ph_zh="[代码版本待确认]", ph_en="[code version TBC]",
         look_zh="日志首行、.git", look_en="first log lines, .git"),
    dict(id="E6-02", element="repro", keys=["env.framework"], severity="review",
         need_zh="运行环境清单", need_en="environment manifest",
         q_zh="未找到依赖清单。请提供 requirements.txt / environment.yml / 镜像名。",
         q_en="No dependency manifest was found. Provide requirements.txt / environment.yml / image name.",
         ph_zh="[环境清单待确认]", ph_en="[env manifest TBC]",
         look_zh="仓库根目录", look_en="repository root"),
    dict(id="E6-03", element="repro", keys=["repro.command"], severity="block",
         need_zh="复现命令", need_en="reproduction command",
         q_zh="未找到可直接执行的训练/评估命令。请给出完整命令行（含配置文件与输出目录）。",
         q_en="No runnable train/eval command was found. Give the full command line including config and output directory.",
         ph_zh="[命令待补充]", ph_en="[command TBC]",
         look_zh="README、脚本、shell history", look_en="README, scripts, shell history"),
    dict(id="E6-04", element="repro", keys=["repro.runtime"], severity="soft",
         need_zh="运行时长/机时", need_en="wall-clock / GPU-hours",
         q_zh="未找到单次实验耗时。请补充（影响复现成本预估）。",
         q_en="Per-run wall-clock time was not found. Add it — it sets the cost of reproduction.",
         ph_zh="[耗时待确认]", ph_en="[runtime TBC]",
         look_zh="日志时间戳", look_en="log timestamps"),
    dict(id="E6-05", element="repro", keys=["__limitations__"], severity="block",
         need_zh="限制条件（具体失效场景）", need_en="limitations with concrete failure scenarios",
         q_zh="请指出该方法在什么数据条件、规模或分布下会失效（至少两条具体场景，而非『未来工作』式套话）。",
         q_en="Name the data conditions, scales or distributions where the method fails (at least two concrete scenarios, not generic future work).",
         ph_zh="[失效场景待作者确认]", ph_en="[failure scenarios TBC]",
         look_zh="失败案例分析、消融实验", look_en="error analysis, ablation studies"),
]

QUESTION_SEV_ZH = {"block": "阻断", "review": "待核", "soft": "可选"}
QUESTION_SEV_EN = {"block": "blocking", "review": "review", "soft": "optional"}


def _satisfied(rule, led, ctx):
    """Does the materials set satisfy this requirement?"""
    for k in rule["keys"]:
        if k.startswith("__"):
            if k == "__steps__":
                return bool(ctx.get("steps"))
            if k == "__steps_io__":
                steps = ctx.get("steps") or []
                return bool(steps) and all(
                    s.get("input") and s.get("output") for s in steps)
            if k == "__numeric_count__":
                n = sum(1 for v in led.params.values()
                        if v["kind"] in ("num", "dur") and not v.get("derived"))
                return n >= 6
            if k == "__conflicts__":
                return not any(c["severity"] == "conflict" for c in led.conflicts)
            if k == "__baselines__":
                return len(ctx.get("baselines") or []) >= 1
            if k == "__baseline_budget__":
                return any(b.get("budget") for b in (ctx.get("baselines") or []))
            if k == "__baseline_stat__":
                return bool(led.has("eval.n_runs") or
                            any(b.get("n_runs") for b in (ctx.get("baselines") or [])))
            if k == "__limitations__":
                lims = ctx.get("limitations") or []
                return len([x for x in lims if len(str(x)) > 12]) >= 2
            return False
        if k in ("run.repetitions", "eval.n_runs"):
            if led.has("run.repetitions") or led.has("eval.n_runs"):
                return True
            continue
        if k in ("train.epochs", "train.max_steps"):
            if led.has("train.epochs") or led.has("train.max_steps"):
                return True
            continue
        if led.has(k):
            return True
    return False


def _weak(rule, led):
    """Present but only supported by prose? That is a review item, not a pass."""
    for k in rule["keys"]:
        if k.startswith("__"):
            continue
        rec = led.params.get(k)
        if rec and rec["channel"] == "prose":
            return True
    return False


def audit(led, ctx, lang="zh"):
    gaps, ok = [], []
    for rule in RULES:
        if _satisfied(rule, led, ctx):
            rec = dict(id=rule["id"], element=rule["element"], severity="ok",
                       need=rule["need_zh"] if lang == "zh" else rule["need_en"],
                       question="", placeholder="", look_at="")
            if _weak(rule, led):
                rec["severity"] = "review"
                rec["question"] = ("该要素仅见于正文叙述，未见配置/日志支持；请确认数值来源。"
                                   if lang == "zh" else
                                   "Only stated in prose, not backed by config/log; confirm the source.")
            ok.append(rec)
            continue
        gaps.append(dict(
            id=rule["id"], element=rule["element"], severity=rule["severity"],
            keys=list(rule["keys"]),
            need=rule["need_zh"] if lang == "zh" else rule["need_en"],
            question=rule["q_zh"] if lang == "zh" else rule["q_en"],
            placeholder=rule["ph_zh"] if lang == "zh" else rule["ph_en"],
            look_at=rule["look_zh"] if lang == "zh" else rule["look_en"],
        ))
    for c in led.conflicts:
        if c["severity"] != "conflict":
            continue
    return gaps, ok


def coverage(gaps, ok):
    per = {}
    for el in lexicon.ELEMENTS:
        tot = sum(1 for r in RULES if r["element"] == el)
        bad = sum(1 for g in gaps if g["element"] == el and g["severity"] == "block")
        weak = sum(1 for g in gaps if g["element"] == el and g["severity"] == "review")
        per[el] = dict(total=tot, blocking=bad, review=weak,
                       score=round(max(0.0, (tot - bad - 0.5 * weak)) / tot, 2) if tot else 0)
    overall = round(sum(v["score"] for v in per.values()) / max(1, len(per)), 2)
    return per, overall


def to_questions(gaps, lang="zh"):
    sev = QUESTION_SEV_ZH if lang == "zh" else QUESTION_SEV_EN
    lines = []
    for i, g in enumerate([x for x in gaps if x["severity"] in ("block", "review")], 1):
        lines.append(dict(
            qid=f"Q{i:02d}", gap_id=g["id"], element=g["element"],
            severity=sev[g["severity"]], question=g["question"],
            fallback=g["placeholder"], look_at=g["look_at"],
        ))
    return lines
