---
name: academic-slides-edit
description: 按指令检查实际起始学术 PPT、精确编辑指定图形和备注，导出可编辑成稿、逐页差异、来源与渲染记录。
---

# 学术 PPT 局部编辑

## 界定编辑范围

把本轮要求写成受影响页和形状；结合起始稿与论文定位具体改写、图表和备注。对每一笔文本操作写入 slide、shape_id、old_text、text 和 reason；检查旧文本防止对错对象或错版本。移动需提供 old_box_emu。编辑后的版本继承起始稿中的实际母版和版式。已有图表及页序可通过起始稿核查。如任务要求插入图表，准确指定资源和坐标，确认有足够留白。

将 plan.mode 设为 edit 并提供 starting_deck。让 slides 按实际原始页序提供编辑后标题、已更改正文和本页论文来源，保留未改页的页码。每轮提供前版和当前版、逐笔理由、预期修改部件和非目标部件的检查结果。若需要新增整稿且无起始文件，用 create 并把输入情况如实记入结果。如题目另有目标模板且要求换版，使用 adapt 并记录逐页迁移。
## 在 Harness 中运行

先读 /input/task.md 与 /input/case.json，确认语言、受众、最长或固定页数、时长、模板、起始稿、预期修改与 output_contract。检查原论文、材料、图表和数据，按实际资料核实标题与领域。运行：

~~~sh
export PYTHONDONTWRITEBYTECODE=1
python /skills/weekly-skill/scripts/slides.py inspect
~~~

从 /app/work/inventory.json 查看来源和合同。PDF 解析结果按物理页码保存到 /app/work/text。用原页核对图表、公式、数据单位和跨栏阅读顺序。读 /app/work/slide-inventory.json 获取真实尺寸、母版编号、版式、占位符、形状 ID、原文和备注。有模板、首稿或图表定位需要确认时运行：

~~~sh
python /skills/weekly-skill/scripts/slides.py preview --file 'input-relative-file.pdf' --page 4
python /skills/weekly-skill/scripts/slides.py preview --file 'input-relative-file.pptx'
~~~

将任务和源文件推导出的内容写入 /app/work/plan.json。字段与编辑操作见 [执行接口](INTERFACE.md)。针对每页标出扩展条件、样本、对照、效应量与误差方面的必要限定。每条发表在页上的结果都需要可定位依据。图表必须保持刻度、单位、实际数据、图号和说明，允许截取原始版面并说明范围。模板图框采用等比完整显示。逐页备注写可讲的解释、过渡或追问线索。

~~~sh
python /skills/weekly-skill/scripts/slides.py build
~~~

打开生成的 deck.pdf 与逐页 PNG。复核页面上所有标题、上下留白、图表轴与图例、残缺字符、图源、备注和结果强度。修订同一 plan.json 后重跑。核对 /app/output/result.json 所有原始合同字段的值与类型，脚本仅自动填写同义字段。需要形状不同的原字段时，以实际交付为依据将字段值写入 /app/work/fields.json，然后调用 finalize。脚本发现的缺失、未核实或渲染失败必须有对应原因。仅当完成视觉检查、关键数字核查和合同检查后才确认本案成功。部分可用时保留实际 PPTX、来源和已有预览，记录未完成项。

