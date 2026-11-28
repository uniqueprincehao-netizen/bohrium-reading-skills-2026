# 输入与中间文件 Schema

所有文件使用 UTF-8 JSON。ID 只使用 ASCII 字母、数字、`_`、`-`；文本保留原文语言。

## 1. extractions.json

顶层 `documents` 数组，每篇论文一个对象。不得把同篇 JSON/Markdown 当两篇。

```json
{
  "documents": [
    {
      "source_id": "paper-a",
      "entities": [
        {
          "local_id": "a-go",
          "name": "graphene oxide",
          "type": "Material",
          "aliases": ["GO"],
          "evidence": [{"source_id":"paper-a","paragraph_id":"a-p2","quote":"graphene oxide (GO)"}]
        }
      ],
      "relations": [
        {
          "subject_local_id": "a-method",
          "predicate": "measures",
          "object_local_id": "a-metric",
          "conditions": "pH 7; the sample described in this paper",
          "value": null,
          "assertion_kind": "author_result",
          "evidence_strength": "direct",
          "polarity": "positive",
          "evidence": [{"source_id":"paper-a","paragraph_id":"a-p4","quote":"the original relation wording"}]
        }
      ]
    }
  ]
}
```

### 实体类型

`Researcher`、`Material`、`Sample`、`Method`、`Task`、`Metric`、`Conclusion`、`Dataset`、`Model`、`Device`、`Organism`、`Condition`、`Other`。

- 通用材料用 `Material`，论文特定制备样品用 `Sample`。
- `local_id` 只需在语料内唯一；建议加论文前缀，避免复制错误。
- 每个实质实体至少一条证据；同篇别名可在同一实体记录，跨篇实体仍由 alignment 决定。

### 谓词

`uses`、`compares`、`outperforms`、`supports`、`contradicts`、`measures`、`reports_value`、`applied_to`、`based_on`、`causes`、`associated_with`。

- `assertion_kind`：`author_result`、`methods`、`background_citation`、`speculation`。
- `evidence_strength`：`direct`、`indirect`、`uncertain`。
- `polarity`：`positive`、`negative`、`neutral`。
- `reports_value` 的 `value` 建议为 `{ "number": 28.4, "unit": "mg/g", "metric": "Li+ adsorption capacity" }`，原文完整写法仍须在 quote 中。
- `conditions` 没有报告时写 `"not reported"` 并加不确定性，禁止补默认值。

## 2. alignment.json

```json
{
  "decisions": [
    {
      "decision": "merge",
      "local_ids": ["a-go", "b-go"],
      "canonical_name": "graphene oxide",
      "rationale": "Both papers explicitly define GO as graphene oxide; same material concept, not a shared sample.",
      "evidence": [
        {"source_id":"paper-a","paragraph_id":"a-p2","quote":"graphene oxide (GO)"},
        {"source_id":"paper-b","paragraph_id":"b-p2","quote":"graphene oxide (GO)"}
      ]
    },
    {
      "decision": "keep_distinct",
      "local_ids": ["a-sample", "b-sample"],
      "rationale": "Same display name but different sample identifiers and preparation conditions.",
      "evidence": [
        {"source_id":"paper-a","paragraph_id":"a-p2","quote":"sample GO-M1"},
        {"source_id":"paper-b","paragraph_id":"b-p2","quote":"sample GO-M2"}
      ]
    }
  ]
}
```

一个 merge 组必须对应同一概念；不得把 Sample 合入 Material。未列出的跨篇对象保持独立。`keep_distinct` 不参与并查集。

## 3. queries.json

```json
{
  "queries": [
    {"query_id":"q1","query_type":"entity_evidence","question":"Which evidence defines GO?","target":"graphene oxide"},
    {"query_id":"q2","query_type":"compare_sources","question":"How do reported capacities differ?","target":"Li+ adsorption capacity"},
    {"query_id":"q3","query_type":"relations","question":"What does the method measure?","subject":"lithium extraction","predicate":"measures","direction":"out"},
    {"query_id":"q4","query_type":"path","question":"Is there an evidenced path?","source":"graphene oxide","target":"lithium recovery","max_depth":4},
    {"query_id":"q5","query_type":"unresolved","question":"Was capacity reported at pH 9?","target":"Li+ adsorption capacity","conditions":"pH 9"}
  ]
}
```

`target`、`subject`、`source` 可使用节点 ID、规范名或唯一别名；歧义必须返回不确定，不能任取一个节点。`relations.direction` 支持 `out`、`in`、`both`。`path.max_depth` 默认 4，上限 6。空结果是合法结果。

## 4. result.json 契约

脚本读取 `case.json.output_contract`，支持直接字段对象、`fields`/`required` 数组及常见 JSON Schema 形式。所有原始字段名均保留。额外提供：

- `case_id`、`status`（`success|partial|unresolved|failed`）；
- `sources`：每篇独立 DOI/title/authors/hash/license；
- `graph` / `entities` / `relations`；
- `alignment_decisions`、`conflicts`；
- `queries` / `query_results`，每项含结果子图、证据、状态；
- `uncertainties`、`change_records`、`validation`、`outputs`。

未知字段按 schema 填 `null`、空数组或空对象，并在 `uncertainties` 列出，不能悄悄丢弃。
