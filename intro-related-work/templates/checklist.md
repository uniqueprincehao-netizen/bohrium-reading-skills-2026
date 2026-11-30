# 交付核对清单（12 项，逐条可判定）

用法：交付前从上到下走一遍，每项写「是 / 否 + 证据位置」。勾不上的不许含糊过去，写进 `limits` 或 `human_confirmation`。

## A. 结构（4 项）

| # | 检查项 | 判定 | 勾选 |
|-|-|-|-|
| 1 | 四段齐全：研究背景 / 相关工作 / 研究空白 / 贡献，且彼此承接（后段由前段逼出） | 逐段读首句，能复述递进关系 | ☐ |
| 2 | 引言有「为何现在」（技术/数据/成本的外部变化），不是只有「很重要」 | 该段含可核验变化 + 出处 | ☐ |
| 3 | Related Work 段落单位是路线，不是论文：每段首句是路线主张 | 三个首句并列可读 | ☐ |
| 4 | 空白的接口词在 Related Work 末段与空白段各出现一次（同一名词） | `grep` 计数 = 2 | ☐ |

## B. 可比性（2 项）

| # | 检查项 | 判定 | 勾选 |
|-|-|-|-|
| 5 | 比较矩阵 2–3 组、每组 ≥2 篇、六列同构、共同局限列在组内趋同 | `lint.metrics.groups/works` | ☐ |
| 6 | 每组有判词（确立了什么 / 止步于哪），且三组判词不重复 | 三句连读不重复 | ☐ |

## C. 溯源（3 项）

| # | 检查项 | 判定 | 勾选 |
|-|-|-|-|
| 7 | 正文每个测量值都能在 `evidence_ledger` 找到原值（小数位一致） | `lint.metrics.provenance_ratio == 1.0` | ☐ |
| 8 | 每条引文都在 `citation_ledger` 里，且 `verified` 等级支撑该句强度 | `lint.metrics.unknown == []` | ☐ |
| 9 | 没有 `[[CITE_NEEDED]]` 残留；有则已进 `human_confirmation` 且 `status=partial` | `grep` 为空 | ☐ |

## D. 贡献（2 项）

| # | 检查项 | 判定 | 勾选 |
|-|-|-|-|
| 10 | 每条贡献 = 动作 + 对象 + 证据位置 + 边界，且锚点都在台账中 | `lint.metrics.with_anchor == contributions` | ☐ |
| 11 | 贡献 × 证据覆盖：每行 ≥2 个非空，每列 ≥1 个非空（无「有图无贡献」「有贡献无实验」） | 手工看覆盖表 | ☐ |

## E. 语言与边界（1 项）

| # | 检查项 | 判定 | 勾选 |
|-|-|-|-|
| 12 | 套话 0 命中；无「首次 / 显著优于 / 适用于各类场景」类断言；适用条件与证据范围一致 | `lint.metrics.boilerplate_hits == 0` | ☐ |

## 交付物清单（文件级）

| 文件 | 必须含 |
|-|-|
| `/app/output/result.json` | `case_id`、`output_contract` 全字段、`status`、`fact_source_map`、`gap_derivation`、`contribution_binding`、`citation_summary`、`version_boundary`、`verification`、`uncertainties`、`limits` |
| `/app/output/draft.md` | 引言 + 相关工作（+ 参考文献表，若任务要求） |
| `/app/output/change_log.md` | 改动、核验命令与退出码、待确认项、未做到项 |
| `/app/output/uncertainties.md` | 输入层假设（期刊/语言/格式未知时用了什么默认） |
| `/app/work/*` | 三本台账 + 矩阵 + 机检报告（可复现证据） |

## 状态对照（别写错）

| status | 什么情况 |
|-|-|
| `success` | 12 项全勾 + `lint` 0 ERROR |
| `partial` | 有占位引用 / 空白降级为作者判断 / 材料缺页 / 未按模板排版 / 有 WARN 未豁免 |
| `failed` | 未产出可读正文（材料不可读且无替代），`limits` 写明卡点 |
