# 体裁规范、限定强度与语域

## 1. 限定强度阶梯（本 Skill 的核心不变量）

润色可以换词，**不能换档**。四档之间移动一律视为改变结论，须作者确认。

| 档 | 功能 | 中文 | 英文 |
|---|---|---|---|
| L0 局限/边界 | 声明证据边界、外推限制 | 尚不能、仍需进一步验证、样本有限、仅限于、无法排除、初步、探索性 | remains unclear, cannot rule out, further work is needed, limited to, in this sample, preliminary, exploratory |
| L1 弱推断 | 提示可能性、相关性 | 可能、或许、似乎、提示、倾向于、在一定程度上、有望 | may, might, could, appears to, seems to, suggests, tends to, is consistent with, is associated with, in part, potentially |
| L2 中等报告 | 报告本研究观察到什么 | 表明、显示、说明、反映、意味着、支持 | indicates, shows, demonstrates, reveals, supports |
| L3 强断言 | 因果、普适、首次 | 证明、证实、决定、导致、引起、必然、首次、填补空白 | proves, establishes, confirms, determines, causes, leads to, always, never, for the first time |

移动规则：

- L1 → L2：**降级允许**（"提示"→"表明"仍算加强，需在说明里注明依据；若原文数据不支持，回退）。
- L2 → L3：**禁止**。`check` 判 `R4` 硬。
- L0 删除：**禁止**。整段重写最常见的损坏就是这一条。
- 反向（L2/L3 → L1）同样禁止：削弱的结论不再是作者的结论。

**相关 ≠ 因果**：`与…相关`／`associated with` 不能改成 `导致`／`causes`；`影响` 是中性词，改成 `决定` 即升档。
**程度副词是隐性升档**：`显著`、`大幅`、`明显`、`有力地`、`significantly`、`substantially` 加在无统计支持的句子上，等同 L2→L3。

判断"这句到底几档"的方法：问"如果审稿人拿这句话要求我提供证据，我拿得出吗？"拿得出 → L2 可留；拿不出 → 必须回到 L1 或加 L0。

## 2. 体裁规范

| 体裁 | 结构 | 人称/时态 | 硬禁忌 |
|---|---|---|---|
| 期刊摘要（中） | 目的—方法—结果—结论 | 第三人称或"本文"，不用"笔者" | 引用编号、未定义缩写、绝对化、"首次" |
| 期刊摘要（英） | background—gap—objective—methods—results—conclusion | 方法/结果过去时，结论现在时 | 引用、未定义缩写、novelty 无据 |
| 引言 | 领域现状→具体缺口→本研究 | 现在时陈述领域，过去时述本研究 | "随着…的快速发展""具有重大意义"等套语 |
| 方法 | 材料—流程—参数—分析 | 英文过去时为主 | 参数、单位、版本缺失 |
| 结果 | 只报观察 | 过去时 | 在结果里解释原因 |
| 讨论 | 主要发现→与已有工作比较→局限→意义 | 现在时为主 | 结论强于证据、忽略反面证据 |
| 学位论文章节 | 引言—方法—结果—小结 | "本文/本章"统一 | 章节间术语漂移 |
| 基金申请书 | 需求—现状与缺口—目标—方案—可行性—创新—预期成果 | 现在时述现状，将来时述计划 | "国际领先""填补空白""首次"无据；过度承诺 |
| 审稿回复 | 意见原文—回应—改动位置 | 现在时/过去时混用可 | 对抗语气、笼统承诺"已全面修改" |

摘要字数：中文 250–350 字；英文 200–300 词。超了先删背景套语，不删结果数据。

## 3. 中文常见问题

| 问题 | 例 | 改法 |
|---|---|---|
| 套语开头 | 近年来，随着…的快速发展 | 直接给事实或趋势数据 |
| 空泛评价 | 具有重要的意义／取得了良好效果 | 说清对谁、在哪方面、幅度多少 |
| 动词名词化 | 对…进行了分析／开展了研究 | 分析了／研究了 |
| "的"字堆叠 | 对网络韧性的影响的评价 | 拆句或改动词 |
| 四字格排比 | 点多面广、任务繁重 | 换具体数量或范围 |
| 无主句 | 通过实验发现… | 实验结果表明…／本研究发现… |
| 被字滥用 | 被广泛应用于 | 已广泛用于／广泛用于 |
| 连接词堆砌 | 首先…其次…此外…同时…最后 | 留 1–2 个，其余靠语序衔接 |
| 绝对化 | 所有、必然、完全、彻底、唯一 | 视证据改为多数/通常/在本文样本中 |
| 句式单一 | 连续"…，…，…。" | 长短交替，一句一个信息焦点 |

标点：中文用全角，英文用半角；中英混排时数字与单位、英文词与汉字之间加一个半角空格（`3 家医院`、`AUC 为 0.91`）；范围用一字线（`0.88–0.94`）；引用编号紧贴文字不加空格（`准确性[3]`）。

## 4. 英文常见问题

| 问题 | 例 | 改法 |
|---|---|---|
| 名词化堆叠 | the implementation of the optimization of the model | we optimized the model |
| 被动连用 | was conducted, was observed, was shown | 主动与被动交替，方法段可被动，讨论段宜主动 |
| 时态漂移 | The model achieves… we observed… | 方法/结果过去时，结论现在时，全段统一 |
| 冠词 | in the China / a evidence | 专名不加 the；不可数不加 a |
| 逗号粘连 | The sample was small, the results were unstable. | 分号或加连词 |
| however 位置 | But the result, however, was… | However, the result was…（句首，后加逗号） |
| 报告动词过强 | prove, confirm | show, indicate, suggest（按证据强度选） |
| 主语过长 | The fact that the model performed well in three hospitals shows… | The model performed well in three hospitals, which shows… |
| 冗余副词 | very, really, quite, greatly | 删；用数据说话 |
| 缩写未定义 | CNN（首次） | convolutional neural network (CNN)，后文用 CNN |

报告动词按强度选：`suggest < indicate < show < demonstrate < establish < prove`。选哪个看证据，不看语感。

## 5. 直译腔对照（中→英，30 条）

| 直译 | 建议 |
|---|---|
| With the rapid development of X | As X has expanded / Given the growth of X |
| has important significance | matters for / is relevant to |
| plays an important role in | contributes to / shapes / is central to |
| carry out research on | study / examine / investigate |
| make an analysis of | analyze |
| has the characteristic of | is characterized by / is |
| research work | work / research |
| based on the basis of | based on |
| as we all know / it is well known that | （删，或给引用） |
| the reason is because | because |
| to a certain extent | in part / partly |
| not only … but also | and / as well as（少用） |
| in the field of | in |
| the author thinks | we argue / this study argues |
| this paper mainly studies | this study examines |
| through the experiment | experiments show / experimentally |
| more and more | increasingly |
| greatly improve | improve |
| further study is needed | further work is needed |
| according to the above analysis | as shown above |
| in today's world | currently |
| with the continuous development of | as … continues to expand |
| make a discussion on | discuss |
| give a description of | describe |
| at the same time | simultaneously / also（看语境） |
| in the last few years | in recent years |
| it can be seen that | （删，直接陈述） |
| there are many studies | several studies（给数量或引用） |
| has been widely used | is widely used |
| under the condition of | under / when |

## 6. 语域红线

期刊与基金文本中，以下词一出现就要有证据，否则删或降档：

`首次`、`首创`、`填补空白`、`国际领先`、`重大突破`、`完全`、`彻底`、`必然`、`毫无疑问`、`众所周知`、`显著优于`（无统计检验时）。

审稿回复中禁止：`审稿人误解了`、`我们认为这一意见不成立`、`已在文中全面修改`（须给页码/行号）。

## 7. 什么时候"不改"才是对的

- 作者用了不常见但准确的术语（如"抗毁性"与"韧性"分指两事）→ 保留，进术语表并加 `note`；
- 原文限定词密集（讨论段的局限陈述）→ 保留其密集，语言可精简但档位不动；
- 学科惯例与通用语域冲突（如化学式、统计符号、基因名大小写）→ 服从学科惯例；
- 作者的个人语体（短句、第一人称复数）→ 只要不违规就不统一成"标准腔"。

润色的成功标准是"读者读不出被润过"，不是"读起来像模板"。
