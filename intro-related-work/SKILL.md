---
name: intro-related-work
description: 学术论文「引言 / 相关工作」写作与核验技能。当用户要求写或改论文引言(Introduction)、相关工作(Related Work)、研究背景、研究空白(research gap)、贡献陈述(contributions)、文献综述式对比，或要求核对「引文与论断是否对应」「引用覆盖是否完整」「参考文献元数据是否真实」时使用。做法是先建证据台账、引文台账与分组比较矩阵，再从台账写正文，最后用脚本逐条核对，产出可直接进论文的稿件 + 事实来源映射 + 空白推导链 + 贡献—证据绑定 + 人工确认清单。Use when drafting or revising an Introduction / Related Work section, deriving a research gap, writing contribution statements, grouping prior work into comparable lines, or auditing citation–claim correspondence and reference metadata.
---

# 引言与相关工作写作

一句话方法：**先建台账，再从台账写，最后用脚本核。** 正文里每个数字、每句对他人的转述、每条贡献，都必须能回到台账里的一行；回不去的，要么补证据，要么明确标成「作者判断」。

## 何时用 / 何时不用

**用**：写或重写 Introduction、Related Work、研究背景、motivation；把散乱文献整理成可比的分组综述；从已有文献推研究空白；写贡献条目并与图表实验对齐；核对引用覆盖与元数据；投稿前查「引用挂在具体论断上」。

**不用**：写 Methods/Results/Discussion（另一套证据规则）；纯文献检索交付（只需清单时用检索类流程）；替用户编造其论文里没有的实验结论。材料里没有的结果，一律不写。

## 输入（执行时读取，不要凭标签猜内容）

| 来源 | 用途 |
|-|-|
| `/input/case.json` | `case_id`、`output_contract`（必读，决定结果字段）、材料清单、语言、体裁约束 |
| `/input/task.md` 或 case 内任务说明 | 目标期刊/会议、篇幅、引用格式、受众、必须覆盖的主题 |
| 材料文件（PDF/TXT/MD/DOCX） | 论文自身内容（方法、图、表、实验）→ 证据台账；参考文献表 → 引文台账 |
| 模板与规则 | `templates/`、`references/`（按需读，按任务需要取用） |

路径缺失时按 `$CASE=/input/case.json`、`$WORK=/app/work`、`$OUT=/app/output` 取值；若不存在则回落到 `./input`、`./work`、`./output`，并在 `uncertainties` 里记一条。

## 输出

| 产物 | 路径 | 完成标准 |
|-|-|-|
| 引言 + 相关工作正文（可编辑 md；若任务要求 LaTeX/DOCX 则同时给） | `/app/output/draft.md` | 四段（背景/相关工作/空白/贡献）齐全且递进，引用挂在具体论断上 |
| 结构化结果 | `/app/output/result.json` | 含 `case_id` 与 `output_contract` 全部字段，附来源映射、边界、状态、不确定性 |
| 事实与来源映射 | `result.json.fact_source_map` + `work/evidence_ledger.json`、`work/citation_ledger.json` | 逐条可回溯；不新增材料外事实 |
| 版本与边界 | `result.json.version_boundary` + `/app/output/change_log.md` | 改动差异、人工确认项、材料缺口、异常 |
| 核验报告 | `work/lint_report.json` + `result.json.verification` | 脚本实跑，错误清零或逐条说明 |

## 快速路径（默认走这条，约 6 步）

```bash
S=/skills/weekly-skill            # 技能根目录；本地开发时指向本包
python3 $S/scripts/ingest.py      # 1. 读 case、抽材料文本、建 work/ 骨架
```

2. **证据台账** `work/evidence_ledger.json`
   只从材料里抄：方法步骤、图/表编号与读法、实验设置、关键数字。每条 `{id, kind, locator, quote, summary}`。**此后正文所有数字只能来自这里。**

3. **引文台账** `work/citation_ledger.json`
   每篇被引工作一行：`{key, authors, year, title, venue, doi, verified, finding, conditions, limitation, limitation_source}`。
   `verified` 只能是 `fulltext | abstract | metadata | unverified`；`limitation_source` 是 `stated`（原文说了）或 `inferred`（你推的，必须在正文用限定语）。
   查不到原文的参考文献：不许编元数据，条目留 `verified:"unverified"` 并进人工确认清单。

4. **分组矩阵** `work/comparison_matrix.md`
   先按案例要求与文献数量确定分组。只提供一篇相关来源时，写明该来源的具体限制与本文应对，避免推及整个领域。选一根分组轴（问题设定 / 方法路线 / 证据类型），按已有文献选择有意义的组；资料充足时可用 2–3 组，每组比较至少两篇；用**同一组维度**横向比（问题、数据、评价、结论、适用条件、局限），组末一句写「这一线确立了什么、止步于哪」。禁止按时间顺序罗列。
   写法见 `references/grouping.md`。

5. **空白推导 + 贡献绑定** `work/gap_derivation.json`、`work/contribution_binding.json`
   空白必须由矩阵里已引工作的共同局限推出：`from_works → shared_limitation → why_it_matters → our_move → falsifiable_claim`。
   每条贡献绑定证据锚点：`{n, text, anchors:[E3,E7], quant}`。无锚点的贡献不许写。
   写法见 `references/gap-and-contribution.md`。

案例指定了额外结果字段时，把实际完成的内容写入 `work/result_extra.json` 的 `contract_fields` 对象，键名、值类型以原始案例为准。审阅数据时同时核对对象、单位与比较方向。数值匹配本身只能说明台账记载过该值。

6. **写正文 → 核 → 出结果**

```bash
python3 $S/scripts/lint.py --fix-loop      # 6a. 机检：套话、无引文论断、孤儿引文、数字溯源、锚点、分组
python3 $S/scripts/build_result.py         # 6b. 汇总 result.json（读 output_contract 动态铺字段）
```

`lint.py` 报 `ERROR` 必须改；报 `WARN` 要么改，要么在 `work/lint_waivers.json` 逐条写理由（会进 `result.json.verification.waivers`）。改完重跑，最多 3 轮。

## 目录约定（$WORK）

```
work/
  manifest.json            ingest 产物：case 摘要、材料、语言、契约字段
  text/                    材料抽取的纯文本（.txt），PDF 扫描件另记 needs_ocr
  evidence_ledger.json     ← 写正文的唯一数字/事实来源
  citation_ledger.json     ← 唯一允许出现的引文键
  comparison_matrix.md     分组与横向比较
  gap_derivation.json      空白推导链
  contribution_binding.json 贡献↔证据
  draft.md                 正文工作稿（最终复制到 $OUT/draft.md）
  lint_report.json         机检结果
  lint_waivers.json        可选的豁免说明
```

## 七条硬规则

1. **数字必溯源**：正文里任何测量值/比例/样本量，必须出现在 `evidence_ledger` 的 `quote` 或 `summary` 里。年份、章节号、引用序号除外。
2. **引文必在册**：只能用 `citation_ledger` 里的键；需要但没读到的，写 `[[CITE_NEEDED: 论断]]` 并列入人工确认，不许先编一个 `Smith2021`。
3. **不确定就标**：原文没说的局限，用「we argue / 我们认为」+ 在 `limitation_source` 记 `inferred`；不要伪装成文献结论。
4. **禁空转铺垫**：不写「近年来受到广泛关注」「随着…的快速发展」「具有重要的理论意义和现实意义」这类不含信息的句子（中英文黑名单见 `references/style-rules.md`）。
5. **禁逐篇摘要**：Related Work 的段落单位是「一条研究路线」，不是「一篇论文」。一个段落里出现 3 篇以上且只是各自复述，就是失败。
6. **贡献必对齐**：每条贡献对应正文中的方法/图/表/实验位置；适用范围不超过证据覆盖的范围（不写「适用于所有场景」）。
7. **不新增材料外事实**：不引入材料里没有的文献、数据、对比对象。做不到的部分写 `status: partial` 并列明缺口。

## 异常处理（先自愈，再降级，最后如实标注）

| 情况 | 处置 |
|-|-|
| `/input/case.json` 缺失或字段不全 | 用 `task.md` + 目录里的材料推；缺失项按常识默认并在 `uncertainties` 注明默认值；仍无法定位任务→`status:"partial"` 且不产出正文 |
| 材料是扫描版 PDF（每页字符 < 50） | 标 `needs_ocr`；有 OCR 工具则跑，没有就只用可读页并在 `limits` 说明覆盖页范围 |
| 参考文献表缺失/无元数据 | 引文台账只登记正文实际提到的键，`verified:"unverified"`，不给 DOI、卷期页码；`citation_coverage` 记 `no_reference_list` |
| 语言与任务不一致 | 以 case 的 `language` 为准；中英各一套套话黑名单，切换后必须重跑 `lint.py --lang` |
| 目标期刊格式未知 | 默认 author–year；不确定的数字引用格式用占位并在人工确认里列出（格式规则见 `references/citation-policy.md`） |
| 找不到任何「已引工作的共同局限」 | 空白降级为 `strength:"author_judgment"`，正文用「we argue」句式，禁止写成文献共识 |
| 脚本报错/依赖缺失 | 记录命令与 stderr 到 `result.json.verification.commands`；纯标准库路径始终可用，不要因此中断交付 |

## 自查（交付前 30 秒）

- 四段能否各用一句话概括，且后一段由前一段逼出来？（背景→问题→空白→我们）
- 把 Related Work 每段首句连起来读，是不是三条并列的研究路线，而不是三段时间线？
- 随机抽 3 条贡献，能否立刻指到具体图/表/小节/数字？指不到的删掉。
- 随机抽 3 条引用，能否说出它支持的那半句话？说不出的，要么移动引用位置，要么删。
- `lint.py` 是否 0 ERROR？WARN 是否都有豁免理由？

需要更细的做法时再读 `references/`（一次最多 2 篇）：`workflow.md`（全流程与检查点）、`grouping.md`（分组与矩阵）、`gap-and-contribution.md`（空白推导/贡献绑定）、`citation-policy.md`（元数据与格式）、`style-rules.md`（句法与黑名单）、`output-contract.md`（result.json 字段）、`failure-modes.md`（基础 Agent 的 9 类典型失败与对应检查）。
