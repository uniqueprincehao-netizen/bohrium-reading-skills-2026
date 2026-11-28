# 失败矩阵：会怎么坏、怎么看出来、怎么兜住

每条都给出**观察点**（在 `result.json` 里看哪个字段就知道坏了）和**处置**。这张表是自检清单，也是不把"看起来像全文"当成功的理由。

| # | 场景 | 现象 | 观察点 | 处置 / 兜底 |
|-|-|-|-|-|
| 1 | 加密 PDF（需口令） | 完全无法读 | `status: refused` | 不尝试破解；直接说明并返回输入标识 |
| 2 | 扫描件、无文本层、有 OCR | 文本有错字，字形非原样 | `provenance.ocr_pages` 非空、`warnings` 有 `ocr_pages`(high) | 标 `partial`；引用需人工比对 `pages/*.png` |
| 3 | 扫描件、无文本层、无 OCR | 抽不到任何字 | `status: cannot_determine` | 输出逐页 PNG + `cannot_determine`，绝不返回空文本冒充成功 |
| 4 | 双栏被误判为单栏 | 右栏内容插在左栏段落之间 | `document.page_columns[].n_columns`、`order_violations` | 先看 `n_columns`；顺序错时 `text` 会出现语义断裂（同一句里跳话题） |
| 5 | 单栏被误判为多栏 | 段落被腰斩 | `n_columns > 1` 但 `gutters` 落在文字中间 | 阈值见 heuristics §4；`validate_columns` 会合并极窄列 |
| 6 | 跨栏宽表把页面切成错误的 band | 表前/表后段落顺序乱 | `blocks[].band`（内部）、`order_violations` | 表区间由规则横线确定，不依赖文本 |
| 7 | 页眉被当成正文 | 每页开头重复一句话 | `running_heads.headers` 为空但正文首块重复 | 见 heuristics §6：位置 + 重复双条件 |
| 8 | 章节标题被当成页眉删掉 | 目录里缺 `References` | `outline` 少节 | 同上；标题不重复，因此不会被删 |
| 9 | 参考文献把小字正文吞掉 | 附录段落 `kind: reference` | `blocks[].kind` 分布 | §8.9：遇到下一个标题即停止 |
| 10 | 脚注混进正文末段 | 末段末尾出现 `1https://…` | `blocks[]` 中 `kind: footnote` 缺失 | heuristics §7 三条件 |
| 11 | 图被当成表 | 表数虚高、图数偏低 | `tables[].grid` 里是 `Input`/`Token Embeddings` 一类标签 | 先定图后定表 + 图形区重叠 45% 丢弃 |
| 12 | 两栏并排的表被合并 | `n_cols` 是两表之和大 | `tables[].bbox` 横跨栏缝 | 按 x 连续性切分横线；幻影表用"是否有横线真的跨过栏缝"判别 |
| 13 | 表行被合并成一格 | 一格里有 3 个以上数字 | `tables[].grid` | 检出后改用 token 对齐，`warnings` 写明行数变化 |
| 14 | 多层表头列数偏少 | booktabs 表只有 2 列 | `n_cols <= 2` 且 `confidence < 0.7` | `warnings` 明确"可能存在多层表头"；需人工 |
| 15 | 单元格小数错位 | `932` 而原文 `93.2` | 单元格文本 | 字符几何重排（heuristics §9 表） |
| 16 | 单元格混入相邻行 | 单元格里出现整句 | `grid` 某格异常长 | glyph origin 二次过滤 |
| 17 | 公式上下标丢失 | `α2` 而非 `α^{2}` | `equations[].scripts` 为空 | 基线 + 字号双条件；`latex_validated` 恒 false |
| 18 | 希腊字母变方框/问号 | `U+FFFD` 或 `?` | `equations[].confidence` 降到 0.4、`warnings` | 字体缺字形，无法恢复；如实标注 |
| 19 | 覆盖率不足 | 有字未进任何块 | `coverage.unaccounted_chars > 0` | `warnings: coverage_below_threshold` |
| 20 | 解析器抛异常 | 进程非 0 退出 | `summary.md` 内含 traceback | 仍写出 `result.json`（`status: partial`），异常末行进 `warnings` |
| 21 | 输入目录没有 PDF | 无从下手 | `status: cannot_determine` + `files_seen` | 列出看见的文件名，不猜路径 |
| 22 | 页数被 `--limit-pages` 截断 | 只解析前 N 页 | `input.pages_parsed < pages` | 结果里保留真实总页数，不谎报全篇 |

## 复核动作（按顺序，5 分钟）

1. `status` 是什么？`status_reasons` 说了什么？
2. `coverage.ratio` ≥0.99 且 `unaccounted_chars == 0`？
3. `order_violations` 为空？
4. 抽 3 个 `blocks[].bbox` 对着 `pages/page_N.png` 看位置。
5. 所有 `confidence < 0.6` 的表逐格核对。
6. `warnings` 里 severity=high 的条目逐条读。

任何一条不满足，就把结论降级为"部分完成"，并在引用时注明页码——不要用散文式的"论文说了 X"盖过定位信息。
