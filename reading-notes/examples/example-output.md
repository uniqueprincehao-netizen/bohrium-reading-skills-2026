# 论文笔记：Sparse Attention for Long Document Classification

- 状态：**success**　页数：1　结构：numbered　锚点校验率：1.0
- 生成：2026-11-26T16:02:41+00:00　skill 1.0.0

## 一句话概括

论文检验稀疏注意力能否用于长文档分类：以局部窗口 64 加一个全局词元替代全连接注意力，在三个基准上平均准确率 94.1%，仅比稠密基线低 0.3 个百分点，显存降至 62%；但未验证超过 32000 词元的输入。

## 一、论文卡片

| 字段 | 内容 | 证据 |
|---|---|---|
| 题目 | Sparse Attention for Long Document Classification | 无 |
| 研究问题 | 稀疏注意力能否在长文档分类上达到稠密注意力的精度，同时降低显存？ | A1, A2 |
| 数据/材料 | THUCNews、IMDB、arXiv 三个分类基准。 | A3 |
| 方法 | 四层稀疏注意力块，隐藏维度 256，局部窗口 64，外加一个可学习全局词元；Adam，学习率 3e-4，训练 10 轮。 | A4, A5 |
| 主要发现 | 三数据集平均准确率 94.1%，比稠密基线低 0.3 个百分点，显存降至基线的 62%。 | A3 |
| 局限 | 作者未单列局限，仅在结论中说明未评测超过 32000 词元的输入。 | A6 |
| 结论成立的前提 | 结论以 64 词元局部窗口、隐藏维度 256 与最长 32000 词元的输入为条件；更长输入未验证。 | A4, A6 |
| 贡献 | 在分类任务上验证稀疏注意力可用更小显存逼近稠密精度。 | A7 |
| 结论 | （not_filled） | — |
| 后续工作 | （not_filled） | — |

## 二、章节笔记

### S0 Abstract（p.1–1）
- **目的**：提出待验证问题：稀疏注意力能否匹配稠密注意力。
  - ↳ p.1 ¶1 [S0#1] “We test whether sparse attention matches dense attention on long document classification.”
- **结果**：三个基准上准确率 94.1%，显存节省 38%。
  - ↳ p.1 ¶1 [S0#3] “On three benchmarks the sparse model reaches 94.1 percent accuracy while using 38 percent less memory.”

### S1 Introduction（p.1–1）
- **目的**：指出长文档下自注意力显存呈平方增长，而稀疏方法的分类精度损失尚不清楚。
  - ↳ p.1 ¶1 [S1#1] “Long documents can exceed tens of thousands of tokens, and standard self-attention costs memory quadratic in sequence length.”
  - ↳ p.1 ¶1 [S1#2] “Existing sparse methods are mostly validated on generation tasks, so their accuracy loss on classification remains unclear.”

### S2 Method（p.1–1）
- **方法**：四层稀疏注意力，隐藏维度 256，局部窗口 64，全局词元 1 个。
  - ↳ p.1 ¶1 [S2#1] “The model stacks four sparse attention blocks with hidden size 256, a local window of 64 and one learnable global token.”

### S3 Results（p.1–1）
- **结果**：平均准确率 94.1%，低稠密基线 0.3 个百分点，显存为基线 62%。
  - ↳ p.1 ¶1 [S3#1] “On THUCNews, IMDB and arXiv the sparse model averages 94.1 percent accuracy, 0.3 points below the dense baseline, while memory drops to 62 percent of that baseline.”

### S4 Conclusion（p.1–1）
- **结论**：稀疏注意力可以更小显存逼近稠密精度，但未验证超长输入。
  - ↳ p.1 ¶1 [S4#1] “Sparse attention can approach dense accuracy on long document classification at a much smaller memory cost.”
  - ↳ p.1 ¶1 [S4#2] “We did not evaluate inputs longer than 32 thousand tokens.”

## 三、知识点

| # | 类型 | 术语 | 表述 | 证据 |
|---|---|---|---|---|
| KP1 | method | 局部窗口注意力 | 每个词元只关注邻近 64 个词元，使显存随长度线性增长。 | A4 |
| KP2 | result | 精度—显存权衡 | 准确率下降 0.3 个百分点，显存降至 62%。 | A3 |

## 四、核验

- 锚点 9 条，通过 9（exact 9），校验率 1.0
- 数值不一致：0 处
- 无证据字段：无
- 机器可判定：page/quote 存在性；句子 ID 有效性；断言数值 ⊆ 引用句数值；契约字段齐全
- 需人工确认：论断是否忠于原意；方法条件是否完整；局限是否被作者明确表述

## 五、不确定性与边界

- **局限**：原文无 Limitations 节，仅结论一句话提及输入长度上限。（S4）
- **显存口径**：62% 为相对基线的比例，原文未给绝对显存数值与硬件型号。（S3）
- **non_paged_input**：non_paged_input: 文本类输入无真实页码，锚点以段号为单位（prepare）
- **backend**：backend:plaintext(no_typography)（prepare）
