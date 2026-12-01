---
name: nanopub-reader
description: Read a scientific paper (PDF or plain text) and return atomic, individually checkable claims, each bound to the minimal verbatim evidence span with a reversible page/character locator, full provenance, and a machine-readable nanopublication export (JSON-LD / TriG / CSV). Use when a task asks to decompose a paper's conclusions into claims, to attach evidence and provenance to each claim, to audit whether a quoted span really supports a statement, or to export claims in nanopublication form. Deterministic scripts verify every quote; the model only reads and judges.
license: MIT
metadata:
  version: "1.3.0"
  method: atomic-decomposition-v3
  schema: np-reader/result/1.0
  updated: "2026-12-01"
---

# Nanopub Reader

把一个「结论段落」拆成若干条**各自可判真假**的断言，给每条断言绑定**最小充分证据片段**和**可回到原文的定位**，输出**机器可直接解析**的纳米出版物结构。模型负责读懂，脚本负责核对；凡是脚本核对不了的东西，一律写成"未支持/不确定"，不写成事实。

---

## 1. 什么时候用 / 不用

**用**：文献阅读题、"这条结论能不能拆成几条"、证据对齐、溯源元数据补全、综述断言入库、审稿式核查（"你引的这句话真的支持这个说法吗"）。

**不用**：整篇摘要或翻译；图表数值复现；需要领域知识才能判定的机制推断（本 Skill 只标注不确定，不替你下结论）；无文本层的扫描件单独使用（须先 OCR，见 §8）。

---

## 2. 运行契约

平台把材料放在 `/input`，工作区 `/app/work`，产物写 `/app/output`。`case.json` 里的材料路径可能是相对路径（相对 case.json 所在目录）。

**开工顺序**：先读 `/input/task.md`（题目要求、条数、字段、语言），再读 `case.json`（`case_id`、材料、`output_contract`），最后才跑脚本。同时满足 task.md 指定的条数、语言和 case.json 的原始交付字段，并在 `result.json.task` 里如实回显。

下文命令里的 `scripts/…` 都相对**本 SKILL.md 所在目录**（平台安装在 `/skills/weekly-skill`）。若当前 cwd 不是那里，先 `cd /skills/weekly-skill` 或用绝对路径；不要假设 cwd。

```bash
# 一条命令跑完（有 claims 草稿时）
python scripts/np_run.py --case /input/case.json \
       --claims /app/work/claims.draft.json \
       --workdir /app/work --outdir /app/output
```

多份材料时，先省略草稿运行一次，读 /app/work/source_index.json，按每份材料的 doc.json 和候选清单建表。草稿每条 claim 加 source_id（如 D2），各来源独立核对引文，再汇总。顶层结果保留来源 ID、文件哈希和引文位置。单份材料直接使用原草稿格式。

首次运行可以省略 `--claims` 生成候选清单。逐页核查原文、图表、数据适用范围和作者自述的局限，按案例要求写草稿。对于案例专有字段（例如带原文定位的 `study_limitations`），把实际内容写为 JSON 对象，再以 `--fields /app/work/case-fields.json` 传入。导出后逐项对照原始 output_contract 的字段、类型和文件格式；脚本仅核对顶层字段存在性。完整纳米出版物位于 `result.json.nanopublications`，未得到充分支持的候选保留在 `claims` 和边界记录中。定位和关键词检查不能代替对句意、条件、限定语及统计含义的阅读判断。

退出码即状态，不要猜：

| 码 | 含义 | 该做什么 |
|-|-|-|
| 0 | 跑通（`result.json.status` 再细分 success/partial） | 读 `result.json` 的 `status_reason` |
| 2 | **needs_claims**：候选清单已生成，等读者写 claims | 按 §4 写 claims，再带 `--claims` 重跑。这是设计好的交接点，不是失败 |
| 3 | 材料不可读 / 无文本层 | 按 §8 走 OCR 或报告 stuck |
| 4 | 单独调用 np_bind.py 的 --strict 模式发现 error 级问题 | 核对 claim 或证据 |

单步也可单独调用：`np_extract.py` → `np_candidates.py` → `np_bind.py` → `np_validate.py` → `np_export.py`（参数见各脚本 `--help`）。

依赖：Python ≥ 3.9。PDF 解析优先 `pymupdf`，缺失时依次退到 `pdfminer.six` → `pdftotext` → `pypdf`；全缺则退出码 3。图表渲染需 `matplotlib`，缺则跳过图并在 `uncertainty` 里写明。除上述可选包外只用标准库。

---

## 3. 三步工作流

**A. 提取（脚本，确定性）**
`np_extract.py` 把 PDF 变成 `doc.json`：每页规范文本 + 每个 block/line 的字符区间与 bbox + 章节标签 + 句索引。所有定位都是这里算出来的，**不接受人手输入页码**。规范化包含 NFKC、连字/引号/破折号折叠、跨行连字符拼接。

**B. 阅读（模型，判断题）**
看 `candidates.jsonl`（`np_candidates.py` 产出：每句的 anchor、命中的关系线索、数字、模糊限制语、引用标记、预处理分数）。挑出承载结论的句子，按 §4 写成 claims。**引用要整句复制**（或用 `np_bind` 的 `EVIDENCE_NOT_MINIMAL` 提示回缩），不要凭记忆改写。

**C. 校验与导出（脚本，确定性）**
`np_bind.py` 逐条定位引文 → 算 locator → 查锚点覆盖/关系强度/极性/数字 → 打分；`np_validate.py` 做整集质检（过宽、范围丢失、主体混淆、重复、冲突、溯源缺失）；`np_export.py` 出 JSON-LD / TriG / CSV / result.json / 图。

---

## 4. 断言怎么写（硬规则）

1. **一句一个谓词**。出现「and/whereas/；」连接两个可独立判真假的谓语 → 拆开，否则 `CLAIM_TOO_BROAD`。
2. **主体用原文的实体名**，不要用"本研究/该方法"这类指代（`SUBJECT_CONFUSION` 的来源）。
3. **关系必须取自受控词表**（`vocab/relations.yaml`）。关联不能写成因果：`ASSOCIATES_WITH` 断言成 `CAUSES` 会被判 `RELATION_UPGRADE`，因为证据句里最大的线索强度不够。
4. **条件/范围进 `conditions[]`**："in mice"、"at day 7"、"in predicate position"、"n = 48"。原文有限定而断言没有 → `SCOPE_LOST`。
5. **数字必须能在证据片段里逐字找到**（含千分位空格、`>93%` 这类比较符）。找不到 → `NUMBER_NOT_IN_EVIDENCE`，先怀疑自己抄错。
6. **引用他人工作**：该句在 introduction/related work 且带引用标记，且不是本文结论 → `asserts_own_result: false`，否则 `CITATION_AS_EVIDENCE`。
7. 同一估计的点值、置信区间与比较组要写在一起。只有对应不同谓词、样本或观察结果时才拆分。

---

## 5. 证据怎么选（最小充分）

| 情形 | 取什么 |
|-|-|
| 一句话同时含主体、关系、客体、数字 | 就这一句 |
| 主语是代词或"this meta-analysis" | 向前扩到先行句，直到主体名词出现（`np_bind` 会给 `EVIDENCE_NOT_MINIMAL` 反向提示：能缩就缩） |
| 数字来自表格/图 | 核对图表本体、单位和适用条件。题注单独不足以支持未在题注出现的数字。引用可定位的图表题注时，记录图表编号和字符区间。 |
| 结论散在两句、彼此依赖 | 两句都收，`minimal_span` 会记录可缩到哪一句 |
| 找不到支持片段 | **不写这条 claim**；写进 `boundaries.not_reported`，附上你搜过的关键词 |

引文录入保留负号、小数点、比较符和单位。匹配仅容许排版空白及行末断词差异。重复引文提交精确 anchor。在 doc.json 的同页字符区间逐字回放；只给 page_hint 时，查找限于指定页。如果一条结论依赖限定条件或多项数值，缩短引文后重新核对这些信息。

定位格式统一为 `p{页}:c{起}-{止}`（规范文本字符偏移），另附 `block_id` / `sentence_ids` / `section` / `bbox`，可逆：`doc.json.pages[p-1].text[start:end]` 必然等于 `quote`。

---

## 6. 质量门

error 会让该条 `status=partial`；warn 保留但记账；info 只提示。

| 代码 | 级 | 触发 | 处置 |
|-|-|-|-|
| `EVIDENCE_NOT_FOUND` | error | 引文在全文找不到（含宽松匹配失败） | 复制原句；或标 unsupported |
| `EVIDENCE_PARTIAL_MATCH` | error | 只有部分匹配，给出匹配率与候选片段 | 同上，先看候选 |
| `EVIDENCE_MISSING` | error | 该 claim 无 evidence | 补证据或删 claim |
| `EVIDENCE_INSUFFICIENT` | warn | 支持度 < 0.55，或 evidence_type 为间接 | 补直接证据，或标 unsupported |
| `EVIDENCE_NOT_MINIMAL` | info | 引文跨多句，但一句已覆盖全部锚点 | 收窄到给定最小片段 |
| `RELATION_UPGRADE` | error | 断言关系强度 > 证据里最强线索（仅同一强度轴内比较） | 降级到实际线索 |
| `POLARITY_MISMATCH` | error | 断言肯定/否定与片段相反 | 改极性或换片段 |
| `NUMBER_NOT_IN_EVIDENCE` | error | 断言数字不在片段中 | 核对数字/单位 |
| `EVIDENCE_ANCHOR_MISSING` | warn | 主体/客体锚点覆盖率 < 60% | 扩到点名主体与客体的那句 |
| `CLAIM_TOO_BROAD` | warn | 并列谓语 / 多单位 / >45 词 | 拆分 |
| `SCOPE_LOST` | warn | 片段限定人群或条件，断言没写 | 写进 conditions |
| `CONDITION_NOT_IN_EVIDENCE` | warn | conditions 的词（尤其数字）不在片段里 | 换片段或删条件 |
| `SUBJECT_CONFUSION` | warn | 断言主语与片段主语重合 < 50% | 用片段里的主语重述 |
| `CITATION_AS_EVIDENCE` | warn | 背景段落被当作本文结论 | 标 `asserts_own_result: false` |
| `OWN_RESULT_FROM_BACKGROUND` | warn | 同上，在 validate 阶段再查一次 | 同上 |
| `DUPLICATE_CLAIM` | warn | 断言、实体角色、极性、条件和数值单位一致 | 合并证据 |
| `CLAIM_CONFLICT` | warn | 同主体/关系/客体但极性或数值不同 | 用 conditions 区分，或回原文裁决 |
| `PROVENANCE_INCOMPLETE` | warn | 缺 title/year/sha256 等 | 从首页或 case.json 补 |

判据都写在 issue 的 `basis` 里（缺哪些词、覆盖率多少、片段里有哪些数字），可以逐条复核，不接受"看起来不对"这种理由。

---

## 7. 输出

`/app/output/`：

| 文件 | 内容 |
|-|-|
| `result.json` | 主交付：`case_id` / `status` / `status_reason` / `material` / `summary` / `claims` / `quality` / `boundaries` / `uncertainty` / `output_contract` / `run` |
| `nanopubs.jsonld` | 每条充分支持的断言输出 Head、Assertion、Provenance、PublicationInfo 四个命名图 |
| `nanopubs.trig` | 同上，TriG 序列化，可直接被三元组库读入 |
| `claims.csv` | 扁平表，便于人工逐行核对与 Excel 复核 |
| `claims.json` | 全量内部记录（含每项检查的中间值） |
| `figures/claim_support.png` | 每条断言的证据支持度 + 质量旗标分布 |
| `figures/evidence/*.png` | 证据片段在原文上的高亮截图（pymupdf 可用时），可直接肉眼核对定位 |
| `run.log` | 每一步的命令、退出码、耗时 |

`result.json` 里三段必须齐全：**阅读结果**（claims）、**证据与边界**（`boundaries.supported / weak_or_unsupported / not_reported / unresolved`）、**运行状态**（`status` + `status_reason` + `uncertainty`）。字段逐条定义见 `references/field_dictionary.md`。

---

## 8. 异常处理

| 情况 | 行为 |
|-|-|
| 无文本层（扫描件） | 退出码 3，`text_layer.present=false`，`action` 写明用平台 OCR/pdf-text 工具，OCR 后按 `.txt` 重跑，状态记 `partial` |
| 文本层稀疏（<350 字符/页） | 继续跑，`text_layer.quality=poor`，`uncertainty` 提示逐条核验 |
| 无 bbox（非 pymupdf 后端） | 文本定位仍有效，跳过截图，`uncertainty` 注明 |
| 证据在图上/表里 | `evidence_type=figure_table`，定位到 caption，`object_id` 记 `table 1` / `figure 3` |
| 引文跨图表 | 允许，但必须给 caption 的 locator；不给就当 unsupported |
| 找不到支持片段 | claim 保留，`binding_status=unbound`，进 `boundaries.not_reported`，**不编造引文** |
| 断言与证据冲突 | `support=contradicts` + `CLAIM_CONFLICT`，两条都留 |
| 字段缺失 | `PROVENANCE_INCOMPLETE`，缺什么写什么，不用默认值填 |
| 一个 case 多个材料 | 按 source_id 分别核对引文，来源和处理状态写入 `result.json.sources` |

---

## 9. 自检

```bash
python scripts/np_selfcheck.py     # 29 项断言，全过才退出 0
```

自检用的是 `tests/fixture_abstract.txt` + `tests/flawed_claims.json`：11 条断言里 9 条是**故意写错**的（编造引文、关联升级为因果、改数字、翻极性、一句话两谓语、丢范围、条件不在证据里、无证据、把别人结论当自己的），每条都必须触发它对应的旗标，唯一正确的那条必须判为 `supports`。自检跑不通，说明质量门失效，不要提交。

---

## 10. 限制（请照实转述）

- 章节边界靠字号+标题词表推断，非编号小标题可能漏判；`uncertainty` 会固定提示这一条。
- 关系词表覆盖实证类论文的常见谓词，不含领域专用谓词（如医学的 `contraindicates`）；需要时在 `vocab/relations.yaml` 加一行，`strength` 与 `family` 必须一起给。
- "最小充分"是启发式：以锚点覆盖 + 句子边界判定，不做语义推理；跨句指代需读者自己扩。
- 断言的**真值**不由本 Skill 判定，只判定"这段原文是否支持这句话"。原文本身错误，本 Skill 忠实传递。
- 表格数值若被 PDF 抽成图（矢量字形），文本层拿不到，只能定位到 caption 并标 `figure_table`。
- 不做翻译、不做全文摘要、不做引用网络分析。

---

## 11. 版本与维护

- 版本 `1.3.0`；方法版本 `atomic-decomposition-v3`（`np_common.METHOD_VERSION`）；结果 schema `np-reader/result/1.0`。
- `nanopub_id` = `sha256(规范断言及其条件、数值、来源标识和方法版本的 JSON 编码)` 前 24 位，同一断言在同一来源上重复运行得到同一 ID，可用于去重与增量合并。
- 改匹配语义或打分公式必须同时升 `METHOD_VERSION`，否则历史 ID 会漂移。
- 词表、schema、字段字典、维护流程：`references/maintenance.md`。

## 12. 文件清单

```
SKILL.md                      本文件
scripts/np_extract.py         PDF → doc.json（定位的唯一来源）
scripts/np_candidates.py      候选工作清单（句级 anchor/线索/数字）
scripts/np_bind.py            证据定位、最小性、关系/极性/数字核对、打分
scripts/np_validate.py        整集质检、去重、冲突、置信度
scripts/np_export.py          JSON-LD / TriG / CSV / result.json / 图
scripts/np_run.py             一条命令串起全流程 + 契约回显
scripts/np_selfcheck.py       29 项自检
scripts/np_common.py          文本规范化、匹配、句子切分、哈希
vocab/relations.yaml          受控关系词表（含强度轴与升级规则）
schemas/*.schema.json         claim / nanopub / result 字段模式
references/field_dictionary.md  字段字典
references/method.md          算法与阈值
references/limitations.md     失败模式与边界
references/maintenance.md     版本、扩展、回归
examples/                     最小可跑示例（示例输出已标注）
tests/                        自检固件
```
