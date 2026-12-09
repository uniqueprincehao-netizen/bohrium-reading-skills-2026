# 执行接口

## 环境

需要 Python 3.10+、python-pptx 1.0+、PyMuPDF 1.23+、Pillow，以及 LibreOffice Impress。优先使用比赛环境已有工具。独立复跑时可以用 pip 安装三个包，并用系统软件包或官方安装程序安装 LibreOffice，让 soffice 出现在 PATH。以目标模板和使用语言检查字体。脚本报告 PDF 中实际使用的字体，人工核对与目标模板字体、特殊符号和视觉输出。

## 计划文件

在 /app/work/plan.json 写 UTF-8 JSON。路径以 /input 为根，例子中的任务材料均为本地合成。模板可为 PPTX 或标准 POTX。原始合同、页数与模板约束以 case.json 和 task.md 为准。

| 字段 | 用法 |
|---|---|
| mode | create 从证据建稿，edit 修改起始稿，timed 按时排讲，adapt 把起始稿迁入目标模板 |
| slide_count | 固定要求页数。上限任务填实际设计页数，再另行核对是否合规 |
| template | 目标模板相对路径，适配必填。create 和 timed 有指定模板时必须填写 |
| starting_deck | edit 和 adapt 必填，指向实际起始稿 |
| slides | 按演示顺序的页级对象。edit 使用起始稿页序填写元数据 |
| uncertainty | 未知信息、冲突材料、最低限度的替代及残余问题 |
| audience、goal | 听众与本次分享所要回答的问题 |
| duration_seconds、reserve_seconds | 整数总秒数及未分配给讲解页的时段 |
| qa、tradeoffs | 问答及取舍。每条问答提供 question、answer、boundary、slides、sources |

每页支持以下字段。

- role 表明封面、问题、研究设计、结果、局限、结论等叙事作用。封面用 cover 或 title。
- title 是可见页标题。claim 可精确记录页面主张。body 是从原始材料提炼的短段数组。
- sources 包含 file、locator，并可用 page 指定从 1 开始的 PDF 页码、quote 提供可核查的短引文。表格写数据行列，图片写图及面板，全文结论写章节或段落。用途不同的来源附上 role。
- notes 写口述解释，transition 写过渡，seconds 写计划用时。spoken=false 标记不计入口头时长的备份页。适配可以填写原稿的备注全文。
- layout 为 slide-inventory.json 中唯一的版式名，或使用 { "master": 0, "index": 1 }。若未指定，自动选择可用版式并记录实际选择。
- slots 可指定 title、body 的真实占位符 idx。body_box 可调所在页正文框，坐标为 [x, y, w, h] 并以画布宽高归一化。allow_fallback=false 禁止生成替代文本框。
- title_pt、body_pt 可应用任务明示的字号。若无明确规定，优先继承模板样式，检查版面后再调整。
- source_slide 为起始稿的 1 基页码，adapt 必填。原因可记入 reason。
- visuals 包含图块配置。指定 box 或 visual.placeholder，若版式已有正文槽，要在计划里分配视觉区域。默认每页最多两个视觉块。
- uncertainty 记录本页的科学边界或人工核验项。

## 图表

图片项目用 kind=image，提供 file、caption 及所需的 box 或 placeholder。PDF 图片项目还需 page 和 clip_pt=[x0,y0,x1,y1]，单位为 PDF 点，原点在左上。看完整原页确定裁切，保留原来的轴、图例、单位和面板。若起始稿直接含图片，提供 from_slide 与 shape_id，脚本读取原图资源，再按目标区等比嵌入。源图以可替换的图片对象插入。

原生表格用 kind=table。抄录结果提供 cells 矩形二维数组，首行为表头。来自 CSV/TSV 的表格提供 file 和 columns，rows 为可选的从 1 开始的数据行索引。表格中的值、空值、单位按源材料核对。避免用截图去推断数值，未给数据的图表作为原图引用。复杂图形和高密度表格需要为其安排适当的尺度和版式。

## 局部编辑

edit 的 edits 数组支持以下操作。

| op | 参数 |
|---|---|
| replace_text | slide、shape_id、old_text、text、reason。简单替换保留运行样式，改变行数时以旧首段样式为基础，并记录实际处理方式 |
| notes | slide、notes、可选 old_text、sources、transition、seconds |
| move | slide、shape_id、old_box_emu、box |
| insert_visual | slide、visual。使用上述视觉对象并明确 box |

页码从 1 开始。shape_id 和旧内容来自实际起始稿清单。遇到复杂混排、表格单元格、OLE 对象、需要增删页或非常规版式修改，检查原始内容与交互工具，保留可复核的修改对照。报告会记录未成功应用的操作；如需保留原版，使用输入起始稿，脚本输出单独的新文件。

## 实际产物

正常运行会在 /app/output 生成 deck.pptx、deck.pdf、逐页 deck-NN.png、slide-map.json、change-log.json、run-report.json 和 result.json。编辑会带 before.pdf，定时报告带 talk-plan.json。需要看起始稿逐页渲染时使用 /app/work/before。自动检查模板部件、范围、页数、页上可提取文本、越界形状以及图源定位。科学结论、PDF 中复杂符号、实际位置、图例、样式与页脚仍需对照源材料和逐页 PNG 核实。

result.json 记录可编辑源、实际输出、逐页证据、来源、变更、运行状态、未知项和版本。按 case.json 的 output_contract 补写有明确语义和类型的字段。若需要重命名产物或重新打包证据，先生成真实文件，随后将对应字段写入 /app/work/fields.json，执行 finalize。流程中出现依赖或素材缺失时保留已经生成的交付物，并记录具体文件或操作及后续影响。

## 最小本地示例

在工作目录外新建演示工作目录，子目录 input 和 work 会自动生成。参数 demo 可替换为其他目标目录。示意输入与输出另见 [示例](examples/README.md)。

~~~sh
python scripts/example.py create demo
python scripts/slides.py inspect --input demo/input --work demo/work --out demo/output
python scripts/slides.py build --input demo/input --work demo/work --out demo/output
~~~

