# 实测记录（可直接复现）

本文件只写**实际跑出来**的数字，并给出复现命令。没有跑过的对照不写。
特别说明：本作品**没有**运行“不加载 Skill 的基线 Agent”，因此不声称任何 A/B 分数；
下面的对照是同一条管线在修复前后的差异，属于工程证据，不是基准测试。

环境：Windows 11，Python 3.13，PyMuPDF 2.1；全部单机、无网络依赖。
耗时为本机实测，评测机的绝对值会不同，量级可参考。

## 1. 材料

| 代号 | 内容 | 来源 |
|---|---|---|
| A | *Attention Is All You Need*（15 页，单栏，含 3 表 5 图） | arXiv 1706.03762v7，公开 PDF |
| B | *BERT*（16 页，ACL 双栏，含表格与架构图） | arXiv 1810.04805v2，公开 PDF |
| C | 合成中文论文 PDF（1 页，6 章） | `PyMuPDF` 生成，`china-s` 字体 |
| D | 合成双栏 PDF，内容流按段在两栏间交错（1 页） | `PyMuPDF` 生成 |
| E/F | `scripts/selftest.py` 内置的中英合成文本 | 随 Skill 分发 |

## 2. 端到端结果

| 材料 | 页数 | 一级章节 | 句子单元 | `prepare` 耗时 | `assemble` 耗时 | 锚点 | 锚点校验率 | 数值不一致 |
|---|---|---|---|---|---|---|---|---|
| A（人工写的笔记，27 条引用） | 15 | 11 | 334 | 10.7 s | 0.06 s | 27 | 1.000 | 0 |
| B（冒烟笔记：每章首末句） | 16 | 15 | 568 | 9.2 s | 0.10 s | 30 | 1.000 | 0 |
| C（冒烟笔记） | 1 | 6 | 11 | 1.9 s | 0.03 s | 11 | 1.000 | 0 |
| D（冒烟笔记） | 1 | 5 | 45 | 2.1 s | 0.04 s | 10 | 1.000 | 0 |
| E/F（selftest） | 1 | 6 | — | <1 s | <1 s | — | 1.000 | 捕获到 2 处故意编造 |

A 的 `result.json` 为 `status=success`：论文卡片 6 个必填字段全部有锚点，
`limitations` 显式 `not_reported` 并进入 `uncertainty`。

## 3. 章节对齐（与论文目录逐项核对）

A 的一级章节：Abstract、1 Introduction、2 Background、3 Model Architecture、4 Why Self-Attention、
5 Training、6 Results、7 Conclusion、Acknowledgements、References、Attention Visualizations。
二级/三级共 15 个子节（3.1–3.5、3.2.1–3.2.3、5.1–5.4、6.1–6.3）全部恢复，层级正确。

B 的一级章节：Abstract、1 Introduction、2 Related Work、3 BERT、4 Experiments、5 Ablation Studies、
6 Conclusion、References、Appendix（其后的附录小标题统一归为 appendix）。
已知偏差：`Model Architecture` 本应是 3.1，因 PDF 未抽到其编号而显示为一级（见 CHANGELOG 已知不足）。

## 4. 修复前后（同一材料）

| 现象 | 修复前 | 修复后 | 触发修复的信号 |
|---|---|---|---|
| A 的章节列表 | 含 `Attention Is All You Need`（标题）、`Model`（表头）、`big`、`Petrov et al. (2006) [29]` | 仅真实章节 | 章节数与论文目录不符 |
| A 的子节层级 | 全部拍平为一级 | 3.1–3.2.3、5.1–5.4、6.1–6.3 正确 | 子节缺失 |
| A 的词间空格 | `ofcontinuousrepresentations` | 正常 | 页文本肉眼可见 |
| A 的 p.1 摘要 | `Abstract` 被作者栏启发式误判为表格 | 正常 | 首章缺失 |
| A/B 的正文丢词 | `a architecture`、`more and can reach` | 原文完整 | 新增的 `text_loss` 自检 |
| B 的图页 | 图题被拆成两段并错位 | 图题完整 | `reordered_pages:5,6` |
| 数值误报（A） | 7 处（`450万` vs `4.5 million` 等） | 0 处误报 | `numeric_violations` 明细 |
| 两字中文标题 | `摘要` 漏检 | 检出 | C 的章节从“引言”开始 |

## 5. 数值检查的检出能力（故意构造）

在 `selftest.py` 中写入两条假断言：

- `该模型准确率为 99.9%`，引用的句子只含 `28.4 BLEU` → 被捕获；
- 引用不存在的 `S9#99` → 进入 `bad_ids`，字段降为 `unverified`，不静默通过。

同一组用例里，`4.5 million`↔`450万`、`36M`↔`3600万`、`twelve hours`↔`12小时`、
`eight P100 GPUs`↔`8张`、`one learnable global token`↔`1个` 均不误报。

## 6. 复现命令

```bash
SKILL_DIR=/skills/weekly-skill
python3 "$SKILL_DIR/scripts/run.py" selftest

# 任意一篇 PDF：放到 /tmp/case/input/paper.pdf，另放 case.json（含 case_id）与 task.md
python3 "$SKILL_DIR/scripts/run.py" prepare  --input /tmp/case/input --work /tmp/case/work
#   阅读 /tmp/case/work/brief.md 后写 /tmp/case/work/notes.json
python3 "$SKILL_DIR/scripts/run.py" assemble --work /tmp/case/work --notes /tmp/case/work/notes.json \
        --output /tmp/case/output --case /tmp/case/input/case.json --task /tmp/case/input/task.md
python3 "$SKILL_DIR/scripts/run.py" verify   --result /tmp/case/output/result.json --work /tmp/case/work \
        --case /tmp/case/input/case.json --task /tmp/case/input/task.md --strict
```

合成材料 C/D 的生成脚本未随 Skill 分发（避免混入非资源文件），
`selftest.py` 内置的 E/F 覆盖了同类场景（中英、单栏、坏顺序的文本）。
