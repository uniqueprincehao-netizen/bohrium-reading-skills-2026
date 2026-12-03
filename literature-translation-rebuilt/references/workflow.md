# 调用与验收

默认读取 /input/case.json 和 /input 下实际材料。工作文件写 /app/work，交付物写 /app/output。脚本要求 Python 3.9 以上，PDF 读取优先使用 PyMuPDF，也支持环境中的 pdftotext。文本、Markdown、XML、含段落的 JSON、HTML 和 DOCX 正文使用标准库。

本地运行时，在作品根目录执行：

```text
python scripts/translate.py prepare --input examples --work work --output output
```

把 work/batches/001.json 复制到 work/drafts/001.json，填入 translations 首项的 target。示例材料为自撰的一段话，可译为「在 20 °C 下，传感器保持稳定。」然后执行：

```text
python scripts/translate.py build --work work --output output
```

示例输出中 case_id 为 demo-temperature。translation 为字符串，bilingual 首项指回 sample.txt 的 p1。时间和小数符号可在 qa.json 核对。原文依据从相应的 source 段落复制。需要选择范围时，用 scope.json 数组指明实际 unit_id。

- 同一来源的相邻批次带有 previous_context，记录上一批末段的编号和尾部 320 字符。把它用于指代、限定语与术语衔接。
- source.json 保存段落与源文件哈希。原材料改动时，重新 prepare 再按哈希绑定译文。
- drafts 中每个 JSON 各自可校验。损坏的文件会记录在 qa.json，其余文件独立处理。检查冲突和未译段后再发布最终结果。
- 字符偏移基于段落中规范化后的空白。PDF 的 page 为物理页码，从 1 起。
- build 输出 UTF-8 的双语 Markdown、QA JSON 和结果 JSON。输出契约禁止额外字段时，辅助核验记录见 QA 和双语文件。
- 自动核验比较数字与常见单位的配对、不等号、图表及公式类别与编号、显式 LaTeX 公式、编号引用、术语译法与证据短引。自动检查采用段落级匹配。组别与时间点的数值归属、单位换算、否定范围和同一术语的多义用法按原文回查。提取层可能丢失上下标或跨栏内容，需要回看原始页面。扫描件可由 Agent 调用环境 OCR，标记页码并据原契约输出。

## 图形对照接口

需要按实际论文中的卷积尺寸校核示意图时，提供原 PDF、物理页码、图号和原图裁剪框（PDF points）。从原图独立数出一轴的输出格数。验证脚本使用 PyMuPDF、NumPy 和 Matplotlib。

```text
python scripts/verify_figure.py --pdf paper.pdf --page <物理页码> --figure "Figure <图号>" --clip <x0> <y0> <x1> <y1> --observed-output-size <原图格数> --output output/figure
```

脚本从题注读取 i、k、s、p，核对公式与枚举结果，并对照原图格数，输出 JSON 报告及 PNG、PDF、SVG。图中的窗口位置需按原图阅读顺序人工回查。参数未明示时，记录缺口。
