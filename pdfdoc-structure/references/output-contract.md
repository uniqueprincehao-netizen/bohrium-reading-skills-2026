# result.json 契约（schema `pdfdoc-structure/1.0`）

本文件是 `scripts/parse_pdf.py` 的输出定义。评审/下游只需按此读取，不必看代码。
约定：**页码 1 起**；`bbox = [x0, y0, x1, y1]`，单位为 PDF 点，原点在页面左上（y 向下增大，与 PyMuPDF 一致）。

## 顶层

| 字段 | 类型 | 说明 |
|-|-|-|
| `schema` | str | 固定 `pdfdoc-structure/1.0` |
| `case_id` | str | 来自 `case.json`，缺省取 PDF 文件名 |
| `input` | obj | 输入标识，见下 |
| `status` | str | `success` / `partial` / `cannot_determine` / `refused` |
| `status_reasons` | [str] | 状态理由，人类可读，**至少一条**（成功也要写清依据） |
| `document` | obj | 文档级元信息 |
| `outline` | [obj] | 章节树（扁平数组，用 `level` 表达层级） |
| `blocks` | [obj] | 正文块，按阅读顺序排列 |
| `tables` | [obj] | 表格 |
| `figures` | [obj] | 图形区（位置与题注，不含图内数值） |
| `equations` | [obj] | 独立公式 |
| `references` | [obj] | 参考文献条目 |
| `running_heads` | obj | 页眉页脚清单（被排除的重复文本） |
| `coverage` | obj | 字符分账与顺序自检 |
| `warnings` | [obj] | 结构化告警 |
| `cannot_determine` | [obj] | 明确判定不了的事项 |
| `provenance` | obj | 引擎、方法、定位约定 |
| `runtime` | obj | 耗时与 argv |

## input

```json
{"path": "paper.pdf", "sha256": "…", "bytes": 668661,
 "pages": 16, "pages_parsed": 16, "pdf_producer": "pdfTeX-1.40.17", "encrypted": false}
```

`pages_parsed < pages` 只应出现在 `--limit-pages` 或中途异常。

## document

```json
{"title": "…", "authors": "…", "affiliation": "…",
 "body_font_size": 10.9, "typical_columns": 2,
 "page_columns": [{"page": 1, "n_columns": 2, "gutters": [300.0]}],
 "language_guess": "en"}
```

`page_columns` 是逐页的栏数结论，用于复核分栏没有串。

## blocks[]

| 字段 | 说明 |
|-|-|
| `id` | `p<page>-b<块序号>`，同文件内唯一 |
| `order` | 全局阅读顺序（0 起，连续） |
| `page`, `bbox` | 定位 |
| `kind` | `title`/`author`/`affiliation`/`heading`/`paragraph`/`caption`/`table`/`figure`/`footnote`/`figure_label`/`formula`/`reference`/`header`/`footer` |
| `column` | 栏序号；`-1` = 跨栏 |
| `text` | 行合并后的文本（行内多空格压成单空格，行尾连字符按规则处理） |
| `raw_lines` | 物理行原文，用于逐字比对 |
| `extracted_by` | `text_layer` / `ocr:*` |
| `continued_from` | 若本块承接上一块（跨栏或跨页），值为上一块的 `order` |
| `specials` | 该段的希腊字母/数学符号计数（仅段落与标题） |
| `latex_like` | 仅 `formula` 块 |

`text` 与 `raw_lines` 同时给出，是为了让"逐字一致"与"可直接阅读"两个要求都能被检验：
`raw_lines` 保留排版原样，`text` 是读者看到的句子。

## tables[]

```json
{"page": 6, "pages": [6], "bbox": [75.3, 68.9, 522.3, 148.7],
 "n_rows": 7, "n_cols": 10,
 "grid": [["System", "MNLI-(m/mm)", "…"], …],
 "cells": [{"r":0,"c":0,"row_span":1,"col_span":1,"text":"System","bbox":[…]}, …],
 "header": ["System", "…"],
 "caption": {"text":"Table 1: …","page":6,"bbox":[…],"number":"1"},
 "extracted_by": "vector_rules+char_geometry",
 "confidence": 0.994,
 "warnings": []}
```

- `grid` 是 `n_rows × n_cols` 的文本矩阵，空串表示该槽位被合并覆盖。
- `cells` 给出每个**真实**单元格的 `row_span`/`col_span`；`grid` 里被覆盖的槽位留空串。
- `confidence`：0.55 + 0.45 × 有文本的槽位占比（规则表）；对齐重建的表为 0.35 + 0.3 × 填充率。**低于 0.6 必须人工核对**。
- `pages` 长度 >1 表示跨页合并，`warnings` 会写明第几行起来自哪一页。

## equations[]

```json
{"page": 2, "bbox": [200,140,512,162], "order": 12,
 "raw_text": "2 + β (1) L = α i x",
 "latex_like": "L = α^{2} + β_{i}  x",
 "latex_validated": false,
 "equation_number": "1",
 "scripts": [{"script": 1, "text": "2"}, {"script": -1, "text": "i"}],
 "greek": [{"char":"α","font":"DejaVuSans","codepoint":"U+03B1"}],
 "symbols": [...], "extracted_by": "text_layer+baseline_scripts", "confidence": 0.85}
```

`raw_text` 保留流顺序（可能是错的，正是要对比的证据），`latex_like` 是按几何重排后的结果。
`latex_validated: false` 是硬约束——下游不得把 `latex_like` 当可编译 LaTeX。

## figures[]

```json
{"page": 3, "bbox": [72.0, 63.0, 525.7, 243.7], "order": 24,
 "kind": "art_region", "extracted_by": "art_cluster(64 fragments)",
 "caption": "Figure 1: …", "caption_page": 3}
```

`extracted_by` 里的碎片数说明这张图由多少个图元聚成——BERT 的 Figure 1 是 64 个。

## references[]

`{"page":10,"bbox":[…],"order":130,"label":"1","text":"[1] A. Akbik, …"}`

`label` 为 `[n]` / `n.` 中的数字，识别不出为 `null`。

## coverage

```json
{"raw_text_chars": 64060, "running_head_chars": 169, "art_label_chars": 3537,
 "table_chars": 2032, "emitted_chars": 61275, "unaccounted_chars": 0,
 "ratio": 1.0, "order_violations": []}
```

`ratio = emitted / (raw − running_head − art_label)`。`order_violations` 记录"同一栏内 y 回退"的位置，正常应为空。

## warnings[] / cannot_determine[]

`warnings`：`{"code","message","severity"(low|medium|high),"pages"}`。
`cannot_determine`：`{"item","reason","page?"}`。**凡是没读到的东西，只能出现在这里，不能出现在正文里。**

案例入口还会记录 sources、uncertainty 及 contract_gaps。多份材料时，顶层 documents 指向逐文档结果，顶层结构数组附 document_id。只有 OCR、没有原始文字层时字符覆盖率为 null。
