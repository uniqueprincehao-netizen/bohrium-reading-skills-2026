---
name: reference-citation-manager
description: 学术写作的参考文献与引用管理。为需要来源支撑的论断句插入引用并落到正确的分句，插入/删除/调序后连锁重编号并同步正文、文末列表与图表注，合并中英题名/预印本/会议版等同源重复条目并给出判据，在 GB/T 7714—2015、APA 7、IEEE、MLA、Chicago 与 BibTeX/RIS/EndNote 之间转换并补齐字段，核验条目真实性与正文—文献一致性并标出证据不足的句子。当稿件需要补引用、改引用、重排编号、去重文献、换引用格式或核查文献是否对得上时使用。
---

# 参考文献与引用管理

把一份真实稿件和一份真实文献库，变成一份引用挂得住、编号跟得上、条目收得干净、来源查得清的定稿。

## 1. 什么时候用

适用：

- 稿件里有论断句没有引用，需要判断「哪句话要来源、引用插在哪、插哪一条」。
- 已有引用被增删或章节调序，正文编号、文末列表、图表注、附录引用需要一起重排。
- 文末列表存在重复著录（中英题名、预印本与正式版、期刊与会议版、不同数据库导出）。
- 需要按 GB/T 7714—2015、APA 7、IEEE、MLA、Chicago 之一输出，或导出 BibTeX / RIS / EndNote。
- 需要核对条目是否真实存在、元数据是否错配、正文论断与所引文献是否对得上。

不适用：从零撰写文献综述；替用户凭空补一条他库里没有的文献；代替数据库做权威查新。

## 2. 一条命令跑完

```bash
python /skills/weekly-skill/scripts/citekit.py run \
  --input /input/case.json --out /app/output
```

读取原始 task.md 和 case.json，核对稿件及文献库的实际文件。路径描述对象支持 path、local_path、file、filename。运行后核对 result.json 的 sources、status_reason 和 change_records。按原始契约核对字段类型，仅用已核实值补充工具未能给出的案例专有字段。

先看清输入长什么样（不写文件，只打印结构）：

```bash
python /skills/weekly-skill/scripts/citekit.py inspect --input /input/case.json
```

只做格式转换：

```bash
python /skills/weekly-skill/scripts/citekit.py format --input /input/case.json --style apa
python /skills/weekly-skill/scripts/citekit.py format --input /input/case.json --fmt bibtex --out refs.bib
```

自检（内置合成案例，验证编号连续、占位符不泄漏、契约字段回填）：

```bash
python /skills/weekly-skill/scripts/citekit.py selftest
```

常用参数：`--style gb7714|apa|ieee|mla|chicago`、`--system numeric|author-year`、
`--min-score`（候选文献匹配门槛，默认 0.17）、`--claim-min`（论断门槛，默认 0.24）、
`--no-merge-span`（关闭多句一引）、`--max-per-sentence`（一句最多引几条，默认 2）。

`run` 的 stdout 只打印一段摘要 JSON（状态、产物、未映射契约字段），输入材料可使用带路径的 materials 列表。正文编号优先按原文末尾的显式编号与条目匹配，再按正文首次出现顺序重排。遇到重复编号，保留原标记并回查文末条目。完整结果在 `result.json`。对照实际来源核实候选的研究对象、指标和条件后再接受引用。案例专有字段可写成 JSON 对象并传给 `--fields /app/work/case-fields.json`。

## 3. 输入

读取 `/input/case.json`，并从同目录或 `/input/task.md` 读取任务说明（用于识别目标格式与要求）。字段名有别名容错，下面每组任选其一即可：

| 内容 | 可接受的键 |
|-|-|
| 稿件 | `manuscript` / `document` / `draft` / `paper` / `text` / `content` / `稿件` / `正文`；值可为正文字符串或文件路径（.md/.txt/.tex/.docx） |
| 文献库 | `library` / `references` / `bibliography` / `refs` / `sources` / `文献库`；值可为记录数组、`{items:[...]}`、BibTeX/RIS/EndNote 文本、或这些文件的路径 |
| 输出契约 | `output_contract` / `deliverables` / `required_outputs` / `输出契约`；值可为字段名数组、`{字段: 说明}` 或 JSON Schema 风格的 `{properties:{...}}` |
| 目标格式 | 任务说明文本，或 `style` 字段 |

文献库记录字段同样容错：`title/题名`、`authors/author/作者`（字符串或对象数组）、
`year/date/年`、`journal/container/booktitle/刊名`、`volume/issue/pages`、`doi`、
`type/document_type/文献类型`、`language/语种`、`abstract`、`keywords`。

稿件里已有的 `[1]`、`[1,3-5]`、`(Smith, 2020)`、`（张三，2020）`、`\cite{key}` 都会被识别；
文末「参考文献 / References」章节会被单独切出并逐条解析，用于把旧编号回溯到条目。

## 4. 输出（写入 `/app/output`）

| 文件 | 内容 |
|-|-|
| `result.json` | 主结果：状态、引用计划、文献表、去重判据、核验、编号映射、改动记录、不确定性，**并回填 output_contract 的每个字段** |
| `manuscript_cited.md` | 定稿（正文含引用标记 + 文末参考文献） |
| `manuscript_cited.docx` | 同一份定稿的可编辑 Word 版 |
| `manuscript_body_only.md` | 只含正文，便于再加工 |
| `manuscript_cited.pdf` | LibreOffice 就地渲染最终 DOCX 得到的预览。环境缺少渲染器时在 result.json 记录部分完成。 |
| `preview.html` | 自包含预览（可直接打开／打印） |
| `references.md` / `references.bib` / `references.ris` | 目标格式文献表与机器可读导出 |
| `citation_plan.json` | 每处引用的落点、句号、匹配分与依据 |
| `dedup_report.md` | 合并了什么、为什么合并、什么被判为不同文献、字段冲突保留谁 |
| `verification.md` | 来源核验与一致性检查（错误／警告／提示） |
| `change_log.md` | 逐条改动（插入、合并、重编号、证据缺口、标记告警） |
| `run_log.json` | 分步耗时、假设、异常 |

`result.json` 的键：`case_id`、`status`、`inputs`、`requirements`、`manuscript`、`references`、
`citation_plan`、`dedup`、`verification`、`numbering`、`change_log`、`uncertainty`、
`artifacts`、`summary`、`output_contract_fields`、`contract_echo`、`contract_unmapped`。
字段级规范见 `references/OUTPUT_CONTRACT.md`。

## 5. 工作流（Agent 执行顺序）

1. **看清输入**：`inspect`，确认稿件字符数、文献库条数、已有标记数、契约字段、建议命令。
2. **跑流水线**：`run`，显式传 `--style`（任务说明里写明的规范优先，其次按语种默认 GB/T 7714）。
3. **读摘要**：看 `status`、新增引用数、合并组数、警告数、`contract_unmapped` 是否为空。
4. **复核新插入的引用和存疑条目**（重点检查数字、比较方向、否定词与适用条件）：
   - `citation_plan.json` 里每条 `basis` 是否能否由所给摘要或原文具体支撑。对仅有题录的文献记录待确认，对结论相反的匹配撤回并同步更新文献表，`anchor` 是否落在 `clause_end` 而非段末；
   - `dedup.detail` 中每组 `basis` 与 `confidence`，`review` 档位是否该人工确认；
   - `verification.checks` 里 `error` 必须为 0，`warn` 逐条判断是接受还是回退。
5. **按需微调后重跑**：门槛过松（引用了不该引的）调高 `--min-score/--claim-min`；过紧（该引未引）调低。
6. **交付**：确认 `manuscript_cited.md`、`manuscript_cited.docx`、`preview.html` 存在且无 `[?]`、无 `{{C:` 残留。

不要手改 `manuscript_cited.*` 后再声称是工具结果；如手工调整，必须同步更新
`change_log` 与 `result.json` 的对应字段，并标注为人工修改。

## 6. 判断规则（摘要）

**哪些句子要引用**：含数字/比例、含「研究表明/显示/指出」等转述、含定义、含比较级与趋势、
含「已有研究多采用」这类归属性表述的句子，得分高；含「本文/如表 1/见附录」等自指句扣分。
得分 ≥ 0.50 为强需求，0.24–0.50 为弱需求，低于 0.24 不动。

**引用插在哪**：默认插在句末标点前；若一句话里多个分句、只有某个分句承载论断且该分句得分
显著高于其他分句（差 ≥ 0.12），则插在该分句的逗号前。绝不插到整段末尾，也不插到图表注附近凑数。
连续多句引用同一条文献且后句是「此外/同时/进一步」式接续（或连续 ≥ 3 句）时，合并为一次引用。

**引哪一条**：只用文献库里真实存在的条目。按题名/关键词/摘要的主题余弦与词覆盖打分，
作者名或年份在句中直接出现时加权；中文句配英文库时走中英术语对译软匹配
（`resources/lexicon_zh_en.txt`）。最高分需 ≥ `--min-score` 才插；两条分数接近且题名不相似时
才允许「一句多引」，且第二条需 ≥ 0.30。没有条目过线时**不插**，记为证据缺口。

去重后先查 result.json 中标记 group_conflict 的记录。有冲突的候选需要 DOI、出版页或其他版本对应证据才能合并。若无 DOI 条目同时匹配两个已区分的来源，保留其原引用关系以及待复核理由。完成正文、图表注和附录的重排后，抽查每条旧编号对应的原出处和新的文末条目。

**编号**：先按首次出现顺序给所有引用分配 1..n，再回填正文标记、文末列表、图表注与附录；
同一括号内连续 ≥ 3 个编号折叠为 `1-3`。编号连续性在核验里强制检查。

**去重**：DOI 一致 → 合并（0.99）；同作者同年题名相似 ≥ 0.93 → 合并（0.95）；
预印本与正式版同作者题名 ≥ 0.85 → 合并（0.84），0.62–0.85 只标「待人工确认」不自动合并；
会议版与期刊版 ≥ 0.88 → 合并（0.80）；中英题名但卷期页年完全一致 → 合并（0.76）。
题名含 Part I/II、上/下篇等分篇标识，或同作者同年但题名差异较大 → 判为不同文献并写明理由。
合并后逐字段保留更完整值，冲突项写入 `conflicts`，可回溯到具体来源条目。

完整规则与阈值见 `references/METHOD.md`，格式细则见 `references/STYLE_RULES.md`。

## 7. 异常处理

| 情况 | 处理 |
|-|-|
| 无文献库 | 从文末参考文献章节逐条解析；仍为空则只做格式与结构整理，`status: partial`，逐句记证据缺口 |
| 文末条目解析不全 | 保留原编号不参与重排，写入 `uncertainty`（type=assumption） |
| 正文编号与文末列表对不上 | 有 DOI 时按 DOI 映射。无 DOI 时按题名和题录字段寻找唯一匹配。存在并列候选或无匹配时保留该标记并告警 |
| 某句找不到可支撑条目 | 不插引用，记 `evidence_gap`，不编造文献 |
| 条目缺卷期页 | 输出保留可得字段并在 `verification` 标 `missing_*`，不补造数值 |
| 疑似伪造/DOI 不合法 | `doi_syntax` 报 error；离线不声称「已核实可解析」，只标「需联网确认」 |
| 稿件格式不支持 | 只支持 md/txt/tex/docx；其他格式报错并保留已解析部分 |
| 契约字段无法映射 | 在顶层及 `contract_echo` 中置 null 并列入 `contract_unmapped`，不静默丢弃 |
| 运行异常 | 仍写 `result.json`（status=failed + error + trace），已产出的中间文件保留 |

## 8. 交付前自检

- `result.json` 存在，`case_id` 与输入一致，`status` 与实际相符（complete / partial / failed）。
- `output_contract` 里的每个字段都能在 `contract_echo` 找到，`contract_unmapped` 为空或已解释。
- 定稿中 `[?]` 数为 0，`{{C:` 数为 0，编号从 1 连续到 n。
- 每条新增引用都能在 `citation_plan` 找到句子、分数、依据；每条合并都能在 `dedup_report` 找到判据。
- `verification.checks` 中 `error` 为 0；`warn` 要么已修，要么在 `uncertainty` 里说明为何接受。
- 未引用条目、证据缺口、待人工确认项都已显式列出，不藏在正文里。

## 9. 边界

- 离线运行，不联网查 DOI；「真实性核验」限于格式、字段自洽、库内一致性与正文—文献主题匹配，
  不代替 Crossref/CNKI 的实际检索。
- 主题匹配是词面与术语对译层面的证据，不是语义理解；分数低的要人工看一眼。
- 不生成原文没有的文献、数字与结论；文献库缺的字段一律留空并标注。
- TeX 输入会被解析为结构化文本后输出 Markdown/Word 定稿，不保证保留原有宏包与排版命令。
