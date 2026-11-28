# Evidence-Bound Literature Graph

一个可被 Agent 调用的文献知识图谱 Skill：从两篇独立论文构建带来源证据的节点与关系，显式处理跨篇合并/拒并，执行至少 3 个真实查询，并支持保留旧 ID 的增量更新。

## 安装与依赖

将本目录安装为 `/skills/weekly-skill`。核心脚本仅需 Python 3.9+ 标准库，无需联网。PDF/OCR 使用运行环境提供的实际工具；缺少时如实降级。SVG 始终可编辑，PNG 由 Pillow/matplotlib 或内置标准库降级渲染器真实生成。

## 一次完整调用

```bash
S=/skills/weekly-skill
python3 $S/scripts/kg.py inspect --input /input --work /app/work
# Agent 阅读实际论文，按 references/schema.md 填写：
#   /app/work/extractions.json
#   /app/work/alignment.json
#   /app/work/queries.json
python3 $S/scripts/kg.py build  --input /input --work /app/work --out /app/output
python3 $S/scripts/kg.py query  --work /app/work --out /app/output
python3 $S/scripts/kg.py render --work /app/work --out /app/output
python3 $S/scripts/kg.py result --input /input --work /app/work --out /app/output
python3 $S/scripts/kg.py verify --input /input --work /app/work --out /app/output
```

输出位于 `/app/output`：完整 `result.json`、四种图谱表示、实际查询结果、对齐决策、冲突与未报告项、增量变更记录、验证报告及 SVG/PNG 预览。

## 最小合成示例

`examples/input/` 内含两篇明确标注为合成材料的可再分发文本，用于演示两篇独立 `source_id`、JATS 段落定位、GO 概念合并、同名不同样品拒并、不同 pH 下数值分别保存及真实查询。它不是正式测试案例或预制答案。

运行自测：

```bash
python3 /app/submission/scripts/self_test.py
```

也可手动从示例开始：

```bash
python3 scripts/kg.py inspect --input examples/input --work /tmp/litgraph-work
cp examples/worked_output/work/*.json /tmp/litgraph-work/
python3 scripts/kg.py build --input examples/input --work /tmp/litgraph-work --out /tmp/litgraph-output
python3 scripts/kg.py query --work /tmp/litgraph-work --out /tmp/litgraph-output
python3 scripts/kg.py render --work /tmp/litgraph-work --out /tmp/litgraph-output
python3 scripts/kg.py result --input examples/input --work /tmp/litgraph-work --out /tmp/litgraph-output
python3 scripts/kg.py verify --input examples/input --work /tmp/litgraph-work --out /tmp/litgraph-output
```

## 方法边界

- 脚本负责确定性证据校验、稳定 ID、图构建、查询、导出与核验；Agent 负责真正阅读原文并作语义抽取/对齐，不能用字符串规则冒充科研判断。
- 未明确批准的跨篇候选不自动合并；相同通用材料术语不表示相同样品、模型、数据集或条件。
- 不提供正式论文图像、补充附件或底层实验数据时，不推断其中的数值。
- 维护时若修改 schema，需同步更新 `SKILL.md`、本说明、示例和 `self_test.py`，并重新执行完整自测。

版本：1.0.0（本题提交版）。许可：代码与合成示例可用于本挑战评审和复用；正式论文材料遵循其各自 manifest 中的许可证。
