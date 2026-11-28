# 失败模式与处置

设计原则：**宁可标注，不可编造**。任何一步不确定，都落到 `uncertainty` 或 `verification.checks`，
并在成品里留下可继续编辑的痕迹（而不是悄悄丢掉或猜一个值）。

## 1. 核验检查项全集

| check | level | 触发条件 | 处置 |
|-|-|-|-|
| `doi_syntax` | error | DOI 不匹配 `^10\.\d{4,9}/…` | 条目仍输出，DOI 原样保留待人工改 |
| `doi_duplicate` | error | 同一 DOI 出现在多条记录 | 去重应已合并；残留说明记录字段差异过大，列出待人工判断 |
| `missing_author` | warn | 无作者 | 条目输出，作者位留空 |
| `missing_year` | warn | 无年份 | 同上；APA 位置写 `(n.d.)` |
| `missing_container` | warn | 期刊论文无刊名 | 条目输出，刊名位留空 |
| `year_out_of_range` | error | 年份 < 1500 或 > 2100 | 原样输出并标记 |
| `page_malformed` | info | 起始页含非数字 | 保留原页码字符串 |
| `preprint_source` | info | 来源为 arXiv/SSRN/预印本 | 提示确认是否已有正式版 |
| `uncited_reference` | info | 库中条目未被正文引用 | 不进文献表（顺序编码制），列在核验里 |
| `weak_topical_match` | warn | 新增引用匹配分 < 0.22 | 保留引用，提示复核 |
| `existing_citation_mismatch` | warn | 原有引用所在句与所引文献匹配分 < min_score+0.02 | 不改动原引用，提示复核 |
| `numeric_claim_unverified` | warn | 论断含量化表述，而所引文献题名/摘要无同一数值 | 提示核对原文数据 |
| `evidence_gap` | warn | 论断分 ≥ max(0.35, claim_min) 但无条目过线 | 不插引用，逐句列出 |
| `unresolved_marker` | — | 正文编号找不到对应条目 | 保留原编号字面量，不参与重排 |
| `unknown_citekey` | — | `\cite{key}` 的 key 不在库中 | 保留原命令 |
| `unmatched_author_year` | — | `(Smith, 2020)` 找不到对应条目 | 保留原文 |
| `unresolved_placeholder` | error | 成品残留 `{{C:` | 属实现缺陷，必须为 0 |
| `unresolved_citation` | error | 成品出现 `[?]` | 同上 |
| `numbering_gap` | error | 正文编号不是 1..n | 必须为 0 |
| `contract_field_unmapped` | — | 契约字段无法映射 | `contract_echo` 置 null 并列入 `contract_unmapped` |

## 2. 典型失败场景

### 2.1 文献库缺失或为空

- 现象：`library` 与 `references` 都为空，或给了路径但文件不存在。
- 处置：转从文末参考文献章节解析；仍为空 → 只做结构与格式整理，`status: partial`，
  所有论断句进 `evidence_gap`，`uncertainty` 写明「无文献库，未插入任何引用」。

### 2.2 文末列表解析不全

- 现象：条目跨行、混排中英、缺类型标志、页码写成 `45-56, 60`。
- 处置：`parse_ref_string` 用类型标志 `[J]/[M]/…` 或 APA 的 `(年)` 作为锚点分割；
  解析失败保留整行作 `title`，并记 assumption「第 i 条未能结构化，未参与重排」。

### 2.3 正文编号与文末列表不一致

- 现象：正文出现 `[12]` 但列表只有 10 条；或列表顺序与正文首次出现顺序不同。
- 处置：先按 DOI、再按题名匹配建立旧号→条目映射；匹配不到时按位置回退；
  仍失败则该编号保留原样并告警，**不重新分配**（避免张冠李戴）。

### 2.4 疑似重复但证据不足

- 现象：同作者、题名 0.75 相似、一方是预印本。
- 处置：不自动合并，记 `decision: review`，在 `dedup_report.md` 单列「待人工确认」。
  理由：误合并会让两条文献永久丢失，比漏合并代价高。

### 2.5 同名作者的不同文献

- 现象：`Wang F.` 2023 年有两篇不同题名。
- 处置：题名相似 < 0.90 且同年 → 判为不同文献，写 `same_author_diff_work`，
  避免「同作者=同一人=同一文」的误判。

### 2.6 DOI 无法验证

- 现象：离线环境无法解析 DOI。
- 处置：只做语法校验与库内一致性校验；`verification.note` 明确写
  「离线核验仅做字段级与文本级检查；DOI 可解析性需联网确认」，**不声称已核实**。

### 2.7 中文稿配英文库（或反向）

- 现象：中文句与英文题名零词面重合，候选分为 0。
- 处置：走术语对译软匹配（`resources/lexicon_zh_en.txt`），命中 ≥ 2 项才计分，
  并在 `basis` 标注来源；词典未覆盖的领域会漏匹配，此时降 `--min-score` 或补词条。

### 2.8 稿件格式不支持

- 现象：`.pdf`、`.doc`、`.wps` 等。
- 处置：报错 `unsupported manuscript format`，`status: failed`，
  `result.json` 写明原因；不尝试猜测内容。

### 2.9 契约字段名古怪

- 现象：`output_contract` 用 `deliverable_1`、`artifact_A` 之类无语义名字。
- 处置：映射不到就置 null 并列入 `contract_unmapped`，同时在 `summary` 说明
  「契约字段 X 未映射，可用 result.json 的 Y/Z 字段」，不静默丢弃。

### 2.10 运行中断

- 处置：顶层捕获异常，仍写 `result.json`（`status: failed` + `error` + 末 2000 字 trace）；
  已产出的稿件与文献表保留，便于续跑。

## 3. 不可接受的输出

- 引用指向库里不存在的条目。
- 为了「看起来完整」而补造作者、年份、卷期页、DOI。
- 声称「已核验文献真实存在」而实际未联网。
- 把匹配不上的编号随便重排。
- 把 `warn` 全部静默忽略却在 `status` 写 `complete`。
