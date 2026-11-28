# 锚点规范（anchor spec）

锚点是“这条笔记来自原文哪里”的机器可读答案。它由脚本生成，不由模型书写——
这是本 Skill 与“让模型自己标页码”最根本的差别。

## 1. 句子 ID（uid）

```
S<section>#<n>        例：S3#12
```

- `section`：`brief.md` 里的一级章节编号（S0、S1…），与 `sections.json` 的 `id` 一致；
- `n`：该章节内按阅读顺序的第 n 句，从 1 开始；
- 每个 uid 对应 `units.jsonl` 的一条记录：`page / block / para_line / sent_in_para / text / numbers`。

约束：uid 在单次运行内稳定；重跑 `prepare.py` 后可能变化，因此 `notes.json` 必须与
同一次 `prepare.py` 的产物配套使用。

## 2. 锚点对象

`assemble.py` 为每个被引用的 uid 生成：

```json
{
  "id": "A21",
  "uid": "S3#12",
  "page": 3,
  "page_claimed": 3,
  "section": "S3",
  "para": 2,
  "sent": 12,
  "quote": "To facilitate these residual connections, all sub-layers in the model ...",
  "ref": "p.3 ¶2",
  "match": "exact",
  "ratio": 1.0,
  "bbox": [108.0, 402.3, 500.1, 415.8]
}
```

- `ref` 是给人看的定位：`p.<PDF 物理页> ¶<章内段号>`。
- `bbox` 是该段首行的坐标，供高亮/截图核对。
- 同一 uid 在一次运行中只生成一个锚点，多处引用复用同一 id。

## 3. 归一化规则（为什么引文能对上）

PDF 的换行、连字、弯引号会让“肉眼一致”的句子在字符串层面不一致。校验前统一做：

1. `NFKC`：全角转半角，兼容字符归一；
2. 连字展开：`ﬁ ﬂ ﬀ ﬃ ﬄ` → `fi fl ff ffi ffl`；
3. 破折号统一为 `-`，弯引号统一为 `'`；
4. 行末断词合并：`-\n` 删除（`representa-\ntions` → `representations`）；
5. **删除所有空白**（含换行、双栏间的空格差异）。

因此匹配对“PDF 换行/双栏空格”免疫，但对改字、漏字、翻译敏感——这正是我们要的。

## 4. 匹配状态

| match | 含义 | 处理 |
|---|---|---|
| `exact` | 归一化后是该页文本的子串 | 通过 |
| `shifted` | 在相邻页找到（±1 页） | 通过，但 `page` 已修正为实际页，需在 uncertainty 记录页码偏移 |
| `fuzzy` | 前 40 字可定位，整体相似度 ≥0.90 | 通过（通常是公式上下标被压平） |
| `missing` | 找不到 | 不通过；`verify_result.py --strict` 返回 1 |

`verified_rate = (exact + shifted + fuzzy) / total`。
交付门槛：`≥ 0.95`，理想为 `1.0`。

## 5. 数值一致性

对每条断言：

1. 从断言文本抽出数值并归一为 `(值, 单位)` 键；
2. 从所引句抽出同样的键；
3. 断言的键必须是被引句键的子集，否则记入 `numbers_not_in_evidence`。

归一化覆盖跨语言与跨写法：

| 写法 | 归一结果 |
|---|---|
| `4.5 million` / `450万` | `4.5e+06`（无量纲） |
| `36M` / `3600万` | `3.6e+07` |
| `12 hours` / `12小时` / `twelve hours` | `12` + `h` |
| `8 GPUs` / `8张卡` / `eight P100 GPUs` / `h = 8` | `8`（无量纲） |
| `95.2%` | `95.2` + `%` |

设计取舍：`个/张/次/层…` 等量词视为无量纲，避免“8 个”与“8 GPUs”误报；
宁可放过，不可误杀——误杀会让模型为了过检而删掉正确数字。

## 6. 词汇支撑度（信号，不是判决）

`support = |断言实词 ∩ 引用句实词| / |断言实词|`，英文按词、中文按二元组，去停用词。

- `< 0.15`：记入 `weak_support`，提示“改写幅度较大或引用不对”，需人工看一眼；
- 不自动判错：意译、跨句归纳是合法的，支撑度低不等于错。

## 7. 修复流程

`verify_result.py --strict` 输出三类问题，按此修：

| 输出字段 | 修法 |
|---|---|
| `missing_anchor` | 换一个能对上的 uid（通常是同段相邻句），或在 uncertainty 说明该句为图表文字、OCR 不可用 |
| `unknown_uid` | uid 拼错或用了上一次运行的 ID；从 `brief.md` 重新取 |
| `numeric_mismatch` | **改引用，不改数字**：找到含该数字的句子引上去；确实原文没有该数字，就删掉数字 |

改完只需重跑 `assemble.py` 与 `verify_result.py`，不必重跑 `prepare.py`。
