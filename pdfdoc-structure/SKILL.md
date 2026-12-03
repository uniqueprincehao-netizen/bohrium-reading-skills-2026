---
name: pdfdoc-structure
description: 解析科研 PDF 的版面结构并为结果提供原文页码和坐标。适用于恢复多栏阅读顺序、提取表格、章节、题注、公式或参考文献，以及核对指定段落或表格单元格。
license: MIT
---

# 科研 PDF 文档解析

先读实际的 `/input/case.json`、`/input/task.md` 和材料列表。确认任务所需章节、表格、证据及输出字段。正文、争议读法和结论以 PDF 页面为准；图表仅做结构定位，题目要求的值需核对行列与单位。

## 正式调用

```bash
python3 /skills/weekly-skill/scripts/run_case.py --input /input --out /app/output
```

要求 Python 3.9+ 和 PyMuPDF 1.24+；本地可用 `python3 -m pip install "PyMuPDF>=1.24"` 安装，平台环境先检查预装解释器。脚本在本地读取文件。OCR 为可选，取决于实际安装的引擎和语言数据。程序先保存初始状态，完成后在相同路径写入最终结果。

- 顶层 `result.json` 记录 `case_id`、`status`、`sources`、`uncertainty` 和案例原始契约字段。单个 PDF 在顶层输出 `document.md`、`blocks.jsonl` 与表格 Markdown。多份 PDF 在 `doc1/` 等子目录保留完整结果，可由顶层 `documents` 及每个结构项的 `document_id` 回查。
- 所有页面从 1 开始编号，`bbox=[x0,y0,x1,y1]` 单位为 PDF 点，原点在左上。核对顺序时先读左栏到底、再读右栏，同时检查跨栏标题或跨页段落是否正确衔接。表格单元使用 cells 中各自的 page 和 bbox。跨页表格使用 page_regions 核对各物理页，不同编号的表格分别核验。计数覆盖率无法证明阅读顺序和表格归属正确。
- 加 `--pages` 生成用于核对的 PNG。扫描无可恢复文字时记录无法判断的页面；已有的短句仍保留。图像 OCR 对公式、上下标和数字尤其容易混淆，请回看对应坐标。加密且无法读取时保留原因。
- 可用 `--question "Which sensor had a delay of 17 ms?"` 返回候选原文及页码。可传入多个 --question。未指定时读取案例中的 questions 或 question。候选项由词项重合检索，需回查具体行列及上下文。若任务只给出一般说明，按案例契约交付解析结果即可。
- 若 `contract_gaps` 非空，按实际材料填写适用的专属字段，包括题目指定的类型或嵌套结构，并保留证据。如果需补充结果，将额外字段写到 `/app/work/fields.json`，重新运行上方命令并加 `--fields /app/work/fields.json`。未报告、无法辨认、运行失败分别说明。
- 在结果中检查每个必需字段的类型与内容，对阅读顺序回退、低置信表格、OCR 页和未分配字符按页核对。`latex_like` 为符号转写，未验证能否作为 LaTeX 编译。无竖线和多层表头的列界及跨格可能需要人工确认。

## 最小示例

在工作目录生成一份带两行两列表格的合成 PDF，并执行实际入口。PDF 和解析结果仅在运行时产生。

```bash
SKILL=/skills/weekly-skill
python3 "$SKILL/examples/make_case.py" /app/work/sensor-example
python3 "$SKILL/scripts/run_case.py" --input /app/work/sensor-example --out /app/work/sensor-output
```

示例输出节选应有 `case_id="sensor-example"`、一个位于第 1 页的表格，行标签为 A，该行 Delay 为 `17 ms`。可将结果中表格的页码、坐标和单元格与生成的 PDF 交叉核对。

算法阈值及已知失败场景见 `references/heuristics.md`、`references/failure-matrix.md`。单份 PDF 的底层字段及格式见 `references/output-contract.md`。

