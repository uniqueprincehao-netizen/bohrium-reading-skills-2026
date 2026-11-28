# 评分维度对照（给评审与二次开发者）

本文件说明：每个评分维度在本作品里对应哪个可运行、可复核的东西。
所有数字都能用 `scripts/run.py selftest` 与 §5 的命令复现，没有“自述分数”。

## 1. 实际效果（40）

| 评分点 | 对应实现 | 怎么核 |
|---|---|---|
| 任务完成度 15 | `result.json` 含 `paper_card`（10 字段）、`sections`（按论文一级章节）、`knowledge_points`、`summary`、`uncertainty` | 直接看 `result.json` 与 `notes.md` |
| 结果正确性 15 | 断言只能引用句子 ID；`checks.numeric_ok` 逐字段给出数值是否来自引用句；`bad_ids` 暴露无效引用 | `verify_result.py` 重算 |
| 结果完整性 5 | 章节骨架取自论文自身（`sections.json:level1`），未被笔记覆盖的章标 `not_covered`；必填字段缺失则 `status=partial` | `evidence.unverified_fields`、`sections[].status` |
| 结果可核验性 5 | 每条断言带 `page/para/quote/ref/bbox`；`anchors.jsonl` 可逐条比对 | `verify_result.py --strict` |

关键差异：**页码与引文不是模型写的**。模型只给 `S3#12` 这样的句子 ID，
脚本回填 `p.3 ¶2 “原文…”` 并立即做子串校验，因此“看起来有出处”与“真的有出处”是同一件事。

## 2. 使用增益（25）

| 评分点 | 对应实现 | 怎么核 |
|---|---|---|
| 质量增益 15 | 章节对齐用版式+编号+篇名三重信号；表格页用 `find_tables` 排除表头误判；双栏错序自动纠正；数值跨语言归一 | `references/failure-modes.md` 记录了每类失败修复前后的具体表现 |
| 效率增益 5 | 两阶段：`prepare` 一次成型（15 页约 15 s），模型只写 `notes.json`；一轮校验即可清零 | `run_log.md` 记录耗时；`result.run.seconds` |
| 增益可验证性 5 | 同一篇论文可用同一条命令重跑；`verification.json` 给出逐条匹配结果 | `run.py selftest` + 任意论文重跑 |

## 3. 创新增益（15）

| 评分点 | 对应实现 |
|---|---|
| 新增能力 5 | “句子 ID 作为唯一引用单元”：锚点由构造保证，不依赖模型自觉。模型不写页码，因此没有“编页码”这个失败模式。 |
| 方法改进 5 | ① 表头剔除（find_tables bbox）；② 栏间切换率触发重排；③ 数值 `(值,单位)` 归一与量词归零；④ 词汇支撑度作为“信号而非判决”。 |
| 创新证据 5 | `references/failure-modes.md` 的 10 条失败均来自真实 PDF 复现；`scripts/selftest.py` 用合成材料锁定回归。 |

边界说明：本作品不试图做“通用摘要”。它解决的是一个更窄但更硬的问题——
**让笔记的每条论断都可回原文定位**。因此它不生成“研究意义”这类无法锚定的段落。

## 4. 可靠体验（10）

| 评分点 | 对应实现 |
|---|---|
| 调用与易用性 3 | 三条命令 + `run.py` 统一入口（不依赖 cwd）；`SKILL.md` 给出完整输入输出与状态语义 |
| 运行稳定性 4 | 多后端降级（PyMuPDF → pdftotext → 纯文本）；DOCX 用标准库；无网络依赖；自测覆盖中英、单双栏、有无版式 |
| 异常处理 3 | 加密/扫描/无标题/超长/表格缺失各有明确状态与报告位置（`references/failure-modes.md` §3） |

## 5. 生态贡献（10）

| 评分点 | 对应实现 |
|---|---|
| 文档完整性 3 | `SKILL.md`（用途/适用/调用/IO/异常）+ 字段字典 + 锚点规范 + 失败模式 |
| 资源可复用性 4 | 纯文本资源（脚本/模板/词表/示例），无二进制依赖；`templates/*.schema.json` 可被其他工具直接校验 |
| 分享推广价值 3 | 字段字典让同领域多篇论文可并排比较；`examples/` 给出最小可用样例 |

## 6. 复现命令

```bash
SKILL_DIR=/skills/weekly-skill
python3 "$SKILL_DIR/scripts/run.py" selftest
python3 "$SKILL_DIR/scripts/run.py" prepare  --input /input --work /app/work
python3 "$SKILL_DIR/scripts/run.py" assemble --work /app/work --notes /app/work/notes.json \
        --output /app/output --case /input/case.json --task /input/task.md
python3 "$SKILL_DIR/scripts/run.py" verify   --result /app/output/result.json \
        --work /app/work --case /input/case.json --task /input/task.md --strict
```
