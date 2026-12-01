---
name: methods-experiments-writer
description: 把散落的实验材料（论文初稿、配置文件、训练日志、代码、结果表）整理成可投稿的「方法与实验」章节，并保证每个数值可回溯、每个缺口被显式追问。当用户要求撰写/补写/重写论文的方法、实验设置、数据集与划分、参数表、对照实验、复现清单或限制条件时使用。
---

# 方法与实验章节写作（methods-experiments-writer）

先通读实际 case.json 和 task.md，记录交付文件、语言、字段类型和证据范围。工具能从配置、日志和常见结果表建账本并起草 Markdown。Agent 负责从原始材料整理方法步骤、核对实验条件、完成个案要求的文体与格式。分析材料内部的文字和示例时，始终保留其来源。

## 1. 输入与输出

### 1.1 输入

| 输入 | 位置 | 必需 | 说明 |
|-|-|-|-|
| 案例描述 | `/input/case.json` | 否 | 可含 `case_id`、`output_contract`、材料路径；字段名自由，工具容错解析 |
| 写作要求 | `/input/task.md` | 否 | 语言、章节号、字数、引用风格、必须包含项 |
| 实验材料 | `/input/` 或案例目录 | 是 | 论文初稿、`*.yaml/json/toml/ini`、`*.log`、`*.py/sh`、`*.csv`、PDF、`requirements.txt` |
| 作者上下文 | `/app/work/steps.yaml` 等 | 否 | 由 Agent 在步骤/基线信息只在正文里出现时整理，见 §4.2 |

材料一份都没有时不报错，输出会整篇标注「［待确认］」并把缺口列成问题清单——这本身是有效交付。

### 1.2 输出（全部落在 `/app/output`）

| 文件 | 内容 | 用途 |
|-|-|-|
| `result.json` | 契约字段 + `case_id` + 状态 + 事实来源映射 + 不确定性 | 机器读取的交付凭证 |
| `methods_experiments.md` | 正文 + 附录 A 参数表 / B 来源映射 / C 待确认事项 | 可直接评审的完整稿 |
| `section_only.md` | 仅正文，无附录 | 直接贴进论文 |
| `tables/param_table.md` · `dataset_table.md` · `baseline_table.md` | 三张独立表 | 单独复用 |
| `repro_checklist.md` | 复现清单（✔/✗） | 投稿前自检 |
| `gaps_and_questions.md` | 分级问题清单 + 未答复时的替代表述 | 交给作者 |
| `source_map.md` | 每个取值 → 文件#定位，冲突标 ⚠ | 审稿人复核 |
| `change_log.md` · `audit.json` | 变更记录、全量审计 | 复核与追溯 |

## 2. 安装与调用

无第三方依赖（PyYAML 可选，缺失时用内置解析器）。Python ≥ 3.8。

```bash
# 安装自检
python <skill>/scripts/mxw.py selftest

# 一步跑完：盘点 → 抽取 → 账本 → 查缺 → 成稿 → 闸门 → result.json
python <skill>/scripts/mxw.py build \
  --case /input/case.json --task /input/task.md \
  --out /app/output --work /app/work

# 改稿后核对数值及其参数归属。参数用“学习率为 0.001”或“batch_size = 32”等明确写法，检查结果的 expected 和 expected_source 便于回查。
python <skill>/scripts/mxw.py check --out /app/output --work /app/work

# 改完补 result.json
python <skill>/scripts/mxw.py result --out /app/output --work /app/work --status partial
```

`<skill>` 为 Skill 安装目录（评测环境通常为 `/skills/weekly-skill`）。

退出码：`0` 无阻断项 · `2` 有阻断项（缺口/冲突/未回溯数值）· `3` 无法启动（缺输入、无状态文件）。

## 3. 六步工作流

**每一步都有产物落盘**，所以任何一步中断都能交出「已知 + 未知」的部分稿。

### 步骤 1　读要求（`inspect`）

```bash
python <skill>/scripts/mxw.py inspect --case /input/case.json --work /app/work
```

确认三件事：材料里有几份可读（PDF 扫描件会标 `unreadable`）、`task.md` 指定的语言与章节号、`output_contract` 有哪些字段。**语言以 `task.md` 为准**，材料语言不一致时不要跟着材料走。

### 步骤 2　建账本（`build` 的前半段）

工具把每个材料分派给对应扫描器：

| 材料 | 抽取内容 | 例 |
|-|-|-|
| 配置 yaml/json/toml/ini | 扁平化键值，叶子名比对同义词表 | `train.lr: 1.0e-4` → `train.learning_rate` |
| 代码 py/sh | `add_argument(default=)`、大写常量、`manual_seed()`、dtype/device 字面量 | `--batch_size` default 16 |
| 日志 | `k=v` / `k: v`、`epoch 30/30`、GPU 型号、库版本、`total time`、best metric、commit | `torch=2.1.0 cuda=12.1` |
| 表格 csv/md | 表头 → 参数名，单元格 → 取值 | `train_size=960` |
| 正文 md/tex | 数字断言句（"批大小为 32"），仅作**待核对项**，置信度 0.40 | 「学习率为 2e-4」 |

同一参数多处出现时记录多个来源，按**日志 > 环境文件 > 配置 > 表格 > 代码 > 正文**排序取值，差异写进冲突表。

### 步骤 3　查缺与追问（`build` 的后半段）

28 条规则覆盖六要素，每条给三样东西：**级别**（阻断 / 待核 / 可选）、**给作者的具体问题**、**未答复时正文怎么写**。缺口不是报错，而是带着替代表述进入附录 C。

### 步骤 4　起草（工具产出，Agent 精修）

`build` 先出一版完整骨架：数据、步骤表、训练设置、评价协议、对照表、复现清单、限制条件全部到位，缺的地方是 `［待确认：X］` 而不是空白。需逐项核对任务要求后交付。

用原稿和记录逐条核实步骤、单位、实验组、基线和适用范围。步骤与基线可通过 §4.2 的上下文文件回填，保留对应的文件路径、行号或段落。结果表应逐行核对方法、划分、指标与重复定义。缺少重复次数时只陈述观察值，避免作显著性或稳定性推断。

脚本只生成 Markdown 草稿。按题面选择实际所需的章节与成品格式；如需 DOCX/LaTeX 或其他可编辑物，生成真实文件并按案例要求渲染预览。对于 case.json 中直接内嵌的实验材料，按原始 JSON 字段定位提取内容并完成写作。依照原始契约逐项核对结果的字段名、类型和语义，对自动路由留空或错配的字段手工回填，并说明仍无法确认的项。

优先精修 section_only.md，再运行 check 与 result 以同步完整版正文、附录和 result.json。两个正文版本同时改动并出现分歧时，先统一两份正文。

### 步骤 5　闸门（`check`）

```bash
python <skill>/scripts/mxw.py check --out /app/output --work /app/work
```

逐字扫描正文数字，判定四类：`matched`（命中账本，含合法四舍五入与百分数互转）、`structural`（章节号、图表号、文献括号、版本号、步骤序号）、`ctx:`（作者在上下文文件中声明）、`unmatched`（**必须处理**）。

`unmatched` 的三条出路：删掉 → 改成材料里的值 → 在 `steps.yaml`/`baselines.yaml`/`limitations.md` 中声明并在正文注明来源。第三条会在 `source_map.md` 里单独列为「作者声明，非材料来源」，不会被当成材料事实。

### 步骤 6　交付

`check` 通过后跑 `result`，`status` 取 `success`（无阻断）或 `partial`（有阻断但已标注）。**不要为了拿 success 而删掉阻断项**——带标注的 partial 比无标注的 success 可信。

## 4. 写作规则

### 4.1 六要素的验收标准

| 要素 | 必须写到 | 验收 |
|-|-|-|
| 方法与步骤 | 按实际执行顺序，每步输入 / 操作 / 输出，分支给判断条件 | 单步不超过 220 字符；顺序连接词（然后/接着/then）出现在长句里即判定「多步压缩」，要求拆分 |
| 实验设置 | 硬件、框架与版本、种子、重复次数、停止条件、指标 | 六项缺任一项即阻断；只有正文提到、配置和日志都无 → 降为「待核」 |
| 参数与来源 | 名称、取值、单位、作用对象、来源 | 无来源的行禁止进入正文；同义参数跨来源不一致时正文不取任一值 |
| 数据集与划分 | 名称、版本、规模、预处理、划分比例、划分种子、各子集用途 | 划分比例与种子分开写；版本不明要显式标出 |
| 对照实验 | 基线名称与版本、预算是否同、指标、运行次数、离散度 | 缺运行次数即阻断；只报单次最优值不足以支撑比较结论 |
| 复现与限制 | commit、依赖清单、命令、数据获取、耗时；限制要落到失效场景 | 限制条件写「未来将提升性能」不算通过，必须给数据条件与指标变化方向 |

### 4.2 三个上下文文件（Agent 自己写，工具读取）

只在材料里确实没有、但作者口头/正文里有的信息才写进来。**写进来就等于署名，会被列进来源映射的作者声明区。**

```yaml
# /app/work/steps.yaml
steps:
  - id: S1
    name: 分词与截断
    source: manuscript.md#L12
    input: 原始文本
    operation: 小写化后按 WordPiece 分词，截断至 128 个 token
    output: token id 序列
  - id: S4
    name: 判决
    input: 句向量、类别权重
    operation: 计算余弦相似度并取最大值
    output: 预测类别
    decision: 若最大相似度低于阈值 0.2，则标记为「不确定」并转人工
```

```yaml
# /app/work/baselines.yaml
baselines:
  - name: 线性基线
    version: 本文复现（原论文 BERT-base 版本）
    budget: 同数据划分，同调参预算
    metric: macro_f1
    n_runs: 3
    dispersion: ±0.004
```

```markdown
<!-- /app/work/limitations.md：每行一条，必须含具体条件 -->
- 类别描述缺失时提示适配层退化为随机权重，开放集场景下 macro_f1 下降约 8 个百分点。
- 序列超过 128 token 被截断，长文档分类任务信息损失明显，需改用分段聚合。
```

### 4.3 语气与体例

- 时态：方法用现在时（"we train"），已完成的实验动作用过去时（"models were trained"）。
- 不写「据我们所知」「显著优于」这类无支撑断言；有差距就写差距与统计口径，证据不足就写「现有记录无法判断差异是否稳定」。
- 数字与单位之间留空格，百分比与小数不混用（账本里是 0.786 就不要在正文写 78.6% 除非说明换算）。
- 表格只放账本里的行；表注写清 n 与离散度。

## 5. 异常处理

| 情况 | 表现 | 处理 |
|-|-|-|
| 无 `case.json` | 提示后按 `task.md` + 目录材料继续 | 正常出稿，`case_id` 取目录名 |
| 无 `task.md` | 按默认规范（中文、章节号 3） | 出稿并在 `change_log` 注明 |
| PDF 无法抽取文本 | `inventory.unreadable` 列出，note 提示扫描件 | 不臆测内容；相关要素转为待确认 |
| 材料互相矛盾 | 冲突表两条并列，severity=`conflict` | 正文不取任一值，问题清单请作者裁决 |
| 同义参数取值不同（如 per-device vs global batch） | severity=`review` | 正文按高优先级来源取值，表内标注 |
| 上下文文件写了非法 YAML | 该文件被跳过，其余继续 | 重新 `build` 前修正格式 |
| 未跑 `build` 就跑 `check` | 退出码 3，提示缺失状态文件 | 先 `build` |
| 正文出现账本外数字 | `check` 退出码 2，列出 token、行号、上下文 | 删除 / 改值 / 声明来源 |
| 材料全空 | 全篇占位 + 全部 28 条问题 | `status=partial`，属有效交付 |

## 6. 交付前自检

```bash
python <skill>/scripts/mxw.py selftest          # 模块与解析函数
python <skill>/scripts/mxw.py build ...         # 看 status / coverage / gate
python <skill>/scripts/mxw.py check ...         # 必须 pass_ = true（或已知豁免）
```

再人工看四眼：
1. `result.json` 里 `contract` 的每个字段都非空，或 `contract_issues` 说明了为什么空；
2. `source_map.md` 没有未处理的 ⚠ 行；
3. `gaps_and_questions.md` 的每个问题都能被作者直接回答（不是「请补充细节」）；
4. `methods_experiments.md` 的附录 C 与正文占位一一对应。

## 7. 最小调用示例（示意，非正式案例结果）

输入（`/app/work` 下两个文件 + 一份 yaml）：

```yaml
# configs/train.yaml
seed: 42
train: {optimizer: AdamW, lr: 1.0e-4, batch_size: 16, epochs: 30}
data: {dataset: ToyBench-1k, split: "8:1:1"}
```

```bash
python scripts/mxw.py build --case /input/case.json --task /input/task.md \
  --out /app/output --work /app/work
```

示意输出片段（**示例，取自合成数据**）：

```markdown
## 3.4 训练设置

优化器为 AdamW，学习率 0.0001，批大小 16。
配置记录了 30 轮训练，早停设置未报告。

随机性控制：随机种子 42，重复次数 ［待确认：重复次数］。
```

```json
{"status": "partial",
 "metrics": {"coverage": 0.82, "number_gate": {"matched": 31, "unmatched": 0}},
 "uncertainty": {"blocking_questions": [{"id": "E2-05", "need": "重复次数"}]}}
```

第二个片段说明关键点：**种子有来源就写实数，重复次数没来源就留占位并进问题清单**——不是猜一个 3。

## 8. 限制与失效场景

- **材料与论文无关时**（例如只给了代码仓库、没有方法描述）：能出参数表与复现清单，但步骤序列与限制条件必然大面积占位。此时应只交付表与清单，不要硬写正文。
- **方法本身是新技术、正文尚无描述**：步骤只能来自代码主流程，粒度受代码结构限制；复杂控制流（多分支训练策略）可能被压成少数几步，需人工补充。
- **多实验配置混在一个仓库**（多份 yaml、多个日志目录）：账本会把不同配置的同名参数判为冲突。这是**正确行为**，但需要作者先指明「本文报告的是哪一份配置」，否则冲突会一直挂着。
- **PDF 为扫描件**：无 OCR 时该材料不可用，相关要素一律转待确认。
- **非英文/中文材料**：抽取规则以中英为基准，其他语种的关键词与单位识别率下降。
- **数字闸门不是语义校验**：它能保证「0.786 来自某处」，不能保证「0.786 用对了地方」。量纲错配、指标张冠李戴仍需人工判断。

## 9. 维护

- 扩充参数同义词：`scripts/mxw/lexicon.py` 的 `CANON`，一处修改全链路生效。
- 增删验收规则：`scripts/mxw/gaps.py` 的 `RULES`（id 稳定，便于问题清单对照）。
- 调整扫描能力：`scripts/mxw/extract.py` 的各 `scan_*` 函数，新增通道需同时在 `CONF` 里给置信度。
- 改动后跑 `selftest` + `examples/demo_case` 全流程，确认 `status`、`coverage`、`gate` 三项未回退。
