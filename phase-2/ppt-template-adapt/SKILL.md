---
name: ppt-template-adapt
description: 把实际起始学术演示稿及其原始证据迁移到指定 PPTX/POTX 母版和版式，交付可编辑成稿、来源、逐页格式偏差和渲染检查。
---

# 学术 PPT 模板与格式适配

## 逐页迁移版式

读取并渲染起始稿和目标模板。记录实际显示尺寸、母版、标题和正文区、页脚及图框。将旧页的主要内容映射到目标母版的对应版式，区别示例页和真实交付页。保留原页序、原句、数字、符号、图号、注释和讲稿，除非任务明确允许重排或改写。使用 target layout 的 master/index 和真实 placeholder idx。目标无相应占位符时记录原生形状替代方案和偏差。用原稿形状 ID 或原论文原图复用图表，完整等比显示。先把内容压缩或调换合适的目标版式，再按任务允许的字号调节。需要维持确切字体时核对 PDF 字体并解释替代。

使用 adapt，提供两个真实文件 starting_deck 和 template。为每页写 source_slide、实际 layout、必要的 slots 和 visuals。用起始幻灯片及论文或数据双重定位。复核目标模板的母版、主题、版式文件及每一页的版式引用，再逐页比对修改前后的读者可见变化，特别留意长标题、混合字体、图片裁切、页脚和页数。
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

