# 句式规则与套话黑名单

目标只有一条：**每一句都带信息**（实体 + 关系 + 条件）。删掉后读者信息量下降的句子保留；删掉后毫无损失的句子，就是套话。

## 1. 黑名单（`lint.py` 按此正则扫描，数据见 `boilerplate.json`）

### 中文（命中即 WARN，密集出现按 ERROR 处理）

| 套话 | 为什么废 | 换成 |
|-|-|-|
| 近年来，…受到广泛关注 / 成为研究热点 | 不含任何具体事实 | 「自 2019 年 X 被提出后，___ 从 A 提升到 B[引用]」 |
| 随着…的快速发展 / 迅猛发展 | 时间标志无信息 | 直接给变化量或技术约束 |
| 具有重要的理论意义和现实意义 | 评价而非事实 | 删，或写「使 ___ 在 ___ 条件下可行」 |
| 国内外学者对此进行了大量研究 | 空转 | 直接进入分组 |
| 取得了良好的效果 / 效果显著 | 无数字 | 给指标与数值 |
| 仍然存在一些不足 / 有待进一步研究 | 未点明 | 点名前提与场景 |
| 本文的创新点在于 | 宣告而非陈述 | 直接写动宾结构 |
| 众所周知 | 读者不需要 | 删 |
| 在一定程度上 | 稀释论断 | 给条件或删 |
| 有效地 / 很好地解决了 | 无边界的完成式 | 给范围与数值 |

### 英文

| Boilerplate | Replace with |
|-|-|
| has attracted widespread attention / has become a hot topic | the specific shift + number + citation |
| With the rapid development of X | the constraint or capability change, quantified |
| plays an important role in | what it does, mechanically |
| In recent years, many researchers have studied | go straight to the grouping |
| achieved good/great performance | metric + value + condition |
| However, there are still some limitations | name the assumption and the scenario |
| To the best of our knowledge, few studies | state the search scope, or drop the claim |
| It is well known that | delete |
| significantly outperforms | value + test |
| can effectively solve | bound it: under which conditions, by how much |

判定口径：**一句话里去掉评价词后若剩不下「谁对谁做了什么、在什么条件下、差多少」，就是套话。**

## 2. 段落功能：首句与末句是承重墙

| 段落 | 首句必须 | 末句必须 |
|-|-|-|
| 背景 P1 | 给出该领域**已确立的事实**（带引用/数字） | 把范围收到本文问题的上一层 |
| 问题 P2 | 用「但/然而 + 具体条件」把缺口打开 | 说清「为什么调参解决不了」 |
| 为何现在 P3 | 一个可核验的外部变化（数据/算力/规范/成本） | 交棒给本文动作 |
| 我们做了什么 P4 | 一个动宾句（提出/形式化/给出） | 一句方法骨架的收尾，不带结果 |
| 贡献 P5 | 「本文的贡献如下」或直接列条目 | 最后一条贡献落在证据最硬的那条上 |

中间句可以松，首末句不能松。**只写首末句也能读懂全文**，是这一节合格的标志。

## 3. 限定语分级（不要一律加，也不要一律不加）

| 强度 | 句式 | 用在 |
|-|-|-|
| 硬断言（有原文/数据） | 「X 在 Y 条件下达到 Z[引用]。」 | 台账 `verified:"fulltext"` |
| 范围限定 | 「在 ___ 规模/分布下，X 优于 Y。」 | 证据只覆盖部分条件 |
| 归属他人 | 「A2021 报告称 ___。」 | `verified:"abstract"` |
| 作者判断 | 「we argue / 我们认为，___。」 | `strength:"author_judgment"` |
| 检索范围声明 | 「我们在 ___ 范围内未检索到 ___。」 | 想说「没有」但没有穷尽证据 |

禁止用「据我们所知，这是首个…」——换成检索范围声明，把可反驳性交出去。

## 4. 时态、自称、语态

- 英文：既有工作用现在时（`A enforces feasibility`）或过去时（`A proposed`）均可，**全篇统一**；本文动作用现在时（`We cast …`）；结果用过去时或现在时统一。
- 自称：`we`（单/多作者都用 we，避免 `I` 除单作者学位论文）；中文用「本文」，不用「我们」与「笔者」混用。
- 被动语态只用于「动作执行者不重要」时；贡献句一律主动（`We give …`）。
- 中文避免「进行了…的研究」「对…进行了分析」这类动词虚化，改实动词：分析→拆解/比较/估计。

## 5. 连接词纪律

- 每段最多 1 个转折词（但/然而/However），多了说明论证在打转。
- 禁「首先/其次/最后」用于并列研究路线（那是罗列，不是论证）；改用实质关系词：`相比之下`、`与此互补`、`代价在于`、`同一前提下`。
- 「因此」只在真有因果时用；「此外」只在同层级补充时用，且全段 ≤1 次。

## 6. 术语一致性（评审最容易记差评的点）

- 同一个概念全篇一个词：`研究空白` 不要中英混写成 `gap`；`滚动时域` 不要时而 `滚动窗口`。
- 首次出现给英文原名与缩写，之后只用缩写：`滚动时域优化（rolling-horizon optimization, RHO）`。
- Related Work 末句与空白段首句**共用同一名词**（接口词），这是硬要求，`lint.py` 会查该词是否两处都出现。

## 7. 改写示例（前 → 后）

**例 1（背景空转）**
- 前：近年来，随着物流业的快速发展，中欧班列受到了广泛关注，许多学者对此进行了研究。
- 后：中欧班列 2023 年开行 1.7 万列，较 2016 年增长约 9 倍[NRA2024]；运量上升使「单通道失效即全网延误」成为可观测的运营风险[Feng2023]。

**例 2（贡献无锚点）**
- 前：本文提出了一种新颖的方法，显著提升了网络的韧性，具有重要的应用价值。
- 后：本文将扰动传播建模为带容量约束的级联过程，给出韧性下界的闭式表达（第 3 节），并在 3 类扰动情景下验证该下界与实际仿真的偏差 <8%（表 4）。

**例 3（Related Work 逐篇）**
- 前：Zhang 等提出了 A 方法。Li 等提出了 B 方法。Wang 等提出了 C 方法。
- 后：围绕扰动后的重路由，工作可分为两支：以 Zhang 为代表的静态重优化，和以 Li 为代表的在线规则调整。前者在已知扰动下最优但需重算，后者响应快但在级联场景下会震荡。二者的共同代价是都把容量视为充裕。

**例 4（英文套话）**
- 前：With the rapid development of deep learning, RAG has attracted widespread attention and achieved good performance.
- 后：Retrieval-augmented generation raises answer accuracy on open-domain QA from 41.2 to 58.7 EM when the retriever is fine-tuned on the target corpus [Liu2023].

## 8. 数字与单位

- 数字与单位间英文加空格（`0.4 s`、`1.7 × 10^4`），中文按国标可紧排（`0.4秒`）。
- 小数位与台账一致，不四舍五入、不改有效位。
- 百分比变化写清基线与方向：`由 0.81 升至 0.87（+7.4%）`，不写「提升 6%」（易被读成 0.81×1.06）。
- 千分位与量级统一：`10^3 节点`（不用 `1000+ 节点` 混写）。
- 区间用 `–`（en dash）：`441–458`；页码、年份区间同理。

## 9. 交付前朗读检查

把 Introduction 的每段首句连读一遍：如果听着像「本文很重要，因为很重要」，回炉。把每段末句连读一遍：如果听不出递进（事实 → 问题 → 时机 → 动作 → 清单），说明段落顺序错了。
