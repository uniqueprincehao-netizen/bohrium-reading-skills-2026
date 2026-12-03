# 输出契约

平台在 `/input/case.json` 里给 `output_contract`，字段名每次可能不同。本 Skill 的策略是：**先读合同，再填数据；填不了的显式置空并说明**，绝不臆造。

## 1. `result.json` 字段

固定字段（无论合同怎么写都输出）：

```json
{
  "case_id": "case-01",
  "status": "success | partial | failed",
  "target": {
    "genre": "journal_abstract_zh",
    "source_lang": "zh",
    "target_lang": "zh",
    "audience": "学术同行（期刊/学位论文/基金评审）"
  },
  "artifacts": {
    "polished_text": "polished_text.md",
    "change_log_md": "change_log.md",
    "change_log_json": "change_log.json",
    "termbase": "termbase.csv",
    "uncertainty": "uncertainties.md"
  },
  "changes": {
    "total": 42,
    "edited": 15,
    "unchanged": 27,
    "by_rule": {"R4": 2, "R10": 5},
    "log": "change_log.md"
  },
  "verification": {
    "hard_flags": 0,
    "soft_flags": 3,
    "guard_version": "1.0.0",
    "invariants": {
      "protected": "intact",
      "numbers_in": 18, "numbers_out": 18,
      "citations_in": 6, "citations_out": 6,
      "xrefs_in": 4, "xrefs_out": 4,
      "numbers_missing": [], "citations_missing": [], "xrefs_missing": [],
      "hedge_terms_in": 9, "hedge_terms_out": 9,
      "negations_in": 3, "negations_out": 3
    },
    "adjudicated": [{"row": 14, "rule": "R4", "reason": "作者原稿即用显著，P=0.003"}],
    "termbase_verified": true,
    "termbase_terms": 12,
    "report": "verification.json"
  },
  "uncertainty": [{"kind": "待确认", "item": "第 3 段'该方法'指代不明确，需作者确认"}],
  "sources": [
    {"value": "0.91", "origin": "原文", "context": "模型AUC达到0.91（95%CI 0.88-0.94）", "changed": false},
    {"value": "[12]", "kind": "citation", "origin": "原文", "changed": false}
  ],
  "run": {"tool": "academic-polish", "version": "1.0.0", "steps": ["ingest","terms","check","package"]}
}
```

合同字段的处理：

1. 合同键名已在固定字段中 → 直接用；
2. 键名是常见别名（`polished_text`/`revised`/`final_text`、`change_log`/`changelog`/`modifications`、`termbase`/`glossary`、`uncertainty`/`open_questions`）→ 依明确的契约类型输出正文、逐句条目或产物路径；
3. 都不匹配 → 置 `null`，并在 `uncertainty` 里加一条 `{"kind":"缺失","item":"合同字段 X 无对应数据源，置空待补"}`。

**不许**为了填满字段编一个值。

## 2. `status` 语义

| 值 | 条件 |
|---|---|
| `success` | `verification.hard_flags == 0` 且全文确有润色（不是原样返回）且修改理由齐全 |
| `partial` | 已产出可用全文，但有未解决的硬性问题、或理由缺失、或只处理了部分章节（须在 `uncertainty` 写明范围） |
| `failed` | 没找到原文 / 输出为空 / 无法读写工作目录 |

`partial` 不是失败，是诚实的边界。有硬性问题却写 `success`，比 `partial` 扣分更多。

## 3. `change_log.md` 列定义

| 列 | 含义 | 由谁填 |
|---|---|---|
| `#` | 行号，与 `change_log.json` 的 `id` 一致 | 脚本 |
| `位置` | `段p·句s`，原句坐标 | 脚本 |
| `原文` | 原句（合并/拆分时按整组给出） | 脚本 |
| `改文` | 改后句（可能一句变两句） | 脚本 |
| `类型` | 语法/句法/术语/语气/语义/内容/措辞/删减/增补/标点/译法/未改动 | 脚本初判，可修正 |
| `理由` | **为什么这样改**，≤40 字，须能支撑"该不该改"的判断 | 模型 |
| `证据` | 触发的规则号（R1–R20）与命中片段 | 脚本 |
| `含义影响` | 无 / 强度变化 / 指代变化 / 范围变化 / 需确认 | 模型 |

理由的反例与正例：

- ✗ "使表达更流畅" —— 不可核验。
- ✗ "优化了句式" —— 没说改了什么。
- ✓ "62 字长句拆为两句，让'样本量'成为第二句主语，避免读者在第三个逗号处丢失主语"
- ✓ "`提示`改回`提示`：原文只有相关性分析，升为`表明`属加强"
- ✓ "`1,248` 保留千分位，与目标期刊数字格式一致"

## 4. `sources`：事实与来源映射

每个数字、引用、图表指向都要能回溯。脚本自动生成 `{"value": "0.91", "origin": "原文", "changed": false}` 列表；若某处在改文中确实变了（极少，需作者授权），必须改成：

```json
{"value": "0.91", "origin": "原文第 3 段", "changed": true,
 "change": "0.91→0.914", "authorized_by": "case.json constraints 明确要求保留三位小数"}
```

没有 `authorized_by` 的变更视为篡改数据。

## 5. `uncertainty` 条目类型

| kind | 用在哪 |
|---|---|
| `待确认` | 指代不明、术语取舍、作者本意不明 |
| `缺失` | 材料缺口、合同字段无数据源、参考文献不全 |
| `冲突` | 原文自相矛盾、任务要求与原文冲突 |
| `范围` | 只处理了部分章节、未覆盖的体裁要求 |
| `方法` | 用了启发式判断（体裁、目标语言）且可能与任务不符 |

每条要具体到句子或字段，不写"存在一些不确定因素"。

## 6. 文件与编码

- 全部 UTF-8（无 BOM），换行 `\n`；
- 原文是 `.tex` 时输出 `polished_text.tex`，公式与命令原样保留；
- `polished_text` 的段落结构须与原文一致；合并/拆分段落必须是有意改动并在 `change_log` 说明；
- 有 pandoc + xelatex 时额外产 `preview.pdf`，没有就不产，**不谎报**。
