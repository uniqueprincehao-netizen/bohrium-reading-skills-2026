# 科研示意图生成与编辑

把科研材料中的实体、关系和版本变更映射到可编辑 SVG。用同一源稿导出 PNG、PDF，并保存元素级证据和改动记录。编辑模式读取现有 SVG 并按元素 ID 修改。

## 运行

Python 3.10+。PyMuPDF 用于分页提取、PDF 检查及 PNG 光栅化。SVG 转 PDF 优先使用已安装的 Inkscape、librsvg、Chromium 或 CairoSVG，最后使用 PyMuPDF。字体名称和目标 DPI 在方案中指定。若工单指定像素尺寸或 PDF 点数，可在方案填写 expected_pixels 或 expected_pdf_points 以核对导出。SVG 的 px 按 96 dpi 换算为 PDF 的 pt。中文、符号、嵌入和印刷色彩要求以实际渲染为准。若需要 PDF/X、CMYK 或专用色彩配置，使用支持该规格的导出器并检查成品。

先阅读 case.json、task.md 和原始材料。下面的输入与输出是合成示例，演示温度读数流向。可用同一套命令把方案换成有证据的真实任务。

```sh
mkdir -p example-work
python scripts/diagram.py inspect --input examples --work example-work --out example-output
cp examples/plan.json example-work/plan.json
python scripts/diagram.py build --input examples --work example-work --out example-output
```

默认路径为 /input、/app/work、/app/output。方案放在 work/plan.json。新建模式的节点用 x、y、w、h 指定矩形，关系用 from、to、type 指定端点和语义，允许 via 途经点、label_xy 标签位置。regions 的 ID 表示分组区域。每个关键元素加入 sources 条目，带 file、locator、elements。颜色仅辅助分组。抑制用端线，方向用箭头，关联用无箭头连线，假设用虚线。图例由实际用到的关系生成。

局部编辑传 starting_svg 和 edits。每条编辑由 id、op、value 组成。op 为 text 或 attribute，后一种需提供 name。现有组和 SVG ID 应持续可追踪。复杂改稿可直接修改 SVG 并验证目标周围布局。渲染所需的图像可嵌入 SVG。使用支持源稿特性的渲染器复核遮挡、字体和箭头。

输出目录包括 figure.svg、figure.pdf、figure.png、figure-map.json 和 result.json。编辑可附 baseline.png。result.json 保留原 case_id，报告实际状态、文件、来源和不确定性。case-specific 字段可在 work/fields.json 填写。需要调整已构建结果的字段时，运行同样参数的 finalize。检查要求的文件是否均存在，检查 PDF 页大小、PNG 像素尺寸及源图实际关系。重复运行使用同一实例的独立输出目录。

合成示例预期有 3 个节点、2 条定向关系、1 项图例以及有效的 SVG、PDF、PNG 文件。改变节点文字或图例可从同一个方案再导出。平台负责正式案例与对照测评。
