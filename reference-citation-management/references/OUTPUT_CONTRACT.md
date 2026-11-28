# 输出契约与 result.json 规范

## 1. 目录与文件

所有产物写入 `--out`（默认 `/app/output`）。文件名固定，便于下游脚本与人工复核。

| 文件 | 必需 | 说明 |
|-|-|-|
| `result.json` | 是 | 主结果，见下文 |
| `manuscript_cited.md` | 是 | 定稿：正文 + `## 参考文献` |
| `manuscript_cited.docx` | 是（可降级） | 可编辑 Word；生成失败时在 `artifacts` 中置 null 并在 `run_log` 记错 |
| `manuscript_body_only.md` | 是 | 只含正文 |
| `preview.html` | 是 | 自包含预览，无外部依赖 |
| `references.md` | 是 | 目标格式文献表 |
| `references.bib` / `references.ris` | 是 | 机器可读导出（即使目标格式是 APA 也导出，便于复用） |
| `citation_plan.json` | 是 | 与 `result.json.citation_plan` 同内容 |
| `dedup_report.md` / `verification.md` / `change_log.md` | 是 | 人读报告 |
| `run_log.json` | 是 | 分步耗时、假设、异常 |

## 2. result.json 顶层字段

| 字段 | 类型 | 含义 |
|-|-|-|
| `case_id` | string | 取自输入的 `case_id`/`id`，缺省用文件名 |
| `status` | `complete`\|`partial`\|`failed` | 见 §4 |
| `inputs` | object | 稿件来源、库来源、原始条数、任务说明长度 |
| `requirements` | object | 从任务说明识别出的 `style`/`system`/`dedupe`/`verify`/`renumber`，含匹配到的原文片段 |
| `manuscript` | object | 定稿路径、docx 路径、字符数、标题 |
| `references` | object | 目标规范、体例、条目数组、导出路径 |
| `citation_plan` | array | 每句一条，见 §3.1 |
| `dedup` | object | `before`/`after`/`merged_pairs`/`review_pairs`/`decisions`/`merged_detail` |
| `verification` | object | `checks`/`counts`/`passed`/`existing_citations`/`numbering` |
| `numbering` | object | `order`（key→新号）与 `map`（旧号→新号） |
| `change_log` | array | 改动记录，见 §3.2 |
| `uncertainty` | array | 证据缺口、假设、未解决告警 |
| `artifacts` | object | 产物名→绝对路径 |
| `summary` | string | 一段话结论 |
| `output_contract_fields` | array | 输入契约要求的字段名（原样） |
| `contract_echo` | object | 契约字段→本工具给出的值 |
| `contract_unmapped` | array | 未能映射的契约字段 |

## 3. 子结构

### 3.1 citation_plan 条目

```json
{
  "block": 2, "block_kind": "para", "sentence_index": 1,
  "sentence_id": "B02S01", "sentence": "已有研究表明，网络拓扑结构会显著影响客流的传播范围。",
  "claim_score": 0.74, "need": "high", "features": {"report": true, "comp": true},
  "anchor": "sentence_end",
  "inserted": [{"key": "R0002", "title": "…", "score": 0.488, "basis": "主题余弦0.40; 词覆盖0.56"}],
  "status": "inserted"
}
```

`status` 取值：`inserted`（新插）、`pre_existing`（原有，未改动）、`merged_span`（被多句一引吸收）。
`anchor` 取值：`sentence_end` / `clause_end`。

### 3.2 change_log 条目

```json
{"id": "C001", "action": "insert_citation", "target": "B02S01",
 "before": "无引用标记", "after": "[2]",
 "reason": "论断句（强度 0.74，high）需要来源支撑；匹配依据：主题余弦0.40; 词覆盖0.56",
 "evidence": {"sentence": "…", "refs": ["R0002"]}}
```

`action` 取值：`insert_citation`、`merge_span`、`merge_reference`、`renumber`、
`flag_evidence_gap`、`marker_warning`。

### 3.3 verification.checks 条目

```json
{"check": "existing_citation_mismatch", "level": "warn", "target": "R0003",
 "message": "原稿该句所引文献与句意主题重合度偏低（0.22），建议复核",
 "evidence": {"sentence": "…", "worst_score": 0.22}}
```

`level`：`error`（必须处理）/ `warn`（需人工判断）/ `info`（提示）。
检查项全集见 `FAILURE_MODES.md`。

## 4. status 判定

| 值 | 条件 |
|-|-|
| `complete` | 有文献库或成功解析出条目，且 `verification` 无 error，产出定稿与文献表 |
| `partial` | 无文献库、条目不足以支撑全文、或存在 error 级问题；已产出的部分文件仍可用 |
| `failed` | 未捕获异常；`result.json` 仍写出，含 `error` 与截断 `trace` |

## 5. output_contract 映射

输入契约可能是：字段名数组、`{字段: 说明}`、或 JSON Schema 风格的 `{properties:{…}}`。
三种都按「字段名 → 内置结果块」做关键词映射，规则表在 `ck_report.CONTRACT_HINTS`：

| 契约字段名含 | 映射到 |
|-|-|
| manuscript / draft / 稿 / 正文 / cited | `manuscript` |
| reference / bibliograph / 文献 / refs | `references` |
| citation / in_text / 引用 / anchor | `citation_plan` |
| dedup / duplicate / merge / 去重 / 归并 | `dedup` |
| verif / check / 核验 / 一致 | `verification` |
| change / diff / 修改 / 变更 | `change_log` |
| status / 状态 | `status` |
| uncertain / manual / 人工 / 疑 | `uncertainty` |
| summary / report / 说明 / 结论 | `summary` |
| artifact / file / 产物 / 文件 | `artifacts` |

映射不到的字段不丢弃：`contract_echo[字段] = null`，字段名进 `contract_unmapped`，
同时追加一条 `uncertainty`（type=`contract_field_unmapped`）。

契约字段名与内置块一一对应时，`contract_echo` 的值即该块的完整内容；
若契约要求的是「路径」，对应块内已含 `path` 字段，可直接取用。
