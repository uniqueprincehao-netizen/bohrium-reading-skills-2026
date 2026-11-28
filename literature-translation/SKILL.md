---
name: literature-translation
description: 科研文献翻译与核验技能。把英文（或多语种）论文的 PDF/DOCX/TXT/MD/HTML 译成中文，产出段落级双语对照、锁定术语表与可复核的质检报告；用确定性脚本核查术语一致、数字与单位、公式与图表编号、文献引用、否定与限定关系。适用于「文献翻译」「论文翻译」「整篇翻译」「双语对照」「术语统一/术语表」「译文核验/校对」「翻译并回答阅读题并给出原文依据」等任务。触发词：翻译这篇论文、译成中文、双语对照、术语一致、校对译文、translation of paper、bilingual alignment。
---

# 文献翻译（literature-translation）

## 1. 这个 Skill 解决什么问题

基础 Agent 直接"读一遍再译"时，在真实论文上稳定出现四类事故：

| 事故 | 表现 | 后果 |
|---|---|---|
| 术语漂移 | porosity 在摘要叫"孔隙率"、在方法叫"孔隙度" | 读者以为是两个指标，评审无法核对 |
| 段落错位 | 双栏/跨页处漏段、重复、前后颠倒 | 译文与原文无法一一对应 |
| 事实走样 | 12.7% 写成"约 13%"、`(3)` 式编号丢失、`[15,16]` 被省略、not/only 被吞 | 结论被改写，属学术性错误 |
| 无法回查 | 只有一段流畅中文，不知对应哪页哪段 | 无法复核，也无法局部返工 |

本 Skill 的分工是**确定性骨架 + 模型只做逐段翻译**：

- 脚本负责：抽取、清洗、分段、编号、术语抽取与锁定、分批、核验、回填、装配、契约映射；
- 模型负责：把给定的**一段**原文译成中文，并按术语表用词、按规则保留编号；
- 模型**不**决定段落边界，**不**改 unit_id，**不**合并或概括。

机器检查能定位遗漏的段落、术语或数字。逐句回看比较对象、数值对应的实验组、否定范围和证据强度，尤其留意两个数值均保留却对应错位的译法。

## 2. 何时使用 / 何时不用

**使用**：整篇或指定章节的文献翻译；双语对照稿；术语统一；译后核验与修改建议；翻译 + 阅读理解题（答案须带原文依据）。

**不用**：只要摘要或综述（用写作类 Skill）；改写润色而非翻译；无文本层且无 OCR/人工转写条件的扫描件（应如实说明并转人工，见 §8）。

## 3. 输入与运行环境

| 位置 | 内容 |
|---|---|
| `/input/case.json` | `case_id`、`task`、`materials`（或 `inputs`/`files`）、`output_contract`（字段名各异，脚本自动解析） |
| `/input/task.md` | 人类可读任务说明；可能限定章节、语言、输出格式 |
| 论文原件 | PDF / DOCX / TXT / MD / HTML；也可能有图表截图 |
| `/app/work` | 中间状态（可随时中断、续跑） |
| `/app/output` | 交付物，含 `result.json` |

依赖：Python 3.8+ 标准库即可运行（命令里的 `python3` 若不存在，用 `python` 或 `$PYTHON`）；有 `pymupdf`/`pypdf`/`python-docx` 时抽取质量更好，缺失自动降级并在 `meta.json` 记录 `backend`；有 `tesseract` 时扫描件可自动 OCR。不联网。

**先读实际文件，不要根据文件名或领域标签假设内容。** `case.json` 的 `materials` 若为空，脚本会扫描 `/input` 下的文档；任务文本里点名的文件也会纳入。

## 4. 五条硬规则（违反即返工）

1. **不概括、不改写**：逐段对应，一段不少、不加解释性扩写。
2. **段号稳定**：`unit_id`（U0001…）与锚点（`p.3 ¶2`）不得改动；不得合并、拆分或重排段落。
3. **编号原样**：数字、单位、百分号、公式、`Fig./Table/Eq./Section` 编号、`[n]`、`(Author, 2020)` 一律保留；不做单位换算、不改引用格式、不省略。
4. **术语锁定**：以 `term_table.tsv` 的 `target` 为准；确需改译，先改表、再用 `lock` 重锁并留痕，不得在正文里"随手换个说法"。
5. **不确定就标记**：看不清、公式为图片、原文残缺处写 `⟦?⟧` 并在 `notes` 说明；**绝不编造**数据、公式、文献或页码。

## 5. 七步流程

设 `SKILL=/skills/weekly-skill`，下文命令均可在任意工作目录执行。每个案例使用独立的工作目录。先读 `case.json` 和 `task.md`，确认全文或指定章节、目标语言、输入材料和所需输出字段。

### Step 0 侦察与抽取（0 次模型请求）

```bash
python3 $SKILL/scripts/litpipe.py prep --input /input --work /app/work --output /app/output
```

读返回的 JSON：`units`（段数）、`words`、`text_layer`、`blocked`、`warnings`、`scope_hint`。
`blocked=true` 表示没有可翻译文本 → 先试 `litpipe.py ocr`（见 §8），仍不行就人工转写，不要硬译。

### Step 1 分段体检（0 次请求，必做）

```bash
sed -n '1,60p' /app/work/units.preview.md
```

确认三件事：阅读顺序（双栏是否先左后右）、标题/图注/公式是否被正确归类、有没有明显断裂（半句结尾）。
如果任务只要某几节，用 `batch` 的范围参数限定，不要靠"跳过不译"：

```bash
python3 $SKILL/scripts/litpipe.py batch --scope-sections 2,3   # 或 --scope-pages 3-6
```

### Step 2 建立并锁定术语表（1 次请求）

```bash
python3 $SKILL/scripts/litpipe.py terms --work /app/work --top 60
```

产出：
- `terms.candidates.tsv`：候选术语、频次、首现段、核心词表建议值（`seed_target`）与置信度；
- `terms.todo.tsv`：需要你给译名的领域术语（按分值排序，取前 30–40 条即可）；
- `terms.context.md`：标题序列 + 开头段落，用于判断领域与词义。

**一次请求内**完成：读这三个文件 → 写 `/app/work/terms.agent.tsv`（两列：`source<TAB>target`，可加 `abbr`、`note`）→ 锁定：

```bash
python3 $SKILL/scripts/litpipe.py lock --work /app/work --output /app/output \
        --glossary /app/work/terms.agent.tsv --accept-seeds
```

`--accept-seeds` 只锁定核心词表里**高置信**的条目；`confidence=medium` 的多译名术语（如 pressure 压力/压强、simulation 模拟/仿真、resilience 韧性/恢复力）必须由你判断后写进 `terms.agent.tsv`，不会自动锁。
没有人工确认的条目在报告中列为"核心词表建议值"，不冒充已确认。

术语表列：`source  target  abbr  domain  status  first_unit  note`。

### Step 3 分批翻译（每批 1 次请求，主力开销）

```bash
python3 $SKILL/scripts/litpipe.py batch --work /app/work --target-words 900 --max-units 14
```

每个 `batches/B00N.json` 含：待译段落（`unit_id`、`anchor`、`kind`、`source`、前后各一句上下文）、本批术语子表、硬性约束、输出格式。

**逐批处理**：读 batch → 输出 JSON → 回收：

```bash
python3 $SKILL/scripts/litpipe.py ingest --work /app/work \
        --batch /app/work/batches/B001.json --result /app/work/batches/B001.out.json
```

模型输出格式（只输出这个 JSON，不要解释）：

```json
{"batch_id": "B001",
 "translations": [
   {"unit_id": "U0012", "translation": "……", "notes": "术语/难点说明，可空"}
 ]}
```

批内要求（已写进 batch 文件，仍需遵守）：
- 每段都译，`unit_id` 原样返回；不合并、不拆分、不跳过；
- 术语按 `glossary` 的 `target`；首次出现写「中文（English, ABBR）」，之后用中文或缩写；
- 数字、单位、公式、图表与公式编号、文献标记原样保留；
- 标题译成中文标题；图注/表注译成中文题注并保留 `Fig. 1`/`Table 2` 编号；
- 公式段保留公式本体与 `(n)`；表格按行翻译，保留 `|` 分隔与数字；
- 看不清写 `⟦?⟧`，不要猜。

`ingest` 会校验 unit_id 是否属于该批、译文是否为空；被拒的条目会列出来，**不要忽略**。

每完成 2–3 批跑一次装配（成本为 0），保证随时有可交付的中间结果：

```bash
python3 $SKILL/scripts/litpipe.py assemble --work /app/work --output /app/output
```

### Step 4 术语回填（0–1 次请求，可选）

```bash
python3 $SKILL/scripts/litpipe.py fix --work /app/work            # 预览
python3 $SKILL/scripts/litpipe.py fix --work /app/work --apply    # 写入并留痕
```

只替换术语表已认定的异译（`term_variants.tsv` + 你显式给的 `--set 旧=新`），逐条写入 `changes.jsonl`（unit_id、原词、新词、次数）。默认 dry-run，先看清再 `--apply`。

### Step 5 核验（0 次请求）

```bash
python3 $SKILL/scripts/litpipe.py check --work /app/work --output /app/output
```

返回 `coverage`、`term_consistency`、`number_fidelity`、`citation_fidelity`、`negation_ok` 与问题分布。
明细在 `/app/work/qa_issues.json`：每条含 `unit_id`、`anchor`、原文片段、译文片段、处置建议。

### Step 6 定向重译（最多一轮，1–2 次请求）

只重译被标记的段落，不重跑全文：

```bash
python3 $SKILL/scripts/litpipe.py batch --work /app/work --redo-flagged --target-words 700
```

然后照 Step 3 的 `ingest` 回收。修完再 `check`；指标没到 §10 的阈值就在 `result.json` 里如实标 `partial` 并列出待人工确认项，**不要为了好看反复重跑**。

### Step 7 装配与自检（0 次请求）

```bash
python3 $SKILL/scripts/litpipe.py assemble --work /app/work --output /app/output --final
```

产出 §9 的全部文件。最后照 §10 清单逐项核对；必要时补 `--summary`、`--answers`、`--uncertainty`（见 §9）。

## 6. 预算与取舍（64 次请求 / 900 秒 / 单次 16k tokens）

| 环节 | 请求数 | 说明 |
|---|---|---|
| prep / terms / lock / batch / check / fix / assemble | 0 | 纯脚本 |
| 术语判定 | 1 | 一次决定 30–40 条术语 |
| 分批翻译 | 每 700–1100 词 1 次 | 6000 词论文约 6–8 次 |
| 定向重译 | 1–2 | 只处理 error 级标记 |
| 合计 | 约 10–14 次 | 留足余量给异常重试 |

- 单批别超过 `--target-words 1200`：输出会逼近 16k token 上限，截断后整批要重来。
- 时间不够时**先保范围**：按 `abstract → results/conclusion → methods → introduction` 的顺序译，其余在 `result.json` 标 `partial` 并说明未译范围，不要交半截句子。
- 图表题注、公式段权重高：它们承载编号与量纲，优先译。

## 7. 术语表规则

- **首现**：`中文全称（English Full Name, ABBR）`；后文用中文简称或缩写，全文只用一种。
- **跨位置一致**：标题、摘要、正文、图注、表注、结论使用同一译名——`check` 对所有 unit 一视同仁，图注不例外。
- **不译项**：基因/蛋白/软件/标准号/单位符号保持原文；`in vitro`、`et al.` 等按学科惯例。
- **改译必须留痕**：`lock --set old=new` 或改 `terms.agent.tsv` 后重锁；`changes.jsonl` 会记录"从哪个译名改到哪个"。
- 核心词表（`resources/glossary_core.tsv`，108 条）是**建议**，不是权威；领域冲突时以原文语境为准并覆盖。

## 8. 异常处置

| 情况 | 判定 | 处置（写进 status / uncertainty） |
|---|---|---|
| 无文本层（扫描件） | `prep` 返回 `blocked=true`，`text_layer=missing` | 先 `litpipe.py ocr --work /app/work`：有 tesseract 则自动逐页 OCR 出转写稿；没有则给出页图，按图人工/视觉转写。转写稿须带 `<!-- page N -->` 分页，再用 `prep --text-override` 重跑；模糊处保留 `⟦?⟧` |
| 扫描模糊/缺字 | 抽取出现 `�` 或成片 `?` | 标 `⟦?⟧` + notes 写"原件模糊"；数字/公式一律进人工确认清单 |
| 公式、表格是图片 | 页内有图片块且无对应文本 | 保留编号与位置，译 `[公式 (3) 见图，未解析]`；不得凭空写出公式 |
| 参考文献无法解析 | `kind=reference` 条目残缺 | 参考文献整体保留原文（`passthrough`），在 `uncertainty` 说明"未逐条核对" |
| 原文残缺/语言混杂 | 段内中英混排、断句 | 中文部分保留原文并标 `passthrough`；英文部分照译；缺句标 `⟦原文缺失⟧` |
| 多份材料 | `docs>1` | 分别给 `D1/D2` 前缀锚点，术语表共用；`case_id` 只出现一次 |
| 超长文/超预算 | 词数 > 12000 或时间不足 | 按 §6 顺序限范围，`status=partial`，`uncertainty` 写清未译章节 |
| 契约字段无法满足 | `contract` 报 `gaps` | 字段置 `null` 并写 `_missing_reason`；**不编造**内容填充 |

## 9. 输出契约

`/app/output/result.json` 一定包含：

| 字段 | 内容 |
|---|---|
| `case_id` | 原样回填 |
| `status` | `success` / `partial` / `failed` / `refused`（有未译段或 error 级问题即 `partial`） |
| `main_result.bilingual[]` | 每段：`unit_id`、`anchor`、`section`、`kind`、`source`、`translation`、`status`、`notes`、`flags` |
| `main_result.answers[]` | 若任务含问答题：`question`、`answer`、`evidence{unit_id, quote, anchor}`、`confidence` |
| `term_table[]` | 术语表全量（含 `status`：`locked` / `seed-locked`） |
| `evidence` | 锚点表、页码映射、实际选定范围内各类块的计数 |
| `qa` | 五项指标、问题分布、`needs_human` 清单 |
| `sources` | 每份输入的路径、sha256、定位方式 |
| `uncertainty[]` | 不确定项：是什么、为什么、谁来接管 |
| `changes[]` | 术语改译/回填记录 |
| `runtime` | 起止时间、耗时；实际请求数由平台记录 |
| `artifacts[]` | 交付文件清单 |

`case.json` 里的 `output_contract` 会被自动解析：能映射的字段按别名表填入，无法映射的置 `null` 并在 `contract_gaps` 说明原因。查映射：

```bash
python3 $SKILL/scripts/litpipe.py contract --case /input/case.json --work /app/work
```

其他交付物：`bilingual.md`（打印友好）、`bilingual.csv`（机器可读）、`bilingual.html`（左右对照、可直接打印）、`term_table.tsv`、`qa_report.md`、`units.source.jsonl`、`units.translated.jsonl`、`run_log.jsonl`。

案例另有专属字段时，把根据材料完成的字段值写入 JSON 对象，使用 `assemble --fields /app/work/case-fields.json` 合入结果。键名、值类型及嵌套结构遵循原始契约。材料不足时保留缺口和依据，核对最终 `contract_gaps`。

可选入参：`--answers answers.json`（结构见 `resources/output_contract.md` §3）、`--summary summary.md`（契约要摘要时）、`--uncertainty extra.json`（补充不确定项）。

## 10. 交付前自检清单

- [ ] `result.json` 有 `case_id`、`status`、契约字段；`contract_gaps` 为空或已解释
- [ ] 非 `passthrough` 段全部有译文；`coverage=1`，否则 `status=partial` 且写明缺口
- [ ] `term_consistency ≥ 0.98`、`number_fidelity ≥ 0.99`、`citation_fidelity ≥ 0.99`
- [ ] 图注、表注、公式段、参考文献在 `evidence.coverage` 中有计数，没有整类遗漏
- [ ] `needs_human` 每条都有处置说明，没有"待定"悬空
- [ ] `uncertainty` 覆盖：`⟦?⟧`、图片公式、缺文本层、未解析引用
- [ ] 没有出现原文没有的数字、结论或文献；没有把 `may` 译成"证明"
- [ ] `bilingual.html` 能打开、左右两栏对齐、锚点可见

## 11. 资源清单与限制

| 文件 | 作用 |
|---|---|
| `scripts/litpipe.py` | 唯一入口：prep/ocr/terms/lock/batch/ingest/check/fix/assemble/contract/selftest |
| `scripts/extract.py` | 抽取、清洗、阅读顺序、分段、锚点 |
| `scripts/checks.py` | 六类核验、指标计算、术语回填 |
| `resources/glossary_core.tsv` | 108 条核心术语（带置信度，medium 需人工判断） |
| `resources/term_variants.tsv` | 39 组常见异译，供回填与提示 |
| `resources/style_guide.md` | 译法细则：编号、单位、公式、引用、缩写、语态 |
| `resources/verify_rules.md` | 每个检查码的含义、级别、处置 |
| `resources/output_contract.md` | 字段定义、别名映射、状态语义 |
| `resources/workflow.md` | 命令手册 + 预算演算 + 最小示例 |
| `resources/example/` | 自撰示例（非正式案例答案），含输入、契约与示例输出 |

限制（如实告知，不要掩饰）：
- 不判断译文"文风好坏"，只保证术语、编号、覆盖、否定关系等可核查项；
- 表格为图片时只能保编号与位置，不能还原数值；
- 双栏/多栏 PDF 的阅读顺序是启发式，Step 1 必须人工确认一次；
- 参考文献默认整段保留原文，不逐条翻译；
- 单个文件 ≤500KB、总计 ≤2MB、≤50 个文本文件。
