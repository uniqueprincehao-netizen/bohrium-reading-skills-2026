# 字段字典 / Field dictionary

每条字段给出：类型、是否必有、含义、填写规则、示例。`claims.draft.json`（读者写）与 `result.json`（脚本出）用的是同一套名字，不要另造别名。

---

## 1. 输入侧：`claims.draft.json`

```json
{
  "paper":  { "title": "...", "authors": ["..."], "year": 2018, "venue": "..." },
  "claims": [ { ... }, { ... } ]
}
```

`paper` 可省；省了就用 PDF 首页抽到的元数据（可能缺作者）。`paper` 里给的字段会覆盖抽取结果，用于补 `authors` 这类抽取不可靠的项。

| 字段 | 类型 | 必有 | 规则 |
|-|-|-|-|
| `claim_id` | string | 建议 | `C01`…；不给时按顺序生成 `c001` |
| `claim_text` | string | ✔ | 一句话，一个谓词，脱离原文也能判真假。禁止"上述结果表明…"这类依赖上下文的写法 |
| `subject` | string | ✔ | 用原文的实体名。不要写"本研究""该方法" |
| `relation` | enum | ✔ | 必须取自 `vocab/relations.yaml` 的键（见 §4） |
| `object` | string | ✔ | 被指向的实体、带单位的值、或被比较对象 |
| `conditions` | string[] | 可 | 改变真值条件的限定：人群、模型、时点、位置、排除项。原文有而这里没有 → `SCOPE_LOST` |
| `polarity` | `positive\|negative` | 可，默认 positive | 原文否定该关系时才用 negative |
| `claim_type` | enum | 可 | `quantitative / empirical / causal / comparative / methodological / definitional` |
| `quantities` | object[] | 可 | `{value, unit, comparator}`。`value` 允许字符串以保留原文写法（`"10 803 231"`、`"47 million"`）；`comparator` 取 `= > < ~ >= <=` |
| `asserts_own_result` | bool | 可，默认 true | 引用他人结论时必须 `false` |
| `evidence` | object[] | ✔ | `[{"quote": "...", "page_hint": 3}]`。`quote` 必须逐字来自原文；`page_hint` 仅加速定位，不参与判定 |

**quote 的唯一硬要求**：它必须是 `doc.json` 里某页规范文本的连续切片。脚本会用"去标点去空白"的宽松匹配兜底连字符与换行，但**不会**替你改词。

---

## 2. 输出侧：`result.json` 顶层

| 字段 | 类型 | 含义 |
|-|-|-|
| `case_id` | string\|null | 平台 `case.json` 的 case_id；没有则用 DOI/arXiv id |
| `task` | string\|null | 回显任务描述，便于产物自解释 |
| `status` | `success\|partial\|stuck` | 只有"全部绑定且无 error"才是 success |
| `status_reason` | string | 一句话说清为什么是这个状态 |
| `run` | object | `tool/version/method/schema/generated_at/seconds/log/notes` |
| `material` | object | 来源文件名、sha256、页数、标题、DOI、arXiv、年份、作者、`text_layer` |
| `summary` | object | `claims / with_verified_evidence / nanopublications / errors / warnings / info / mean_support / confidence_levels / issues_by_code` |
| `claims` | claim[] | 见 §3 |
| `quality` | object | `issues`（全部旗标）、`conflicts`、`dropped_duplicates` |
| `boundaries` | object | `supported`（有 `supports` 的 claim_id）、`weak_or_unsupported`、`not_reported`（找不到证据的条目）、`unresolved`（有范围/主体类未决问题的） |
| `uncertainty` | string[] | 人话写的保留项。每次运行至少含两条：章节边界靠启发式、claim 选择是阅读判断 |
| `artifacts` | object | 各产物绝对路径 |
| `output_contract` | object | `declared_by_platform` + `fulfilled{字段: {present, value|reason}}` |

---

## 3. `claims[]` 与嵌套结构

| 字段 | 类型 | 含义 |
|-|-|-|
| `claim_id` | string | 见 §1 |
| `claim_text` / `subject` / `relation` / `object` | string | 见 §1 |
| `conditions` | string[] | 见 §1 |
| `polarity` | string | 见 §1 |
| `claim_type` | string | 见 §1 |
| `quantities` | object[] | 见 §1 |
| `asserts_own_result` | bool | 见 §1 |
| `binding_status` | `bound\|unbound` | 是否至少有一条通过定位的证据 |
| `evidence[]` | object[] | 见下 |
| `confidence` | object | `{level, score, basis}`，由 `np_validate` 依支持度与模糊语计算 |
| `issues` | object[] | 仅与该 claim 相关的旗标副本（`quality.issues` 是全集） |

### `evidence[]`

| 字段 | 类型 | 含义 |
|-|-|-|
| `evidence_id` | string | `{claim_id}-e{n}` |
| `quote` | string | 原文切片，与 locator 严格对应 |
| `locator.page` | int | 1 起 |
| `locator.char_start` / `char_end` | int | 规范文本字符偏移，左闭右开 |
| `locator.anchor` | string | `p{page}:c{start}-{end}`，人读与日志用 |
| `locator.block_id` | string\|null | `p3b7` 形式 |
| `locator.sentence_ids` | string[] | 覆盖到的句 id（`s0042`） |
| `locator.section` | string | 证据所在章节（含 `figure`/`table`） |
| `locator.bbox` | number[4]\|null | `[x0,y0,x1,y1]` PDF 点；无 bbox 后端时为 null |
| `match` | `exact\|squeezed` | 精确命中 / 去连字符去空白后命中 |
| `evidence_type` | `direct\|figure_table\|background` | 结果或方法里的直接句 / 图表 caption / 引言与相关工作 |
| `support` | `supports\|partially_supports\|insufficient\|contradicts` | 见 §5 判定 |
| `support_score` | 0–1 | 见 §5 公式 |
| `checks.anchor_coverage` | 0–1 | 主体+客体内容词在片段中的覆盖率 |
| `checks.anchors_missing` | string[] | 缺了哪些词 |
| `checks.relation` | object | `declared / declared_family / cues_found / declared_strength / max_cue_strength / upgraded / on_strength_axis` |
| `checks.polarity` | object | `claim_negative / evidence_negative / consistent` |
| `checks.quantities` | object | `checked / missing / ok` |
| `checks.sentences_spanned` | int | 跨了几句 |
| `minimal_span` | object\|null | 若一句已覆盖全部锚点，这里给出更短的可用片段 |

---

## 4. 受控关系词表（`vocab/relations.yaml`）

| 关系 | family | strength | 含义 | 典型线索 |
|-|-|-|-|-|
| `CAUSES` / `CAUSED_BY` | causal | 4 | 因果 | causes, leads to, results in, due to |
| `OUTPERFORMS` / `UNDERPERFORMS` | comparative | 3 | 优于/劣于（须给指标） | outperforms, better than |
| `DOMINATES` | comparative | 3 | 频次/占比居首 | most frequent, most widely adopted, dominate |
| `INCREASES` / `DECREASES` | directional | 2 | 方向性变化 | increase, higher, reduce, lower |
| `NO_DIFFERENCE` | null_effect | 2 | 无显著差异 | no significant difference, comparable |
| `ASSOCIATES_WITH` | associative | 1 | 关联（非因果） | associated with, correlates |
| `PREDICTS` | associative | 1 | 预测 | predicts, predictive of |
| `ENABLES` | causal | 3 | 使能/支撑 | enables, allows, facilitates |
| `REQUIRES` | structural | 2 | 依赖 | requires, depends on |
| `CONTAINS` / `PART_OF` / `IS_A` | structural | 0 | 组成/类属 | contains, part of, is a |
| `USES` / `MEASURED_BY` / `DERIVED_FROM` | methodological | 0 | 方法 | uses, measured by, derived from |
| `HAS_VALUE` | quantitative | 1 | 直接取值 | reached, amounted to |
| `SHARE_OF` | quantitative | 1 | 占比 | accounts for, makes up |

只有 `strength_axis` 里的 family（causal / comparative / directional / null_effect / associative）参与"关系升级"比较；结构、方法、定量类靠参数与数字锚定，不参与。

---

## 5. 支持度与置信度

```
rel_s = 1.0  声明关系被线索直接命中
        0.7  命中同轴的其他线索，或声明的是定量/结构/方法类
        0.3  同轴语义关系但片段无线索
parts = [(0.40, 锚点覆盖率), (0.25, rel_s), (0.15, 极性一致 ? 1 : 0)]
若 claim 带数字: parts += [(0.15, 数字全在片段 ? 1 : 0)]
parts += [(0.10, 证据为 direct ? 1 : 0.5)]
support_score = Σ(w·v) / Σw      # 分项加权平均，缺项不罚
```
`squeezed` 匹配再减 0.02。判定：任一项冲突（极性/数字）→ `contradicts`；关系被升级 → `partially_supports`；≥0.80 `supports`；≥0.55 `partially_supports`；否则 `insufficient`。

`confidence.score` = `support_score` − 0.08（片段含模糊语时）；`level` 按 0.80 / 0.60 分档；`basis` 写明构成。

---

## 6. 定位可逆性

```python
doc = json.load(open("doc.json"))
ev  = claim["evidence"][0]
assert doc["pages"][ev["locator"]["page"]-1]["text"][
       ev["locator"]["char_start"]:ev["locator"]["char_end"]] == ev["quote"]
```
这一条永真，是整套结构可复核的基础。`doc.json` 同时存了页面文本的 `sha256`，文本变了会立刻暴露。
