---
name: evidence-bound-literature-graph
description: 从两篇或多篇真实论文构建可查询、可回查、可增量更新的证据绑定知识图谱。当用户要求文献知识图谱、科研实体关系抽取、跨篇别名/缩写归一、同名冲突处理、论文证据定位、图谱子图查询或新论文增量合并时使用。保留每篇独立来源、JATS 段落 ID 和连续原文短引，明确拒并、冲突、未报告项，输出 graph.json/GraphML/JSON-LD、至少 3 个实际查询、SVG/PNG 预览及完整 result.json。Use for evidence-grounded literature knowledge graphs, cross-paper entity alignment, provenance-bound relations, graph queries, and incremental updates.
metadata:
  agent_created: "true"
---

# 证据绑定的文献知识图谱

按 **读原文 → 抽取论文内对象 → 显式跨篇对齐 → 建图 → 执行查询 → 独立核验** 工作。图谱中的事实只能来自实际输入；共现、相似名称和模型常识都不是关系证据。

## 输入与输出

执行时读取 `/input/case.json`、`/input/task.md` 和实际材料。重点寻找 `corpus-manifest.json`、`material.json`、`primary-material.json`、`secondary-material.json` 与出版方 XML；不得按文件名猜论文内容。根级 DOI/title/authors 只属于第一篇，第二篇元数据必须单独读取。

在 `/app/work` 保存中间产物，在 `/app/output` 保存最终结果。最低交付：

- `result.json`：`case_id`、`output_contract` 的全部原始字段、状态、来源、不确定性、变更与核验记录；
- `graph.json`、`graph.graphml`、`graph.jsonld`、`graph.md`；
- `query_results.json`：至少 3 个**实际执行**的查询，含结果子图与证据；
- `alignment_decisions.json`：合并和拒并依据；
- `graph.svg` 与真实渲染的 `graph.png`；
- `validation_report.json`、`change_log.md`、`uncertainties.md`。

## 快速执行

```bash
S=/skills/weekly-skill
python3 $S/scripts/kg.py inspect --input /input --work /app/work
```

1. 阅读 `work/corpus.json` 中两篇完整正文及 manifest，核对 `source_id`、DOI、作者、许可和段落 ID。若材料为 PDF，先用可用 PDF 文本工具读取；扫描件用 OCR。无法解析的页明确列入限制。
2. 按 `references/schema.md` 写 `work/extractions.json`。逐篇抽取研究者、材料/样品、方法、任务、指标、结论等实质对象。每个对象和每条关系都绑定独立 `source_id + paragraph_id + quote`。`quote` 必须是指定段落中的连续原文短引，不拼接、不改写、不翻译成“原文”。
3. 写 `work/alignment.json`。跨篇默认**不合并**；只有名称/缩写对应且语义、对象类型和上下文一致时才记 `merge`。同名不同样品、模型实例、数据集、实验条件必须 `keep_distinct`。相同通用术语不证明物理对象相同。
4. 写 `work/queries.json`，至少覆盖：一个实体/关系回查、一个跨篇比较、一个路径或冲突/未确定查询。查询应回答任务里的真实问题，不得为了凑数重复同一问题。
5. 构建、查询、渲染、汇总并独立验证：

```bash
python3 $S/scripts/kg.py build --input /input --work /app/work --out /app/output
python3 $S/scripts/kg.py query --work /app/work --out /app/output
python3 $S/scripts/kg.py render --work /app/work --out /app/output
python3 $S/scripts/kg.py result --input /input --work /app/work --out /app/output
python3 $S/scripts/kg.py verify --input /input --work /app/work --out /app/output
```

先保存诚实的结果，再修正 `ERROR` 并复跑；不得通过删除证据检查、伪造查询或补造数值获得“成功”。

## 抽取规则

### 实体

- 只记录在正文实际出现且对任务有科研意义的对象；保留原文名称、缩写、类型、定义和证据。
- 区分通用概念与特定实例：`graphene oxide` 可作为跨篇概念，两个论文各自制备的 `GO membrane` 样品不能因此合并。
- 区分作者本研究的结果、方法描述、背景转述与推测；使用 `assertion_kind` 标注，不把综述引用变成作者实验结论。
- 同名对象、全称/简称、大小写和连字符变体进入候选对齐，不直接合一。

### 关系

- 只使用 schema 中允许的谓词，保持方向；`A outperforms B` 不得反向。
- 每条边只承载一个来源中的断言，保留样品、剂量、温度、pH、数据划分等适用条件。
- 数字关系使用 `reports_value` 并把数值、单位、条件完整放入 `value` 与 `conditions`；不得跨篇平均、拼接或合成统一结论。记录原文数值、单位和原始表示；脚本按连续数值与单位核对，换算值另列说明。
- `supports`、`contradicts`、`outperforms` 必须有明确原文；仅有共现时不用这些谓词。
- 未报告写 `uncertainties`；无法判断的关系放 `unresolved`，不要建边。

### 证据

- JATS 段落 ID 是定位，不是 PDF 页码。没有原 PDF 页码时不得填写“第 1 页”。
- 行内公式和上下标可能已线性化；可用出版方 XML 复核，但不得猜测缺失图像、补充附件或底层实验数据。
- 短引应足以独立支撑实体或关系，通常 8–40 个词；不能仅引一个缩写来支撑复杂因果。

## 运行预算与长论文

单案例预算为 64 次模型请求、900 秒。先写出 `extractions.json`、`alignment.json`、`queries.json` 的可用版本并跑通 `build`，再逐步补全；不要等到最后才落盘。论文较长时按段落分批抽取并随时追加到 `extractions.json`，每批只重读需要的段落。`python3` 不存在时用 `python`。

## 对齐与增量更新

先检查脚本生成的候选（若有），再人工阅读两段证据。每个 `merge` 写明依据，每个高风险 `keep_distinct` 写明冲突/差异。拒并不是缺失，而是有效结论。

加入新论文时，将旧图复制为 `work/previous_graph.json`，保留旧提取与对齐记录，再加入新记录并重建。脚本必须复用旧节点/边 ID；新增、合并、冲突和未决变化写入 `change_records`。不得重排旧 ID，不得用新概念覆盖旧来源断言。

## 查询与核验

查询返回匹配节点、边、结果子图和证据；空结果返回 `status: "no_result"` 与可选的未确定解释。`compare_sources` 按来源分组展示条件和数值，禁止只返回一个合并值。`path` 只表示图中已证实路径，不暗示额外因果。

交付前运行 `verify`，并抽查至少 2 个节点、2 条边和 1 个合并/拒并决策。若有契约字段无法填写，保留原字段、给空值或部分结果，并在 `uncertainties` 说明，不能删字段。

## 异常与降级

| 情况 | 处理 |
|-|-|
| 第二篇材料缺失 | 只建第一篇，`status: partial`，明确无法做跨篇对齐 |
| PDF/ XML 解析失败 | 记录文件、错误和可人工接管位置；使用其他真实可读版本，但不把同篇两种格式算两篇 |
| 引文不连续或段落不符 | 验证报错；回到原文改正，不靠模糊匹配放行 |
| 同名但上下文冲突 | `keep_distinct`，保留双方证据 |
| 关系证据冲突 | 两条来源断言均保留并标 `conflicts`，不投票删除少数来源 |
| 查询无结果 | 返回空子图和 `no_result`，可另记 `unresolved`，不编答案 |
| PNG 依赖缺失 | 使用脚本标准库降级渲染；仍失败则标部分完成，不伪造预览 |

详细字段见 `references/schema.md`，抽取与复核方法见 `references/method.md`。`examples/` 仅为两篇**合成论文**的最小调用示例，不是正式案例答案。
