# intro-related-work — 引言与相关工作写作技能

一个可被 Agent 调用的写作技能：把「论文材料 + 文献库 + 任务要求」变成**可直接进论文**的 Introduction 与 Related Work，同时交出可逐条回溯的来源映射、空白推导链、贡献—证据绑定与人工确认清单。

## 为什么不是「让模型直接写」

直接写引言的三类默认故障是可复现的（详见 `references/failure-modes.md`）：套话开篇、逐篇摘要拼接、空白靠宣布。根因不是模型强弱，而是**没有外部记忆**——材料一长，模型就用先验知识补细节；写完又由同一个过程自评，于是自洽但不正确。

本技能把这件事拆成三段，各段有独立产物：

```
台账（可写什么） → 写作（怎么写） → 机检（是否对得上）
E 证据台账 / C 引文台账 / M 比较矩阵 → draft.md → lint_report.json
```

关键约束：正文里的每个数字、每句对他人的转述、每条贡献，都必须能回到台账里的一行；回不去的要么补证据，要么标成作者判断。

## 安装

技能目录内无第三方依赖，只需要 Python 3.9+（仅用标准库）。

```bash
# 目录内容直接放到技能根即可，例如：
cp -r . /skills/weekly-skill/
ls /skills/weekly-skill/SKILL.md
```

可选增强（缺失时自动降级，不阻断）：

| 能力 | 依赖 | 缺失后果 |
|-|-|-|
| PDF 文本抽取 | `pymupdf` / `pypdf` / `pdftotext` 任一 | 依次降级到裸流解压；仍失败则标 `needs_ocr` |
| `.docx` 材料读取 | 标准库 `zipfile`（内置） | 无 |
| docx/tex 导出 | 标准库 `zipfile`（内置） | 无 |
| LaTeX→PDF 预览 | 平台 `latex-compiler` 工具（或本机 xelatex） | 只给 `.tex`，不上 PDF 预览 |

## 运行

平台约定路径：输入 `/input/case.json` + `/input/task.md`，工作区 `/app/work`，产出 `/app/output`。

```bash
S=/skills/weekly-skill

# 1) 读输入、抽材料、建工作区骨架
python3 $S/scripts/ingest.py

# 2) 写四份工作产物（Agent 完成）：
#    work/evidence_ledger.json  work/citation_ledger.json
#    work/comparison_matrix.md  work/gap_derivation.json  work/contribution_binding.json
#    work/draft.md

# 3) 机检 → 汇总 → 交叉校验（一条命令等价）
python3 $S/scripts/run_all.py

# 或分步
python3 $S/scripts/lint.py --fix-loop
python3 $S/scripts/build_result.py
python3 $S/scripts/build_result.py --check
```

产物：`/app/output/result.json`、`draft.md`、`change_log.md`、`uncertainties.md`；可选 `draft.docx`、`draft.tex`。

## 脚本职责

| 脚本 | 职责 | 主要参数 |
|-|-|-|
| `scripts/ingest.py` | 读 case、抽材料文本、推断语言/体裁/引用格式、铺骨架 | `--case --work --out --input-dir --lang --force` |
| `scripts/lint.py` | 9 类确定性检查（见下），输出 `work/lint_report.json` | `--work --draft --lang --strict --fix-loop --json-only` |
| `scripts/build_result.py` | 汇总 `result.json`（按 `output_contract` 动态铺字段）、自动生成来源映射 | `--work --out --case --check` |
| `scripts/export.py` | md → docx / tex（内容源不变，只换壳） | `--src --out --format` |
| `scripts/run_all.py` | 串起 ingest → lint → build → check，返回最差退出码 | `--case --work --out --lang --strict --ingest-only` |

## 机检项（`lint.py`）

| 检查 ID | 级别 | 判据 |
|-|-|-|
| `matrix_missing` / `matrix_no_group` / `group_min_size` | ERROR / WARN | 分组数 2–3、每组 ≥2 篇、共同局限列非空、有判词 |
| `zh_* / en_*`（套话） | WARN，密度 ≥3 升 ERROR | 27 条中英套话正则，见 `references/boilerplate.json` |
| `cite_unknown` | ERROR | 正文引了台账里没有的键 |
| `cite_orphan` / `cite_unresolved` / `cite_placeholder` | WARN | 台账未被引 / 作者-年份未匹配 / 占位残留 |
| `cite_numeric_range` / `cite_numeric_no_refs` | ERROR | 编号越界；numeric 格式却无参考文献表 |
| `number_provenance` | ERROR | 正文测量值不在证据/引文台账中（自动排除章节号、图表号、年份） |
| `anchor_missing` / `anchor_unknown` | ERROR | 贡献无锚点 / 锚点 id 不存在 |
| `scope_overreach` / `quant_not_in_draft` | WARN | 适用范围超出证据 / 量化值未出现在正文 |
| `gap_chain_broken` / `gap_from_works` / `gap_strength` | ERROR | 空白推导链缺项、共享局限少于 2 篇、strength 非两档之一 |
| `section_missing` | ERROR | 缺背景/相关工作/贡献 |
| `length_short` / `length_long` | WARN | 篇幅偏离目标 ±25% |
| `metadata_incomplete` / `cite_unverified` | WARN | 元数据缺项、未核验条目未进人工确认 |

`--fix-loop` 会与上一轮报告做差异比较，打印「已修复 / 新增 / 残留」，避免盲目改稿。

## 目录

```
SKILL.md                     技能入口：何时用、输入输出、六步快速路径、七条硬规则、异常处理
references/
  workflow.md                全流程 9 步 + 8 个检查点 + 时间预算
  grouping.md                分组轴选择、比较矩阵 6 列、组末判词四种句式、症状→改法
  gap-and-contribution.md    空白三条件、五步推导链、贡献四要素、覆盖矩阵
  citation-policy.md         核验四等级、元数据来源、三种引用格式、覆盖五底线
  style-rules.md             中英套话黑名单、段落功能表、限定语分级、改写示例
  output-contract.md         result.json 字段语义与动态铺字段规则
  failure-modes.md           基础 Agent 九类失败 + 对应拦截点 + 本技能边界
  boilerplate.json           套话正则数据（可扩展，无需改代码）
scripts/                     见上表
templates/
  comparison_matrix.md       比较矩阵模板（含判词行与接口区）
  draft_skeleton.md          正文骨架（段落功能 + 自查）
  checklist.md               12 项交付核对清单
examples/
  input/                     合成示例输入（case.json / task.md / material_paper.txt）
  worked_example/            同一示例的工作产物与最终 result.json（标注为示例）
```

## 示例

`examples/worked_example/` 是一份**完整跑通的合成示例**（材料虚构，仅演示形态）：
6 篇文献 → 3 组矩阵 → 1 条推导链 → 3 条贡献 → 引言 657 字 + 相关工作 566 字，
`lint` 0 ERROR / 0 WARN，`result.json` 状态 `success`。

```bash
python3 scripts/ingest.py --case examples/input/case.json --input-dir examples/input \
                          --work /tmp/w --out /tmp/o
cp examples/worked_example/{evidence_ledger,citation_ledger,contribution_binding,gap_derivation}.json /tmp/w/
cp examples/worked_example/{comparison_matrix,draft}.md /tmp/w/
python3 scripts/run_all.py --case examples/input/case.json --work /tmp/w --out /tmp/o
```

详见 `examples/README.md`。

## 已知限制

1. **不替代读文献**：`verified:"abstract"` 只能支撑摘要级论断，深度比较必须读全文；脚本会把这类条目计入 `limits` 与人工确认。
2. **不判断学术价值**：空白是否重要由作者与评审定；技能只保证它可推导、可反驳、可填补。
3. **不做检索**：不联网找文献、不查新；只核验「你给的」是否自洽。缺引文时给占位，不编造。
4. **不做期刊排版**：导出物为通用结构（article / 最小 OOXML），不套特定期刊模板；docx 不含交叉引用域与自动编号域。
5. **套话表有限**：27 条正则覆盖高频模式，领域黑话需自行往 `boilerplate.json` 加条目（格式见文件内注释）。
6. **分组质量依赖输入的文献信息**：台账字段填得越实（尤其 `conditions` 与 `limitation`），矩阵与空白越可靠。

## 维护

- 新增套话：编辑 `references/boilerplate.json`，`lang` 取 `zh|en`，`severity` 取 `warn|error`，跑 `python3 scripts/lint.py --json-only` 验证正则无误。
- 新增契约字段别名：在 `scripts/build_result.py` 的 `CONTRACT_ALIASES` 加一行（归一后小写、非字母数字转 `_`）。
- 版本记录：技能内不带 `__version__`；以 `SKILL.md` 的方法变更 + `references/failure-modes.md` 的失败清单增删为准。改动套话表或判据时，请在 `failure-modes.md` 补一条「这条失败由哪个检查拦住」。
