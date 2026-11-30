# result.json 输出契约

`/app/output/result.json` 是本技能对外的唯一结构化接口。两条硬要求：**含 `case_id`**；**含 `output_contract` 里每一个字段**（字段名以输入的 case.json 为准，不自行改名）。

## 1. 顶层结构

```json
{
  "case_id": "…",
  "status": "success | partial | failed",
  "task": {"title":"…","language":"en","genre":"research article","citation_style":"author-year","word_targets":{"introduction":780,"related_work":640}},
  "outputs": {"introduction":"…","related_work":"…","contributions":["…","…"],"reference_list":"…","draft_path":"/app/output/draft.md","draft_format":"markdown"},
  "target_artifact": {"path":"/app/output/draft.md","kind":"editable_markdown","meets":"四段齐全+引用绑论断+贡献绑证据","not_yet":"未按目标期刊模板排版"},
  "fact_source_map": [ … ],
  "gap_derivation": { … },
  "contribution_binding": [ … ],
  "citation_summary": { … },
  "version_boundary": { … },
  "verification": { … },
  "uncertainties": [ … ],
  "human_confirmation": [ … ],
  "limits": [ … ],
  "change_log": "…"
}
```

## 2. 字段语义（逐条）

### `fact_source_map`（数组，必填，≥ 正文事实数 × 0.8）

每条一个「事实 → 来源」映射。`kind` 四选一：

```json
{"kind":"number","claim":"F1 由 0.81 升至 0.87","value":"0.87","locator":"Table 3, p.9","source":"evidence:E7","verified":true}
{"kind":"citation","claim":"在线到达使离线最优解不可用","key":"chen2023rolling","locator":"§5 p.11","source":"citation:chen2023rolling","verified":"fulltext"}
{"kind":"attribution","claim":"A2021 采用投影保证可行性","key":"A2021","locator":"§3.2","source":"citation:A2021","verified":"fulltext"}
{"kind":"author_judgment","claim":"这一取舍在大规模下不可接受","basis":"E7 中 10^3 节点的时延为 3.9 s","source":"judgment"}
```

规则：
- `kind:"number"` 的 `value` 必须与 `evidence_ledger` 的 `quote` 原样一致（含小数位）。
- `kind:"author_judgment"` 必须给 `basis`；正文对应句必须含「we argue / 我们认为」。
- 不允许 `source` 指向不存在的台账 id。

### `gap_derivation`

直接搬 `work/gap_derivation.json`，另加 `rendered_sentence`（正文里那句空白陈述的原文，便于核对）：

```json
{"from_works":["A2021","B2022"],"shared_limitation":"…","evidence_of_limitation":"…",
 "why_it_matters":"…","our_move":"…","falsifiable_claim":"…","strength":"derived",
 "rendered_sentence":"…"}
```

### `contribution_binding`

```json
[{"n":1,"text":"…","anchors":["E2","E4"],"section":"3.1","quant":null,"scope":"…","rendered":true}]
```

`rendered:false` 表示该贡献未写入正文（例如篇幅所限），必须同时出现在 `limits`。

### `citation_summary`

```json
{"total_in_text":18,"ledger_size":22,"orphans":["x2020"],"unknown":[],
 "by_verification":{"fulltext":12,"abstract":4,"metadata":6,"unverified":0},
 "metadata_complete_ratio":0.86,"styles":"author-year","reference_list_included":true}
```

### `version_boundary`

```json
{"produced_from":"/input/case.json + 3 materials",
 "changes":[{"where":"Related Work ¶2","what":"把逐篇罗列改为按约束引入方式分组","why":"原稿无横向比较"}],
 "human_confirmation":["需要作者确认贡献 2 的时延数字 0.4 s 是否为中位数"],
 "material_gaps":["材料未提供基线方法的超参设置，Related Work 未比较其调参成本"],
 "anomalies":["参考文献表缺 2 条卷期信息，已置空并标 unverified"]}
```

### `verification`

```json
{"commands":[{"cmd":"python3 …/ingest.py","exit":0},{"cmd":"python3 …/lint.py","exit":0}],
 "lint":{"errors":0,"warnings":3,"report":"/app/work/lint_report.json"},
 "waivers":[{"id":"en_to_best_knowledge","reason":"已补检索范围与年份，句式保留"}],
 "self_check":{"four_parts":true,"groups":3,"contributions":3,"contributions_with_anchor":3}}
```

### `uncertainties` / `limits` / `human_confirmation`

- `uncertainties`：**输入层面**不确定（任务没给语言、期刊未知、材料缺页）。格式 `{"item":"…","assumption":"…","impact":"…"}`。
- `limits`：**产出层面**做不到（未做实验验证、未覆盖某类文献、未按模板排版）。格式字符串数组。
- `human_confirmation`：**必须人决定**的事（引用占位、数字口径、贡献措辞、未核验元数据）。格式 `{"kind":"citation|number|contribution|format","detail":"…","where":"…"}`。

三者不要混用：假设进 uncertainties，缺口进 limits，决定进 human_confirmation。

## 3. `output_contract` 的动态铺字段

`build_result.py` 读 `case.json`：
1. `output_contract` 是 dict → 每个 key 当字段名，按内置 `RESOLVERS` 映射取值；认不出的 key 置 `null` 并进 `human_confirmation(kind:"contract_field")`。
2. 是 list[dict] → 取 `name|field|key` 作为字段名。
3. 是 list[str] → 同上按字符串处理。
4. 缺失 → 用本文件的默认字段集，并在 `uncertainties` 记 `output_contract_missing`。

内置映射（常见命名，大小写与下划线归一后匹配）：

| contract 字段 | 取值来源 |
|-|-|
| `introduction` / `intro` / `引言` | `outputs.introduction` |
| `related_work` / `relatedwork` / `相关工作` | `outputs.related_work` |
| `contributions` / `贡献` | `outputs.contributions` |
| `references` / `reference_list` / `参考文献` | `outputs.reference_list` |
| `fact_source_map` / `来源映射` | 顶层同名 |
| `gap` / `research_gap` / `研究空白` | `gap_derivation` |
| `draft` / `manuscript` / `产物` | `target_artifact` |
| `status` / `uncertainty` / `notes` | 顶层同名 |

## 4. 状态判定

| status | 判据 |
|-|-|
| `success` | 四段齐全；`lint` 0 error；每条贡献有锚点；引文 `unknown` 为空 |
| `partial` | 正文可用但有 ≥1 项：有 `[[CITE_NEEDED]]` 占位 / 空白降级为 author_judgment / 材料缺页 / 未按模板排版 |
| `failed` | 未产出可读正文（材料不可读且无替代）；`limits` 必须写明卡在哪一步 |

**禁止**在存在 `[[CITE_NEEDED]]` 或未解决 error 时写 `success`。审核者会逐条核。

## 5. 交付前的机器自检

```bash
python3 -c "import json;d=json.load(open('/app/output/result.json'));print(d['case_id'],d['status'],len(d['fact_source_map']))"
python3 $SKILL/scripts/build_result.py --check     # 只校验不重写：字段齐全性 + 交叉一致性
```

`--check` 会查：`case_id` 非空；`output_contract` 字段无遗漏；`fact_source_map` 的 source 全部指向存在的 id；`contribution_binding` 的 anchors 全部存在；`citation_summary.unknown` 为空；`status` 与 `limits` 不矛盾。
