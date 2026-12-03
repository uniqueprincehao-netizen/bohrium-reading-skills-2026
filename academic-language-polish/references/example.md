# 最小调用示例

> **以下为合成示例，仅用于说明接口与输出格式，不是任何正式案例的结果。**
> 示例文本为虚构，数字与引用均为占位。

## 输入

`/input/case.json`

```json
{
  "case_id": "demo-000",
  "task": "润色下面的中文摘要，目标为中文期刊摘要，保留全部数字与引用编号。",
  "source_text": "近年来，随着深度学习技术的快速发展，其在路面病害识别中得到了广泛应用。研究表明，基于卷积神经网络的模型可能提高裂缝识别的准确率[2]。本研究在2条高速公路采集了860幅图像，采用5折交叉验证，识别准确率达到0.93。结果提示，该方法在一定程度上优于传统阈值方法，但仍需在不同光照条件下验证。",
  "output_contract": {"polished_text": "string", "change_log": "table", "termbase": "csv", "status": "enum"}
}
```

## 调用

```bash
SKILL_DIR=/skills/weekly-skill
python3 "$SKILL_DIR/scripts/polish.py" ingest --input /input --work /app/work
python3 "$SKILL_DIR/scripts/polish.py" terms  --work /app/work
# 模型：读原文，写 work/termbase.csv；分批润色，写 work/polished.md
python3 "$SKILL_DIR/scripts/polish.py" check  --work /app/work
# 模型：按 check 的行号修硬性问题，写 work/reasons.json
python3 "$SKILL_DIR/scripts/polish.py" package --work /app/work --out /app/output
```

`ingest` 的典型输出（8 行，不刷屏）：

```
case_id      : demo-000
source       : source_text (168 chars, 3 sentences)
lang         : zh -> zh
genre        : journal_abstract_zh
contract     : polished_text, change_log, termbase, status
numbers      : 6 unique tokens
citations    : 1 | xrefs: 0 | protected: 0
abbr/variants: 0 / 2 | hyphen pairs: 0
```

## 术语表（示例）

```csv
canonical,variants,abbr,definition,note
卷积神经网络,卷积网;CNN,CNN,convolutional neural network,首次出现给中文全称并括注缩写
识别准确率,准确率;识别精度,,,全文统一为"识别准确率"
```

## 润色后（示例，节选）

> 近年来，深度学习已广泛用于路面病害识别。已有研究表明，基于卷积神经网络（CNN）的模型可能提高裂缝识别的准确率[2]。本研究在 2 条高速公路采集 860 幅图像，采用 5 折交叉验证，识别准确率达到 0.93。结果提示，该方法在一定程度上优于传统阈值方法，但仍需在不同光照条件下验证。

改动只有三处：删套语、补缩写全称、补中英混排空格。**没有**把"可能提高"改成"提高了"，**没有**删"仍需在不同光照条件下验证"。

## 修改说明（示例，节选）

| # | 位置 | 原文 | 改文 | 类型 | 理由 | 证据 | 含义影响 |
|---|---|---|---|---|---|---|---|
| 1 | 段1·句1 | 近年来，随着深度学习技术的快速发展，其在路面病害识别中得到了广泛应用。 | 近年来，深度学习已广泛用于路面病害识别。 | 删减 | 删"随着…快速发展"套语与冗余介词结构，保留时间范围与事实 | R14 | 无 |
| 2 | 段1·句2 | 研究表明，基于卷积神经网络的模型可能提高裂缝识别的准确率[2]。 | 已有研究表明，基于卷积神经网络（CNN）的模型可能提高裂缝识别的准确率[2]。 | 术语 | 缩写首次出现补全称，后文沿用 CNN；"可能"原样保留 | R7 | 无 |
| 3 | 段1·句4 | 结果提示，该方法在一定程度上优于传统阈值方法，但仍需在不同光照条件下验证。 | 结果提示，该方法在一定程度上优于传统阈值方法，但仍需在不同光照条件下验证。 | 未改动 | 限定密集且均有依据，保持原样 | - | 无 |

第 3 行是示例的重点：**不改也要记录**，否则复核者无法区分"判断后保留"与"漏看"。

## 校验输出（示例）

```
pairs 4 | edited 3 | unchanged 1 | hard 0 | soft 0 | noted 0
protected intact | numbers 6/6 | cites 1/1 | xrefs 0/0 | hedges 4/4
```

## 打包产物

```
output/
  polished_text.md     482 B
  change_log.md       1.9 KB
  change_log.json     2.0 KB
  termbase.csv         118 B
  uncertainties.md     180 B
  result.json         2.4 KB
  run.log              115 B
```

`result.json` 中 `status` 为 `success`（`hard_flags` 为 0、确有改动、理由齐全）；`uncertainty` 至少一条：

```json
[{"kind": "待确认", "item": "段1·句3 的\"5 折交叉验证\"未说明折数划分方式，若期刊要求方法可复现需作者补一句"}]
```
