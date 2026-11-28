# 最小示例（合成材料，非正式案例）

这里的材料是**合成的教学样例**，不是平台评测案例，也不是预置答案。
它的作用是让你在 30 秒内看清“输入长什么样、中间产物长什么样、输出长什么样”。

## 输入

- `input/paper.txt`：一页合成论文（摘要 + 4 个编号章节），刻意写短，便于逐句核对。
- `input/case.json`：示例契约（`paper_card / section_notes / knowledge_points / evidence`）。
- `input/task.md`：示例任务。

## 跑一遍

```bash
SKILL_DIR=/skills/weekly-skill
python3 "$SKILL_DIR/scripts/run.py" prepare  --input "$SKILL_DIR/examples/input" --work /tmp/ex-work
# 读 /tmp/ex-work/brief.md，照着 example-notes.json 的写法改成自己的 notes.json
python3 "$SKILL_DIR/scripts/run.py" assemble --work /tmp/ex-work \
        --notes "$SKILL_DIR/examples/example-notes.json" --output /tmp/ex-out \
        --case "$SKILL_DIR/examples/input/case.json" --task "$SKILL_DIR/examples/input/task.md"
python3 "$SKILL_DIR/scripts/run.py" verify   --result /tmp/ex-out/result.json \
        --work /tmp/ex-work --case "$SKILL_DIR/examples/input/case.json" --strict
```

预期：`status=success`，`anchor_count=9`，`verified_rate=1.0`，`numeric_violations=0`。

## 文件说明

| 文件 | 是什么 |
|---|---|
| `example-brief.md` | 阶段 1 产出的底稿（模型读这个写笔记） |
| `example-notes.json` | 模型唯一手写的中间产物（论断 + 句子 ID） |
| `example-output.md` | 阶段 2 渲染的人读笔记（**示例输出**） |
| `example-result.json` | 交付主文件（**示例输出**，含锚点与校验统计） |

## 这个例子想说明的三件事

1. **模型不写页码**：`notes.json` 里只有 `S3#1` 这样的句子 ID，页码与引文由脚本回填。
2. **数值必须来自引用句**：`94.1%` 来自 `S3#1`；如果把 `94.1` 写成 `95.1`，
   `verify` 会报 `numeric_mismatch`，且提示改引用而不是改数字。
3. **没报告就标没报告**：`limitations` 引的是结论里那句“未评测超过 32000 词元”，
   而不是替作者补一段泛泛的局限。
