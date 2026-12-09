# 科研数据图表生成与编辑

## 从真实输入生成

运行环境使用 Python 3.10+、Matplotlib 3.7+、Pillow 和 PyMuPDF。读取工作簿用 openpyxl。已有 SVG 优先用已安装且在 PATH 中的 Inkscape 导出 PDF，使用 PyMuPDF 渲染 PNG。PyMuPDF 也可直接转换常规 SVG。中文排版按实际字符覆盖从可用字体中选取，例如 Noto Sans CJK SC 或 Microsoft YaHei。安装本地依赖可执行 `python -m pip install "matplotlib>=3.7" pillow pymupdf openpyxl`。Harbor 中优先使用预装资源。

```sh
python -B /skills/weekly-skill/scripts/chart.py inspect
python -B /skills/weekly-skill/scripts/chart.py build
python -B /skills/weekly-skill/scripts/chart.py finalize
```

默认按 `/input`、`/app/work`、`/app/output` 查找输入、计划和交付目录。本地运行各命令都可以传入 `--input`、`--work`、`--out`。每次用独立的工作区和输出目录，便于确认本次生成的文件。

### 绘图配置

`plan.json` 包含 `tables`、`panels`，可提供 `style`、`sources`、`uncertainty`、`review`、`style_edits`。

| 字段 | 配置 |
| --- | --- |
| `tables` | 键为表别名，值为 `{"file":"data.csv"}`。Excel 支持 `sheet`。表头默认第一行，可设 `header_row`。CSV/TSV 可设 `encoding` 和 `delimiter`。Excel 用缓存值，应先确认公式有结果。 |
| `panels` | 每个面板用唯一的 ASCII `id`、`type`、`table`、`x`、`y`、`x_label`、`y_label`。支持 `bar`、`line`、`scatter`、`box`、`heatmap`。可用 `where` 按列筛选，或 `series` 给出多个 `{"label":"Series A","where":{"Treatment":"a"}}`。每个系列也可用 `x` 或 `y` 覆盖映射，适配宽表。 |
| `bar`、`line`、`scatter`、`box` | `bar` 和 `box` 的 x 为分类。`line` 和 `scatter` 默认数值 x，可设 `categorical_x`。用 `x_order` 指定分类顺序。连续轴可设 `xscale`、`yscale` 和 `x_limits`、`y_limits`。箱图用原始观测值，默认 1.5 IQR 须标入图注。 |
| `heatmap` | `x` 和 `y` 是分类列，`value` 为着色数据列，`color_label` 写色标变量及单位。可设 `color_limits`、`color_center`、`cmap`。向读者说明缺失格和配色语义。 |
| 误差、缺失和注释 | 用 `error` 绑定对称误差列，或用 `error_low`、`error_high` 绑定绝对区间上下限。有误差时填写已核实的 `error_kind`，可用 `error_label` 明确图面文字。`n` 保存源样本量字段，`annotations` 指定 `id`、`label`、`xy` 和原文 `sources`。偶发空 y 在折线中保留为断点。已知缺失标记写入 `missing_tokens`。 |
| `style` | `width_mm`、`height_mm`、`dpi`、`font_family`、`font_pt`、`axis_pt`、`line_pt`、`marker_pt`、`columns`、`background`、`colors` 等。默认 140 × 90 mm、300 DPI、白底，色彩为常规 RGB 工作流，记录 ICC 检测结果。 |
| `style_edits` | 按 `target` 指定 `figure` 或面板 ID，填写 `field`、`value` 和 `reason`。适用于对原计划进行版式调整，编辑前后重新比较图元数据绑定并记录结果。 |
| `sources`、`review` | 来源项为 `{"file":"paper.pdf","locator":"p. 4, Table 2, treatment row","role":"error definition"}`。`review` 记录实际核查过的图面项、版本或待确认问题。 |

只有材料页时，在 `/app/work` 写 UTF-8 表及定位文件。表的配置写成 `{"file":"extracted.csv","anchors":"anchors.json"}`。定位文件以 `行号:列名` 为键，值须含原始输入的相对 `file`、页/表/单元格 `locator`、从原始材料独立核对的 `value`。行号从 1 开始，计入表头。CSV/TSV 的多行记录用物理起始行。首次作图检查同类数据的单位与倍数。确需聚合、换单位或转换时，把具备原值和公式的处理脚本、转换表及锚点作为交付证据，绘图计划引用转换值，结果中说明两套数值的对应关系。

### 编辑现有 SVG

`{"mode":"edit_svg","source_svg":"existing.svg","dpi":300,"edits":[...]}`。在 SVG 中找待修改元素的 `id`，每项写 `target`、`field`、`value`、`reason`。可用 `before` 对比约定旧值。`field` 可为 `fill`、`stroke`、`stroke-width`、`font-size` 等演示属性，或 `style:fill` 等内联样式属性。文字修改用 `text`，定位到单一文本节点，并提供 `sources`。如果没有 ID，添加可复核 ID 并在变更中记录，再用自行编写的编辑脚本及原始文档比对保留其他对象。工作区代码应把相关依赖、参数、输入定位和输出文件保留到交付。

用 `element_sources` 建立图元到原数据的联系。每项写 `element_id` 及 `cells`，其中每项为 `{"table":"results","row":2,"column":"Mean"}`。也可写 `sources` 作为论文证据定位。运行读回对应表格值，检查本次写入的 SVG 除指定字段外的 XML 和几何是否一致。需移动对象、更新数据编码、调整复杂原生 Office 图表或使用特殊字体功能的任务，使用合适的原生工具完成实际修改和预览，保留所需的来源字段。

### 产物和复查

- `figure.svg` 保留文本、矢量图形和分组 ID。`figure.pdf`、`figure.png` 为真实预览。
- `source-map.json` 提供 `mark_to_source` 和 `source_to_marks`，保存源文件摘要、原始行列、工作表单元格、数值、映射、缺失处理和文献定位。用 SVG 搜索条目 ID，可从一个图元查到一个或多个源单元格。
- `export-checks.json` 记录解析后的物理尺寸、PNG 像素与 DPI、PDF 嵌入字体、SVG 文本和映射对象、色彩模式及实际文件摘要。`plot-plan.json` 或 `edit-plan.json` 记录此次配置。
- `result.json` 保留原始 `case_id`、任务合同字段、产物、来源、变更和状态。若合同含特殊结构，在工作区 `fields.json` 按原名写入实值后调用 `finalize`。资产路径以实际输出目录为准。

首次使用前可运行随附的合成样例。工作目录为此 Skill 根目录。

```sh
mkdir -p demo-work
cp examples/plan.json demo-work/plan.json
python -B scripts/chart.py build --input examples --work demo-work --out demo-output
```

示例结果摘要为 `{"case_id":"synthetic-demo","status":"success","editable_source":"figure.svg","previews":["figure.pdf","figure.png"]}`。例如 ID `response-s1-m1` 对应 `measurements.csv` 第 2 行的 `Mean` 单元格，源值为 `2.4`。该数据为合成样例。
