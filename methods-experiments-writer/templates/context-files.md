# 上下文文件模板（三份合一，使用时按标题拆回 /app/work/ 下的三个文件）

## 1. steps.yaml

# 复制到 /app/work/steps.yaml 后填写。
# 规则：≥3 步；每步必须有 input / operation / output；有分支的步必须有 decision。
# operation 里不要出现「然后/接着/随后/then/after that」——出现即判定多步压缩，需拆成两步。
steps:
  - id: S1
    name: ""            # 2-12 字，动词短语
    input: ""           # 上一步的产物或原始数据，写具体形态（token id 序列 / 图像张量 N×3×224×224）
    operation: ""       # 做了什么，一个动作一句话；超过 220 字符请拆步
    output: ""          # 产物形态与维度
    decision: ""        # 可留空；有分支时写「若 <条件>，则 <动作>，否则 <动作>」

## 2. baselines.yaml

# 复制到 /app/work/baselines.yaml 后填写。
# 规则：至少 1 个；version / budget / metric / n_runs 缺一不可，dispersion 缺失会降级为待核。
baselines:
  - name: ""            # 方法名，与结果表一致
    version: ""         # 复现版本 / commit / 原论文报告值（写清是哪一种）
    budget: ""          # 「同数据划分，同调参预算」或「引用原论文报告值，未重训」
    metric: ""          # 与主指标同名
    n_runs: ""          # 该基线跑了多少次
    dispersion: ""      # ±标准差 或 95% CI

## 3. limitations.md

<!--
复制到 /app/work/limitations.md。每行一条，行首用 "- "。
不合格写法：本方法在极端情况下可能性能下降，未来将进一步改进。
合格写法：<触发条件> 下，<哪个指标> <往哪个方向变> <幅度或量级>，<为什么>。
-->

- 类别描述文本缺失时，提示适配层退化为随机权重，开放集场景下 macro_f1 下降约 8 个百分点。
- 输入超过 128 token 被截断，长文档分类任务上信息损失明显，需改用分段聚合。
