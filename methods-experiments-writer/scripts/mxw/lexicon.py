"""Canonical parameter vocabulary.

One canonical key per reported quantity, with the alias sets that appear in
real config files, CLI flags, log lines and manuscript prose.  This file is the
single place to extend when a new field/domain shows up; everything else in the
toolkit is driven by it.

Fields
------
aliases   : raw names (lower-case, non-alnum stripped) that map to the key
unit      : canonical unit for the parameter table
element   : which of the six required elements it feeds
label_zh  : Chinese label used in tables and prose slots
label_en  : English label
kind      : num | str | bool | list | dur | ratio
"""

CANON = {
    # ---------------- run / randomness ----------------
    "run.seed": dict(
        aliases=["seed", "randomseed", "randomstate", "torchseed", "numpyseed",
                 "setseed", "manualseed", "npseed", "seedvalue", "initialseed",
                 "随机种子", "种子"],
        unit="—", element="setup", kind="num",
        label_zh="随机种子", label_en="Random seed"),
    "run.repetitions": dict(
        aliases=["repetitions", "nruns", "numruns", "nrepeat", "repeat",
                 "nrepeats", "ntrials", "trials", "numtrials", "runsperconfig",
                 "重复次数", "运行次数"],
        unit="runs", element="setup", kind="num",
        label_zh="重复次数", label_en="Repetitions"),
    "run.folds": dict(
        aliases=["folds", "nfolds", "kfold", "numfolds", "cvfolds", "交叉验证折数"],
        unit="folds", element="setup", kind="num",
        label_zh="交叉验证折数", label_en="CV folds"),
    "run.deterministic": dict(
        aliases=["deterministic", "cudnnbenchmark", "deterministicsetting",
                 "严格确定性"],
        unit="—", element="setup", kind="bool",
        label_zh="确定性模式", label_en="Deterministic mode"),

    # ---------------- optimisation ----------------
    "train.optimizer": dict(
        aliases=["optimizer", "optim", "opt", "optimizertype", "优化器"],
        unit="—", element="params", kind="str",
        label_zh="优化器", label_en="Optimizer"),
    "train.learning_rate": dict(
        aliases=["lr", "learningrate", "baselr", "initlr", "peaklr", "lrinit",
                 "learningrateinit", "学习率"],
        unit="—", element="params", kind="num",
        label_zh="学习率", label_en="Learning rate"),
    "train.weight_decay": dict(
        aliases=["weightdecay", "wd", "l2penalty", "l2", "weight衰减", "权重衰减"],
        unit="—", element="params", kind="num",
        label_zh="权重衰减", label_en="Weight decay"),
    "train.batch_size": dict(
        aliases=["batchsize", "batch", "bs", "perdevicetrainbatchsize",
                 "trainbatchsize", "microbatchsize", "批大小", "批尺寸"],
        unit="samples", element="params", kind="num",
        label_zh="批大小", label_en="Batch size"),
    "train.grad_accum": dict(
        aliases=["gradaccum", "gradientaccumulation", "gradientaccumulationsteps",
                 "accumsteps", "accum", "梯度累积"],
        unit="steps", element="params", kind="num",
        label_zh="梯度累积步数", label_en="Gradient accumulation"),
    "train.epochs": dict(
        aliases=["epochs", "epoch", "maxepochs", "numepochs", "nepochs",
                 "trainingepochs", "maxepoch", "训练轮数", "迭代轮数"],
        unit="epochs", element="params", kind="num",
        label_zh="训练轮数", label_en="Epochs"),
    "train.max_steps": dict(
        aliases=["maxsteps", "trainsteps", "numtrainsteps", "totalsteps",
                 "step", "训练步数"],
        unit="steps", element="params", kind="num",
        label_zh="最大训练步数", label_en="Max training steps"),
    "train.warmup": dict(
        aliases=["warmup", "warmupsteps", "warmupratio", "warmupiters",
                 "预热步数", "预热比例"],
        unit="—", element="params", kind="num",
        label_zh="预热", label_en="Warm-up"),
    "train.scheduler": dict(
        aliases=["scheduler", "lrscheduler", "lrschedule", "decay", "lrdecayschedule",
                 "学习率调度", "调度器"],
        unit="—", element="params", kind="str",
        label_zh="学习率调度", label_en="LR schedule"),
    "train.precision": dict(
        aliases=["precision", "fp16", "bf16", "amp", "mixedprecision", "dtype",
                 "half", "精度"],
        unit="—", element="params", kind="str",
        label_zh="数值精度", label_en="Numerical precision"),
    "train.dropout": dict(
        aliases=["dropout", "dropoutrate", "dropprob", "丢弃率"],
        unit="—", element="params", kind="num",
        label_zh="丢弃率", label_en="Dropout"),
    "train.clip_grad": dict(
        aliases=["clipgrad", "gradclip", "maxgradnorm", "gradientclipping",
                 "clipnorm", "梯度裁剪"],
        unit="—", element="params", kind="num",
        label_zh="梯度裁剪阈值", label_en="Gradient clipping"),
    "train.early_stopping": dict(
        aliases=["earlystopping", "patience", "earlystoppatience", "stop Patience",
                 "早停"],
        unit="epochs", element="params", kind="num",
        label_zh="早停耐心值", label_en="Early-stopping patience"),
    "train.loss": dict(
        aliases=["loss", "lossfn", "criterion", "objectiveloss", "损失函数"],
        unit="—", element="params", kind="str",
        label_zh="损失函数", label_en="Loss function"),
    "train.freeze": dict(
        aliases=["freeze", "frozenlayers", "freezelayers", "冻结层"],
        unit="—", element="params", kind="str",
        label_zh="冻结策略", label_en="Frozen modules"),

    # ---------------- model ----------------
    "model.name": dict(
        aliases=["model", "modelname", "arch", "architecture", "backbone",
                 "net", "network", "模型", "模型名称", "骨干网络"],
        unit="—", element="method", kind="str",
        label_zh="模型", label_en="Model"),
    "model.params": dict(
        aliases=["params", "nparams", "numparams", "paramcount", "parameters",
                 "trainableparams", "参数量"],
        unit="params", element="method", kind="num",
        label_zh="参数量", label_en="Parameters"),
    "model.pretrained": dict(
        aliases=["pretrained", "pretrain", "initfrom", "checkpoint", "loadfrom",
                 "pretrainedweights", "预训练权重"],
        unit="—", element="method", kind="str",
        label_zh="预训练来源", label_en="Pretrained weights"),
    "model.input_size": dict(
        aliases=["inputsize", "imgsize", "resolution", "seqlen", "maxlen",
                 "maxlength", "inputlen", "输入尺寸", "序列长度"],
        unit="—", element="method", kind="str",
        label_zh="输入尺寸/长度", label_en="Input size / length"),

    # ---------------- data ----------------
    "data.name": dict(
        aliases=["dataset", "datasetname", "data", "corpus", "benchmark",
                 "数据集", "语料"],
        unit="—", element="data", kind="str",
        label_zh="数据集", label_en="Dataset"),
    "data.version": dict(
        aliases=["datasetversion", "dataversion", "release", "datarelease",
                 "数据集版本"],
        unit="—", element="data", kind="str",
        label_zh="数据集版本", label_en="Dataset version"),
    "data.size": dict(
        aliases=["datasize", "nsamples", "numsamples", "samples", "ninstances",
                 "样本数", "数据规模"],
        unit="samples", element="data", kind="num",
        label_zh="样本总数", label_en="Total samples"),
    "data.split": dict(
        aliases=["split", "splits", "splitratio", "trainvalsplit", "trainvaltest",
                 "划分比例", "数据划分"],
        unit="—", element="data", kind="str",
        label_zh="划分比例", label_en="Split ratio"),
    "data.split_seed": dict(
        aliases=["splitseed", "splitrandomseed", "划分种子"],
        unit="—", element="data", kind="num",
        label_zh="划分随机种子", label_en="Split seed"),
    "data.preprocess": dict(
        aliases=["preprocess", "preprocessing", "transform", "augmentation",
                 "normalize", "normalization", "预处理", "数据增强"],
        unit="—", element="data", kind="str",
        label_zh="预处理", label_en="Preprocessing"),
    "data.license": dict(
        aliases=["license", "licence", "access", "availability", "datalicense",
                 "许可", "获取方式"],
        unit="—", element="data", kind="str",
        label_zh="许可与获取", label_en="License / access"),

    # ---------------- evaluation ----------------
    "eval.metrics": dict(
        aliases=["metric", "metrics", "evaluationmetric", "evalmetric", "score",
                 "indicator", "评价指标", "指标"],
        unit="—", element="setup", kind="list",
        label_zh="评价指标", label_en="Metrics"),
    "eval.primary_metric": dict(
        aliases=["primarymetric", "mainmetric", "主指标"],
        unit="—", element="setup", kind="str",
        label_zh="主指标", label_en="Primary metric"),
    "eval.protocol": dict(
        aliases=["evalprotocol", "evaluationprotocol", "validationprotocol",
                 "modelselection", "评估协议", "模型选择"],
        unit="—", element="setup", kind="str",
        label_zh="评估协议", label_en="Evaluation protocol"),
    "eval.n_runs": dict(
        aliases=["nruns", "nrun", "numberofruns", "numexperiments", "重复实验数"],
        unit="runs", element="setup", kind="num",
        label_zh="统计所用运行数", label_en="Runs for statistics"),
    "eval.stat": dict(
        aliases=["statistic", "aggregation", "meanstd", "std", "ci",
                 "confidenceinterval", "统计方式"],
        unit="—", element="baseline", kind="str",
        label_zh="统计方式", label_en="Aggregation"),

    # ---------------- environment ----------------
    "env.gpu": dict(
        aliases=["gpu", "gputype", "gpu model", "device", "devicename", "card",
                 "显卡", "gpu型号"],
        unit="—", element="setup", kind="str",
        label_zh="GPU 型号", label_en="GPU"),
    "env.gpu_count": dict(
        aliases=["gpus", "numgpus", "gpucount", "nvidia devices", "ngpu",
                 "gpu数量"],
        unit="cards", element="setup", kind="num",
        label_zh="GPU 数量", label_en="GPU count"),
    "env.cpu": dict(
        aliases=["cpu", "cputype", "processor", "cpu型号"],
        unit="—", element="setup", kind="str",
        label_zh="CPU", label_en="CPU"),
    "env.ram": dict(
        aliases=["ram", "memory", "systemmemory", "mem", "内存"],
        unit="GB", element="setup", kind="str",
        label_zh="内存", label_en="System memory"),
    "env.os": dict(
        aliases=["os", "platform", "operatingsystem", "系统", "操作系统"],
        unit="—", element="setup", kind="str",
        label_zh="操作系统", label_en="OS"),
    "env.framework": dict(
        aliases=["framework", "lib", "library", "toolkit", "框架"],
        unit="—", element="setup", kind="str",
        label_zh="框架", label_en="Framework"),
    "env.framework_version": dict(
        aliases=["torch", "pytorch", "tensorflow", "frameworkversion", "version",
                 "torchversion", "框架版本"],
        unit="—", element="setup", kind="str",
        label_zh="框架版本", label_en="Framework version"),
    "env.cuda": dict(
        aliases=["cuda", "cudaversion", "cudaruntime", "cuda版本"],
        unit="—", element="setup", kind="str",
        label_zh="CUDA 版本", label_en="CUDA"),
    "env.python": dict(
        aliases=["python", "pythonversion", "py", "python版本"],
        unit="—", element="setup", kind="str",
        label_zh="Python 版本", label_en="Python"),

    # ---------------- reproducibility ----------------
    "repro.commit": dict(
        aliases=["commit", "gitcommit", "gitsha", "revision", "代码版本", "提交"],
        unit="—", element="repro", kind="str",
        label_zh="代码版本", label_en="Code version"),
    "repro.command": dict(
        aliases=["command", "cmd", "runcommand", "launchcmd", "运行命令"],
        unit="—", element="repro", kind="str",
        label_zh="运行命令", label_en="Launch command"),
    "repro.runtime": dict(
        aliases=["runtime", "walltime", "totaltime", "elapsed", "trainingtime",
                 "耗时", "运行时长"],
        unit="s", element="repro", kind="dur",
        label_zh="运行时长", label_en="Wall-clock time"),
    "repro.hardware_hours": dict(
        aliases=["gpu hours", "gpuhours", "corehours", "机时"],
        unit="GPU·h", element="repro", kind="num",
        label_zh="机时", label_en="GPU-hours"),
}

# alias -> canonical
ALIAS_INDEX = {}
for _k, _v in CANON.items():
    ALIAS_INDEX[_k.split(".")[-1].replace("_", "")] = _k
    for _a in _v["aliases"]:
        _norm = "".join(ch for ch in _a.lower() if ch.isalnum())
        if _norm:
            ALIAS_INDEX.setdefault(_norm, _k)

# Element order used everywhere for stable rendering.
ELEMENTS = ["steps", "setup", "params", "data", "baseline", "repro"]

ELEMENT_LABELS = {
    "steps": ("方法与步骤", "Method and steps"),
    "setup": ("实验设置", "Experimental setup"),
    "params": ("参数与来源", "Parameters and provenance"),
    "data": ("数据集与划分", "Datasets and splits"),
    "baseline": ("对照实验", "Baselines and comparison"),
    "repro": ("可复现性与限制", "Reproducibility and limitations"),
}

# Values that carry no information and should not enter the ledger.
NULLISH = {"", "none", "null", "nil", "na", "n/a", "nan", "tbd", "todo",
           "default", "-", "—", "待定", "未知", "unknown"}

# Preferred display order inside the parameter table.
TABLE_ORDER = [
    "model.name", "model.params", "model.pretrained",
    "data.name", "data.version", "data.size", "data.split", "data.split_seed",
    "train.optimizer", "train.learning_rate", "train.weight_decay",
    "train.batch_size", "train.grad_accum", "train.epochs", "train.max_steps",
    "train.warmup", "train.scheduler", "train.precision", "train.clip_grad",
    "train.dropout", "train.early_stopping", "train.loss", "train.freeze",
    "run.seed", "run.repetitions", "run.folds", "run.deterministic",
    "eval.metrics", "eval.primary_metric", "eval.protocol",
    "env.gpu", "env.gpu_count", "env.cpu", "env.ram", "env.os",
    "env.framework", "env.framework_version", "env.cuda", "env.python",
    "repro.commit", "repro.command", "repro.runtime",
]


def canonicalize(raw_name):
    """Map a raw parameter name to a canonical key (or None)."""
    if raw_name is None:
        return None
    raw = str(raw_name)
    norm = "".join(ch for ch in raw.lower() if ch.isalnum())
    if not norm:
        return None
    if norm in ALIAS_INDEX:
        return ALIAS_INDEX[norm]
    # dotted config keys: judge by the leaf ("train.lr" -> "lr"), because a
    # short alias never survives the fuzzy pass below.
    if "." in raw:
        leaf = "".join(ch for ch in raw.rsplit(".", 1)[-1].lower() if ch.isalnum())
        if leaf in ALIAS_INDEX:
            return ALIAS_INDEX[leaf]
    # suffix / prefix tolerant match, longest alias wins
    best = None
    for alias, key in ALIAS_INDEX.items():
        if len(alias) < 4:
            continue
        if norm.endswith(alias) or norm.startswith(alias) or alias in norm:
            if best is None or len(alias) > best[0]:
                best = (len(alias), key)
    return best[1] if best else None


def meta(key):
    return CANON.get(key, dict(aliases=[], unit="—", element="params",
                               kind="str", label_zh=key, label_en=key))


def label(key, lang="zh"):
    m = meta(key)
    return m["label_zh"] if lang == "zh" else m["label_en"]
