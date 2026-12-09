---
name: paper-to-slides
description: 将原始论文或科研材料转成以证据为主线的可编辑学术幻灯片，含逐页原文定位、完整图表、演讲备注和实际渲染。
---

# 论文转学术 PPT

## 规划论文主线

先确定论文的研究问题、方法、核心发现和适用边界，再决定页序。机制论文按问题、区分机制的关键对照、直接发现、解释边界组织。方法论文先明确基线或瓶颈，再解释验证设计、性能结果和代价。综述页按证据主题和异质性组织。抓住原论文自己的贡献，用源材料同时支持标题与图表，避免用引言中他人的发现代替本文结果。

在页数限制内先保住封面、问题、方法或设计、关键结果和结论与局限。结果页标题写可限定的发现，正文解释图中比较的组别、读数或条件。最终一页回答开场问题，列出证据覆盖到哪里。给每张候选原图记录图号、PDF 页码、面板与分组，把具体图形绑定到支持它的 claims。为借用图、引文和推断保留各自的来源和边界。将 plan.mode 设为 create，提供实际模板与每页 sources、notes。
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

