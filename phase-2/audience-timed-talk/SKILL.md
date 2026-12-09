---
name: audience-timed-talk
description: 从源论文或科研材料组织适合指定听众和时长的可编辑学术报告，给出逐页用时、发言备注、证据映射和有边界的问答。
---

# 按受众和时长组织学术汇报

## 根据听众安排内容与时间

把听众会判断的问题写成 goal。组会优先考虑设计和下一步，答辩优先说明贡献和适用条件，评审优先给可核对的效果和对照。排好问题、判断所需的方法、证据按强弱排序、结论与边界；为听众熟悉的概念压缩讲解，对不熟悉但会影响判断的指标先定义。

逐页写秒数与过渡，保留明确的留白时间。按任务限制确定备份页是否纳入总页数，用 spoken=false 标记非讲解页，备份页继续保留来源。讲稿要覆盖关键解释并可在相应用时内读完。估算时长后用完整脚本试讲，记录估算和实测的区别。规划围绕研究设计、具体数据、对照和局限的问答，每项有答案、来源、对应页以及证据上限。记录因受众和时长而移到备注、备份或删减的内容理由。使用 timed 并填写 duration_seconds、reserve_seconds、audience、goal、slides[].seconds、qa 和 tradeoffs。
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

