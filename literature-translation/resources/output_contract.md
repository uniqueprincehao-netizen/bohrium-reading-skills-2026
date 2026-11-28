# 输出契约（output_contract）

`result.json` 同时承担两件事：**平台契约**（`case.json` 里 `output_contract` 要求的字段）与**自证材料**（证据、核验、不确定性、变更）。

## 1. 字段总表

| 字段 | 类型 | 必有 | 说明 |
|---|---|---|---|
| `case_id` | string | 是 | 原样回填，来自 `case.json` |
| `status` | enum | 是 | `success` / `partial` / `failed` / `refused` |
| `task` | string | 是 | 任务原文（截断 2000 字） |
| `inputs[]` | array | 是 | `doc_id`、`path`、`kind`、`pages`、`text_layer`、`sha256`、`backend` |
| `main_result.bilingual[]` | array | 是 | 段落级双语对照，见 §2 |
| `main_result.answers[]` | array | 否 | 问答题答案与依据，见 §3 |
| `main_result.summary` | string | 否 | 任务要求写摘要时使用 |
| `term_table[]` | array | 是 | 术语表全量 |
| `evidence.anchors[]` | array | 是 | 每段的 `unit_id`、`doc_id`、`anchor`、`kind`、页码区间 |
| `evidence.page_map` | object | 是 | 文档 → 页数/段数/文本层状态 |
| `evidence.coverage` | object | 是 | 标题/图注/表格/公式/参考文献/正文 各类计数 |
| `qa.metrics` | object | 是 | 五项指标 |
| `qa.issues[]` | array | 是 | 问题明细（最多 400 条） |
| `qa.needs_human[]` | array | 是 | 需人工确认（最多 60 条） |
| `sources[]` | array | 是 | 来源文件与定位方式 |
| `uncertainty[]` | array | 是 | 不确定项：`what` / `why` / `action` |
| `changes[]` | array | 是 | 术语改译与回填记录 |
| `runtime` | object | 是 | 起止时间、耗时、请求数下界 |
| `artifacts[]` | array | 是 | 交付文件路径与字节数 |
| `contract_gaps[]` | array | 是 | 契约中无法满足的字段及原因 |

## 2. `main_result.bilingual[]` 单条结构

```json
{
  "unit_id": "U0012",
  "anchor": "p.3 ¶2",
  "section": "2. Methods",
  "kind": "body",
  "source": "The permeability k was calculated from Darcy's law ... (3).",
  "translation": "渗透率 k 由达西定律计算……（3）。",
  "status": "translated",
  "notes": "术语按表；公式保留原符号",
  "flags": ["NUM_EXTRA"]
}
```

- `status`：`translated` / `pending` / `kept_source`（参考文献、中文原文等 passthrough 项）。
- `flags`：该段 error/warn 级检查码；无问题则无此键。
- `anchor`：`p.X`（单页）/ `pp.X-Y`（跨页）/ `p.X ¶Y`（页内第 Y 段）；分片段追加 `[1/2]`。

## 3. `main_result.answers[]` 单条结构

```json
{
  "question": "作者认为渗透率与孔径的关系在什么条件下失效？",
  "answer": "在结构高度曲折时该平方关系可能失效。",
  "evidence": {"unit_id": "U0007", "anchor": "p.1 ¶5",
               "quote": "but this relation may fail for highly tortuous structures [12]"},
  "confidence": "high"
}
```

要求：`quote` 必须是原文**逐字**片段（可用 `litpipe.py` 的锚点回查），不得转述；找不到依据就写 `confidence: "low"` 并在 `answer` 里说明"原文未报告"。

## 4. 契约字段映射

平台给出的字段名不固定，`contract` 子命令会解析并映射。已支持的别名（大小写、下划线/驼峰均归一）：

| 契约字段（示例） | 映射到 |
|---|---|
| `translation` / `bilingual` / `segments` / `paragraphs` / `units` | `main_result.bilingual` |
| `terms` / `term_table` / `glossary` / `terminology` | `term_table` |
| `evidence` / `anchors` | `evidence` / `evidence.anchors` |
| `answers` / `questions` | `main_result.answers` |
| `qa` / `quality` / `qa_report` / `metrics` | `qa` / `qa.metrics` |
| `issues` / `needs_human` | `qa.issues` / `qa.needs_human` |
| `uncertainty` / `unknowns` / `limitations` | `uncertainty` |
| `sources` / `citations` / `references` | `sources` |
| `changes` / `change_log` | `changes` |
| `runtime` / `artifacts` / `outputs` | `runtime` / `artifacts` |
| `notes` / `comment` / `reason` | `notes` |

规则：
1. 能映射 → 填入真实值；
2. 映射到但当前无值 → `null` + `contract_gaps` 记录原因；
3. 案例专属字段可用 `assemble --fields fields.json` 提供有来源的值。仍有缺口时填 `null` 并记录在 `contract_gaps`。
4. 规范字段仍全量保留（即使契约没要求），便于复核。

## 5. 状态语义

| status | 触发条件 | 必须附带 |
|---|---|---|
| `success` | 全部应译段已译，且无 error 级问题 | 五项指标 |
| `partial` | 有未译段，或仍有 error 级问题 | `needs_human` + `uncertainty`，写明缺口 |
| `failed` | 无可翻译文本（文本层缺失、材料不可解析） | `next_action`（如 OCR 路径） |
| `refused` | 任务超出范围（如要求伪造数据、代写代投） | `notes` 说明拒绝理由与可替代做法 |

不允许把 `partial` 写成 `success`；`status` 由 `coverage` 与 `issues_by_severity.error` 自动决定，可用 `--force-status` 覆盖，但需在 `notes` 说明理由。

## 6. 示例

见 `resources/example/example_output/result.min.json`（**示例，非正式案例答案**），展示了字段填充、`passthrough`、`contract_gaps` 与 `uncertainty` 的写法。
