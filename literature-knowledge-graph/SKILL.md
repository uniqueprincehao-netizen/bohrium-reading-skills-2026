---
name: evidence-bound-literature-graph
description: 从多篇科研文献提取有原文证据的实体与关系，区分同名对象，支持跨论文对齐、带证据的查询和保留旧 ID 的更新。
---

# 文献知识图谱

## 核对本次材料

读取任务说明及 `case.json` 的交付字段。运行 `python3 /skills/weekly-skill/scripts/kg.py start`。打开 `/app/work/corpus.json`，以其中的 files、sources 和 uncertainties 对照案例清单。JSON 和 JATS XML 可以混用；核对每篇的标识、DOI、正文段数及首末段。同一论文的两个格式只算一个来源。收录不足两篇时先定位缺少或无法读取的文件，保留可用来源并如实说明跨篇分析的范围。遇到只提供 PDF 的论文，使用环境中的文本抽取或 OCR 工具恢复原文与页码，整理成带 source_id 和 paragraphs 的材料后重新 inspect。

start 会先保存本案例的部分结果，并生成 `/app/work/passages.jsonl`。每一行包含 source_id、paragraph_id、章节、来源文件与原文。按研究问题查找相关段落，分别阅读两篇文章中命中的上下文，再选择连续短引。检查 corpus.json 的来源清单以核对同篇多种格式。若执行中断，result.json 会标明已完成的阶段。

## 把抽取绑定到原文

使用 `/app/work` 中的三份模板创建 `extractions.json`、`alignment.json`、`queries.json`。字段和合法关系见 `references/schema.md`。每篇先独立抽取对象及原文短引，标明论文、段落编号与章节；只有能明确核对物理页时才写页码。数值关系保留样品、数值、单位、测量条件。分别标记作者观察、引用他人结果和研究假设。关系方向应能用短引中的主语与宾语解释。

再做跨篇对齐。材料或方法的缩写相同，先核对全称、组成、处理过程及条件。合并时给双方证据；同名异物记录 keep_distinct；原文不足时保留未决项。两篇论文各自报告的数值保持独立。增量案例把旧图放在 `/app/work/previous_graph.json`，保留已有抽取和对齐记录后加入新材料。

## 执行查询并复核

根据案例提出至少三个能在当前图上实际执行的问题。例如查一个实体的原始依据，查两篇在不同条件下的测量值，再查两个实体间有证据的路径。用 `python3 /skills/weekly-skill/scripts/kg.py all` 完成建图、查询、渲染、结果装配与核验。可用 `--input`、`--work`、`--out` 指定目录。

逐项查看 `/app/output/validation_report.json`、`query_results.json` 和 `result.json`。沿一条跨篇查询回查两个来源，验证每条边的方向、证据短引和条件。查询无结果时给出空结果及证据边界。确认输出满足本次案例的字段要求，记录合并、冲突和未报告项。合成示例仅用于熟悉格式，正式图使用本次输入的论文。
