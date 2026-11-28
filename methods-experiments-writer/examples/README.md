# 示例：接口演示（非正式案例）

> **本目录全部为合成数据**：`ToyBench-1k` 与 `HintNet` 均为虚构，配置、日志、指标都是为了让抽取规则可被检验而编造的。
> 这里演示的是**接口形状与调用流程**，不是任何评测案例的答案，也不代表真实实验结果。

## 目录

```
demo_case/
├── case.json            # 模拟 /input/case.json：case_id + output_contract + 材料清单
├── manuscript.md        # 论文初稿（含一处故意设置的学习率矛盾：2e-4 vs 配置 1e-4）
├── configs/train.yaml   # 计划配置
├── logs/train.txt       # 实际执行记录（GPU/版本/种子/子集规模/耗时）
├── src/train.py         # argparse 默认值 + manual_seed + dtype/device
├── requirements.txt     # 依赖清单（证据：环境清单存在）
├── ctx/                 # 作者上下文文件（对应 SKILL.md §4.2）
│   ├── steps.yaml
│   ├── baselines.yaml
│   └── limitations.md
└── expected/            # 示意输出（标明为示例，只为展示字段形状，不是完整交付）
    ├── section_only.md
    └── result.json
```

## 复现这次演示

```bash
cd <skill>
mkdir -p /tmp/demo_work && cp examples/demo_case/ctx/*.yaml examples/demo_case/ctx/*.md /tmp/demo_work/

python scripts/mxw.py build \
  --case examples/demo_case/case.json \
  --task examples/demo_case/task.md \
  --out /tmp/demo_out --work /tmp/demo_work
```

示例返回 partial。训练轮数有配置和日志支持，重复次数及启动命令仍待作者确认。正文里的学习率与配置冲突，两个值及各自定位保留在 source_map.md；正文包含待确认标记。expected/ 中的两个摘录演示字段和呈现格式。

复核结果时查看 section_only.md 的训练设置、source_map.md 的冲突行，以及 result.json 的 uncertainty 和 number_gate。以上仅针对合成输入。

## 最小可跑片段

```yaml
# 只要这三行就能跑通抽取与成稿
seed: 42
train: {optimizer: AdamW, lr: 1.0e-4, batch_size: 16, epochs: 30}
data: {dataset: ToyBench-1k, split: "8:1:1"}
```

```bash
python scripts/mxw.py build --case examples/demo_case/case.json --out /tmp/out --work /tmp/work
# → /tmp/out/methods_experiments.md 已含数据、训练设置、评价协议；
#   步骤表、基线表、复现命令为占位并列入 gaps_and_questions.md
```
