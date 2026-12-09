# 制作可编辑的科研图形摘要

Develop one visual storyline from the material: question, method, central result and conclusion. Assign each panel one claim and source. Show the baseline or comparator when required. Keep results tied to conditions, units, populations and uncertainty. Use actual figures or crop paths for central evidence, and keep editable text, labels, arrows and quantitative marks. For a compact nonnegative comparison from an actual CSV/TSV table use measurements. Explicitly specify categories, value_column, category_column, unit and file so the bars read the table directly and leave row-level evidence. Reuse color and visual encoding consistently, label the scale, preserve any relevant proportions or spatial relations and reserve the caption for details that do not belong in the main view.

## 执行

Python 3.10+，配合 PyMuPDF。优先使用本机可调用的 Inkscape、librsvg 或 Chromium 导出 PDF。CairoSVG 与 MuPDF 支持静态 SVG 的备用导出。所需中文或科学符号字体以实际预览核对。运行位置和结果字段依任务单确定。

```sh
mkdir -p example-work
cp examples/plan.json example-work/plan.json
python scripts/diagram.py inspect --input examples --work example-work --out example-output
python scripts/diagram.py build --input examples --work example-work --out example-output
```

方案中用 nodes 和 regions 的 x、y、w、h 放置对象。可设 shape 为 box、ellipse 或 decision。用 edges 的 from、to、type、via、start_xy、end_xy、label、legend 和 stroke 指定连线语义、路由和图例。sources 的 file、locator、elements 将 ID 绑定到证据。用 expected_pdf_points、expected_pixels 和 dpi 记录要求的尺寸。编辑通过 starting_svg 和 edits 读取真实源稿，记录修改目标的 ID、修改前后与来源。op 支持 text 和 attribute，attribute 需设置 name。

示例是合成输入。示意输出包括分组命名的 figure.svg、真实 figure.pdf、figure.png 和 figure-map.json。result.json 使用输入标识记录产物与不确定性。用于展示调用接口与导出检查。正式案例在平台执行时提供。
