---
name: paper-claim-index
description: 从多篇论文构建以原文断言为边的知识图谱，支持跨论文概念对齐、来源过滤、证据查询和增量重建。
---

# 文献断言图谱

先读 /input/task.md、case.json 和 corpus-manifest.json。按清单核对 DOI、作者、来源文件、许可与哈希，选择每篇一个有正文段落的版本。将根级元数据仅归给第一篇。若看到 material.json、primary-material.json 和 secondary-material.json，前者是索引，后两者是证据来源。secondary-publisher.xml 用于核对行内符号。collect 会将这些辅助材料记入 source_versions。对于两种格式的同一 DOI，挑选段落定位最完整的一份，必要时查另一份 XML 复核上下标。脚本用 Python 3.9+ 标准库，读取 PDF 时优先使用 pdftotext，也可使用 PyMuPDF。比赛安装目录为 /skills/weekly-skill。

1. 在安装目录运行 `python3 claims.py collect`，从案例和清单发现来源。顺序或版本需指定时，重复传入 `--paper SOURCE=相对路径`。程序先保存 work/passages.json 和部分结果。文件夹可通过 --input、--work、--out 指定。定位采用原始 JATS 段 ID，缺少 ID 时标记文件内路径。发现空正文、扫描件或来源冲突时写入不确定项并尽量完成可读部分。
2. 从 work/passages.json 的 corpus 使用最终选中的 source_id 与实际段落 ID。排除的重复文件和备选版本列在 source_versions，selected_source_id 指向主版本。同一 DOI 的备选版本不单独计为跨篇来源。Agent 阅读两篇原文，填写 work/claims.json。每条断言写 paper、location、quote、subject、predicate、object、condition。quote 必须是该位置的连续原文，写明两端实体并足以支撑关系方向。节点名与原文拼法不同，可用 subject_surface 和 object_surface 指明短引中的写法。条件、数值和单位保留在断言中。原文转述、实验观察与推测分别记录 assertion_kind 为 reported、observation 或 hypothesis。用 subject_type、object_type 标记题面要求的实体类型。可将明确的数值和单位单独写入 value 和 unit，且两者应能回到该短引。样本名应包含足以辨认的实验上下文。录入中可反复 build 检查。
3. 在 alignments 中为跨篇对应填写 pair、decision、reason。仅在两篇均有证据且定义一致时使用 same_concept；同名的样本、模型实例及不同条件使用 distinct。每个论文内节点保留独立 ID，对齐用于查询扩展。对未决候选不作等价判定，将依据与限制加入 fields 的案例字段。
4. 在 questions 中写至少三个来自实际任务的问题，每项含 question、term，可加 paper 或 predicate 过滤输出。命中已明确区分的同名实体时，查询会列出候选，可加 seed_paper 指定从哪篇论文的实体起查。查询子图及证据也写入 queries.json。type 可选 neighbors、compare 或 path。compare 按独立来源列出原始观察与条件。path 需要 target，按断言方向逐边检索，可设置 max_depth（1–8）。可按 condition、assertion_kind 或 direction（in、out、both）筛选邻边。一次查给定实体的所有有据关系，一次跨篇比较同一概念的结果及不同条件，一次限定论文或谓词核验具体说法。运行 `python3 claims.py build`，查看 output/result.json 和可编辑的 output/graph.json。沿每条返回边核对 source_id、paragraph_id、原文短引和字符区间。核对 output_contract 的字段与类型。空结果只表示当前图未找到匹配。
5. 加入材料时保留已有断言及对齐记录，重新 collect 后 build。如果选中的正文版本改变，按新文件核对原段落与短引，再更新草稿的 paper 和 location。节点和边按来源、名称及证据生成稳定 ID。核对 change_records、concept_groups、conflicts、未获证实的条目和案例要求的 output_contract；原文可支持的额外字段由 Agent 填在 fields。任何退化都要在结果里留下来源范围和原因。

## 最小例子

从安装目录运行 `python3 claims.py collect --input example --work work --out out --paper A=alpha.txt --paper B=beta.txt`。将 example/draft.json 复制到 work/claims.json，再运行 `python3 claims.py build --input example --work work --out out`。示例两篇合成短文各产生一条引用原段的关系。不限论文的查询跨两篇返回两条，限制 A 返回一条，限制未出现的谓词返回空集。
