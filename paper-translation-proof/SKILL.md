---
name: paper-translation-proof
description: 把科研论文或指定章节译成逐段双语稿，核验术语、数字单位、公式与引文，并在案例需要时用原图核对参数和重绘结果。
---

# 科研文献翻译与图证核验

读 /input/task.md、case.json 与实际材料，先确认语向、章节、问题和 output_contract。进入 /skills/weekly-skill。读取文件名和材料清单，使用环境已有工具，按案例预算随译随存。

## 建立段落清单

对 PDF、TXT、MD、TeX 运行 `python3 collect.py /input/实际文件名`，生成 /app/work/segments.json。抽取 PDF 使用 PyMuPDF，缺包时用 pdftotext。检查首尾段、双栏阅读顺序、跨页句、表头和图注。若 PDF 为空或扫描模糊，渲染并 OCR 对应页，回看页图再补录；仍无法辨认时在草稿 limitations 中保留页码、缺口及原因。DOCX、XML 或结构化材料可用环境解析器读取，将正文写成同一数组，每条都有唯一 id、document、location、source。保留 JATS 原始段号、公式编号和材料版本。依照任务限定范围选段，并记录所选范围；全文任务以全部原段为底稿。先运行一次 `python3 proof.py` 保存初始交付。

## 翻译、提取和核验

Agent 阅读每段及其前后文，分批维护 work/draft.json。translations 以段 id 为键，每值含 text 和可选 note、source_hash；terms 为源术语到目标译名的字典，fields 可补案例专有字段。先锁定首现定义、符号和量纲；对一词多义的术语在 note 标注本段释义。逐句核对指代、否定范围、比较基线、因果与限定条件。标题、表头和图注也纳入段落。公式、带单位的数值和文献序号尽量保留原始记法。

运行 `python3 proof.py`，在 output/result.json 逐条检查 review 和 parameters；程序抽取显式的变量数值赋值，其余参数从表格、图注与正文提取到案例指定字段并附定位。必需字段没有支持材料时在 limitations 中保留原因。程序比较数字、单位、行内公式和引用的多重集合；参数互换可能通过集合检查，须逐一核对数值与组别。确定改译后在 change_records 留下原译、修订和依据，再运行脚本并检查 bilingual.md。每次复跑沿用相同段号。

## 原图和重绘

任务需要图证时，从作者原图或 PDF 裁出指定面板并保存图号及定位；用材料支持的参数、方程或数据独立重绘。记录重建代码、轴单位、尺度、参数来源和误差判据。运行 `python3 compare.py original.png redraw.png /app/output/comparison.png`（需 matplotlib、Pillow）。在草稿的 figure_comparisons 数组中写原图定位、重绘路径、比较量及差异。示意图比较结构和标记，数据曲线比较可重复提取的点和数值。缺少原图像素或底层数据时，写清能核对的部分，标注不可判断项。

## 可运行的最小示例

在本目录执行 `python3 collect.py example/paper.txt --output work/segments.json`，再用 `python3 proof.py --case example/case.json --segments work/segments.json --draft example/draft.json --out out`。示例为自撰句子，输出含原译对照、原文行号和参数。把译文中的 7 改成 9 再跑，review 应包含 numbers。案例运行使用案例自身的材料与参数。
## 交付校验

程序优先使用 jsonschema；未安装时使用标准库核对常见字段规则，高级规则列入待核项。对正式输出执行案例契约校验，含必填字段、类型及嵌套字段。请检查 output/validation.json 的状态和每项字段路径。草稿的 fields 字典用于填写案例特有字段。根据明确组名复查对应数值；无显式标签或多重语义关系仍须对照原文。每段草稿可用纯字符串或含 text 的对象。
