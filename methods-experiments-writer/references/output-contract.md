# 输出契约

## 1. `result.json` 结构

```jsonc
{
  "case_id": "…",                  // 必有，取自 case.json 的 case_id/caseId/id，缺失时用目录名
  "status": "success|partial|failed",
  "language": "zh|en",
  "section": "methods",
  "deliverables": { "<角色>": "<绝对路径>" },

  "metrics": {
    "coverage": 0.82,              // 六要素材料支持度，算法见 six-elements.md
    "number_gate": {"total": 34, "matched": 31, "unmatched": 0, "pass_": true},
    "lint": {"block": 0, "review": 0},
    "gaps_blocking": 0, "gaps_review": 3,
    "unresolved_slots": 2,
    "length": {"zh_chars": 1840, "en_words": 96, "total_units": 1936}
  },

  "fact_source_map": [             // 每个参数一行，可逐条回溯
    {"param": "train.learning_rate", "label": "学习率", "value": "0.0001",
     "unit": "—", "source": "configs/train.yaml#key:train.lr",
     "channel": "config", "confidence": 0.86}
  ],
  "conflicts": [ /* 冲突两侧并列，含 severity 与 note */ ],

  "uncertainty": {
    "blocking_questions": [ {"id": "E2-05", "element": "setup", "need": "重复次数",
                             "question": "…", "placeholder": "…", "look_at": "…"} ],
    "review_items": [ … ],
    "unresolved_slots": [ {"slot": "p:run.repetitions", "label": "重复次数", "section": "…"} ],
    "unmatched_numbers": [ {"token": "45", "line": 54, "context": "…"} ],
    "unmapped_contract_fields": [ … ],
    "material_notes": [ "PDF 无法抽取文本…" ]
  },

  "change_log": { "generated_at": "…", "pipeline": "mxw build", "rules_hash": "…" },

  "contract": { "<题面字段名>": "<内容或 null>" },   // 原样回填 output_contract 的每个字段
  "contract_issues": [ "必需字段 X 未填充" ],

  // 同时把 contract 的每个字段平铺到顶层，方便直接按键取值
  "section_text": "…", "parameter_table": "…", …
}
```

## 2. 契约字段的路由规则

题面 `output_contract` 的字段名与描述在编写 Skill 时无法预知，因此按**语义关键字**路由：

| 字段名/描述含 | 回填内容 |
|-|-|
| section / 章节 / 正文 / manuscript / draft / 写作 / text | `section_only.md` 正文 |
| param / 参数 / hyper / 超参 | 附录 A 参数表 |
| data / dataset / 数据 / corpus / 语料 | 数据集与划分 |
| baseline / 对照 / 基线 / compar | 对照实验表 |
| repro / 复现 / checklist / 环境 / command | 复现清单 |
| limit / 限制 / 失效 / risk | 限制条件 |
| question / 确认 / uncertain / gap / 待补 | 问题清单 |
| source / 来源 / evidence / citation / 映射 | 来源映射 |
| change / 修改 / diff / log | 变更记录 |
| status / 状态 / outcome | 状态字段 |

匹配不到时**不猜**：字段置 `null`，在 `contract_issues` 与 `uncertainty.unmapped_contract_fields` 里说明内容实际所在文件，交人工决定取哪一段。宁可留空并标注，也不塞一段看起来相关的文本。

## 3. 状态语义

| status | 含义 | 何时使用 |
|-|-|-|
| `success` | 无阻断缺口、无阻断 lint、闸门全通过 | 材料齐备 |
| `partial` | 有阻断项，但全部已用占位标注并进入问题清单 | 常见情况，**默认诚实选择** |
| `failed` | 未能产出正文（如材料全不可读） | 仅此时使用 |

禁止为了拿 `success` 删除阻断项；占位与问题清单本身就是交付物的一部分。

## 4. 定位符格式

`<相对路径>#<定位>`，定位类型：

- `L12` — 文件第 12 行
- `key:train.lr` — 配置文件的扁平键
- `row7` — 表格第 7 行
- `file` — 整个文件即证据（如 `requirements.txt#file`）
- `derived ← a#L1; b#L2` — 派生值及其构成

路径统一用相对案例根目录的形式，跨机器可读。
