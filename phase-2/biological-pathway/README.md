# 生物机制与通路图绘制

Trace physiological cell and organism pathways to primary source figures, captions, methods and results. Assign each node the source entity type and retain the exact species, gene/protein distinction, complex composition, cell type and compartment. Keep separately evidenced contexts in separate panels. Only normalize aliases supported by the input. Place membrane or compartment boundaries visibly and route transport to its actual destination. A binding observation is an undirected binding edge, source-supported activation is an arrow and inhibition is a flat end. For modification name the observed modification and label the target or site only when explicitly supported. For proposed links use a distinct dashed route and label its support. Link each edge to an experiment or source locator with condition and evidence kind. Preserve source-limited claims and alternate explanations. Apply this workflow to non-dual-use biology.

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
