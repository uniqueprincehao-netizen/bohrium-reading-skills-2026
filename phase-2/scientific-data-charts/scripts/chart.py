"""Draw source-bound scientific charts and produce editable SVG, PDF and PNG."""
import copy
import math
import re
import shutil
import warnings
from xml.etree import ElementTree as ET

import matplotlib as mpl
mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.lines import Line2D
from matplotlib.patches import Patch, Rectangle
from matplotlib.text import Text
from PIL import Image

from core import complete, evidence, run, save
from table import SourceTable, matches, number, sha

COLORS = ("#0072B2", "#D55E00", "#009E73", "#CC79A7", "#5A3E00", "#4B4B4B")
MARKERS = ("o", "s", "^", "D", "v", "P")
HATCHES = ("", "//", "\\", "xx", "..", "++")
LINE_STYLES = ("-", "--", "-.", ":")
SVG = "{http://www.w3.org/2000/svg}"
PRESENTATION_FIELDS = {
    "title", "font_family", "font_pt", "axis_pt", "line_pt", "colors", "background",
    "dpi", "width_mm", "height_mm", "legend_loc", "x_rotation", "x_label", "y_label",
    "marker_pt", "grid", "columns", "show_values", "panel_label", "legend",
}
MISSING = (None, "")


def stage_plan(original):
    plan = copy.deepcopy(original)
    changes = []
    panels = {panel["id"]: panel for panel in plan["panels"]}
    for edit in plan.get("style_edits", []):
        target = edit["target"]
        config = plan.setdefault("style", {}) if target == "figure" else panels[target]
        key = edit["field"]
        if key not in PRESENTATION_FIELDS:
            raise ValueError(f"{key} requires a source-backed data/encoding update")
        old = config.get(key, plan.get("style", {}).get(key))
        config[key] = edit["value"]
        changes.append({"target": target, "field": key, "before": old,
                        "after": edit["value"], "reason": edit["reason"]})
    return plan, changes


def xy_rows(panel, table, series, omissions):
    filters = set(panel.get("where", {})) | set(series.get("where", {}))
    if filters - table.columns.keys():
        raise ValueError(f"Unknown filter fields in {table.name}: {sorted(filters - table.columns.keys())}")
    selected = []
    for row_id, values in table.rows:
        if not matches(values, panel.get("where", {})) or not matches(values, series.get("where", {})):
            continue
        fields = ("x", "y", "error", "error_low", "error_high", "n")
        refs = {key: table.reference(row_id, values, series.get(key, panel.get(key)))
                for key in fields if series.get(key, panel.get(key)) is not None}
        if "x" not in refs or "y" not in refs:
            raise ValueError("Supply an explicit x and y column")
        for field in sorted(filters):
            refs[f"filter:{field}"] = table.reference(row_id, values, field)
        x_raw, y_raw = refs["x"]["value"], refs["y"]["value"]
        if x_raw in MISSING:
            omissions.append({"panel": panel["id"], "series": series["label"], "reason": "missing_x", "refs": refs})
            continue
        x = number(refs["x"]) if panel["type"] in ("line", "scatter") and not panel.get("categorical_x") else str(x_raw)
        if y_raw in MISSING or y_raw in panel.get("missing_tokens", []):
            omissions.append({"panel": panel["id"], "series": series["label"], "reason": "missing_y", "refs": refs})
            selected.append({"x": x, "y": None, "refs": refs})
            continue
        y = number(refs["y"])
        error = None
        if "error" in refs:
            if "error_low" in refs or "error_high" in refs:
                raise ValueError("Choose symmetric errors or lower/upper columns")
            if refs["error"]["value"] in MISSING:
                omissions.append({"panel": panel["id"], "series": series["label"], "reason": "missing_error", "refs": refs})
            else:
                extent = number(refs["error"])
                error = [extent, extent]
        if "error_low" in refs or "error_high" in refs:
            if "error_low" not in refs or "error_high" not in refs:
                raise ValueError("Asymmetric errors need both a lower and upper column")
            if refs["error_low"]["value"] in MISSING or refs["error_high"]["value"] in MISSING:
                omissions.append({"panel": panel["id"], "series": series["label"], "reason": "missing_error_bound", "refs": refs})
            else:
                low, high = number(refs["error_low"]), number(refs["error_high"])
                error = [y - low, high - y]
        if error and (min(error) < 0 or not all(math.isfinite(e) for e in error)):
            raise ValueError(f"Invalid errors in {table.name} row {row_id}")
        if error and not panel.get("error_kind"):
            raise ValueError(f"Provide verified error_kind for panel {panel['id']}")
        selected.append({"x": x, "y": y, "error": error, "refs": refs})
    if not any(entry["y"] is not None for entry in selected):
        raise ValueError(f"No finite y values for {panel['id']} / {series['label']}")
    return selected


def register(artist, mapping, ident, panel, series, kind, items):
    artist.set_gid(ident)
    mapping[ident] = {"panel": panel["id"], "series": series, "element": kind, "data": items}


def draw_xy(ax, panel, table, style, mapping, omissions):
    kind = panel["type"]
    series_specs = panel.get("series", [{"label": panel.get("y_label", panel.get("y", ""))}])
    if not series_specs or len({spec["label"] for spec in series_specs}) != len(series_specs):
        raise ValueError(f"Provide distinct labels for {panel['id']} series")
    datasets = [xy_rows(panel, table, series, omissions) for series in series_specs]
    categorical = kind in ("bar", "box") or panel.get("categorical_x")
    categories = list(dict.fromkeys(entry["x"] for rows in datasets for entry in rows))
    if categorical and "x_order" in panel:
        configured_order = list(map(str, panel["x_order"]))
        if len(set(configured_order)) != len(configured_order) or not set(categories) <= set(configured_order):
            raise ValueError("x_order must include every selected category exactly once")
        categories = configured_order
    x_pos = {category: idx for idx, category in enumerate(categories)}
    if categorical:
        ax.set_xticks(range(len(categories)), [str(item) for item in categories])
    labels, handles = [], []
    marker_size = style.get("marker_pt", 4)
    for i, (series, rows) in enumerate(zip(series_specs, datasets), 1):
        label = series["label"]
        prefix = f"{panel['id']}-s{i}"
        color = style["colors"][(i - 1) % len(style["colors"])]
        marker = MARKERS[(i - 1) % len(MARKERS)]
        line_style = LINE_STYLES[(i - 1) % len(LINE_STYLES)]
        hatch = HATCHES[(i - 1) % len(HATCHES)]
        group_width = 0.80 / len(datasets)
        displacement = (i - (len(datasets) + 1) / 2) * group_width
        points = [(x_pos[item["x"]] if categorical else item["x"], item) for item in rows]
        if kind in ("bar", "line") and len({x for x, item in points}) != len(points):
            raise ValueError(f"Duplicate x for {panel['id']} / {label}; supply a valid grouping or summary")
        if kind in ("bar", "box") and panel.get("yscale", "linear") != "linear":
            raise ValueError(f"{kind} requires linear y in this helper")
        if kind == "line":
            ordered = sorted(points, key=lambda pair: pair[0])
            line, = ax.plot([x for x, item in ordered],
                            [item["y"] if item["y"] is not None else float("nan") for x, item in ordered],
                            color=color, linestyle=line_style, zorder=2)
            register(line, mapping, prefix + "-line", panel, label, "line", [item for x, item in ordered])
        if kind == "box":
            if any(entry.get("error") for _, entry in points):
                raise ValueError("Use individual observations for box plots")
            for index, position in enumerate(sorted({x for x, item in points})):
                values = [item for x, item in points if x == position and item["y"] is not None]
                if not values:
                    continue
                ident = f"{prefix}-box{index + 1}"
                box = ax.boxplot([item["y"] for item in values], positions=[position + displacement],
                                 widths=group_width * .9, manage_ticks=False, patch_artist=True,
                                 boxprops={"facecolor": color, "edgecolor": "#222222", "hatch": hatch},
                                 medianprops={"color": "#262626"},
                                 whis=1.5)
                for component, artists in box.items():
                    for index, artist in enumerate(artists, 1):
                        register(artist, mapping, f"{ident}-{component}-{index}", panel,
                                 label, component, values)
        else:
            for j, (position, item) in enumerate(points, 1):
                if item["y"] is None:
                    continue
                y = item["y"]
                ident = f"{prefix}-m{j}"
                if kind == "bar":
                    position += displacement
                    artist = ax.bar(position, y, group_width * .9, color=color,
                                    edgecolor="#222222", linewidth=.45, hatch=hatch, zorder=2)[0]
                else:
                    artist, = ax.plot(position, y, color=color, marker=marker, markersize=marker_size,
                                      linestyle="none", zorder=3)
                register(artist, mapping, ident, panel, label, kind, [item])
                if item["error"]:
                    _, caplines, range_lines = ax.errorbar(position, y, yerr=[[item["error"][0]], [item["error"][1]]],
                                                          fmt="none", ecolor="#262626", capsize=2, zorder=4)
                    for index, error_artist in enumerate([*range_lines, *caplines], 1):
                        register(error_artist, mapping, f"{ident}-err{index}", panel, label, panel["error_kind"], [item])
                if style.get("show_values"):
                    upper = item["error"][1] if item["error"] else 0
                    value_label = ax.annotate(f"{y:g}", (position, y + upper), xytext=(0, 3),
                                              textcoords="offset points", ha="center", va="bottom", fontsize="small")
                    register(value_label, mapping, f"{ident}-value", panel, label, "value_label", [item])
        labels.append(label)
        handles.append(Patch(facecolor=color, edgecolor="#222222", hatch=hatch) if kind in ("bar", "box")
                       else Line2D([], [], color=color, marker=marker, markersize=marker_size,
                                   linestyle=line_style if kind == "line" else "none"))
    if kind == "bar":
        ax.axhline(0, color="#555555", linewidth=.55, zorder=1)
        ax.margins(y=.14 if style.get("show_values") else .12)
    if style.get("legend", len(labels) > 1):
        ax.legend(handles, labels, loc=style.get("legend_loc", "best"), frameon=False)
    return datasets


def draw_heatmap(ax, panel, table, mapping, omissions):
    rows = []
    for row, values in table.rows:
        if not matches(values, panel.get("where", {})):
            continue
        refs = {key: table.reference(row, values, panel[key]) for key in ("x", "y", "value")}
        x, y = (refs[key]["value"] for key in ("x", "y"))
        if x in MISSING or y in MISSING:
            raise ValueError(f"Missing heatmap category in row {row}")
        raw = refs["value"]["value"]
        value = None if raw in MISSING or raw in panel.get("missing_tokens", []) else number(refs["value"])
        if value is None:
            omissions.append({"panel": panel["id"], "reason": "missing_value", "refs": refs})
        rows.append((str(x), str(y), value, refs))
    finite = [value for x, y, value, refs in rows if value is not None]
    if not finite:
        raise ValueError(f"No finite heatmap cells for panel {panel['id']}")
    occupied = {(x, y) for x, y, value, refs in rows}
    if len(occupied) != len(rows):
        raise ValueError(f"Duplicate heatmap cell for panel {panel['id']}")
    x_order = list(dict.fromkeys(x for x, y, value, refs in rows))
    y_order = list(dict.fromkeys(y for x, y, value, refs in rows))
    low, high = min(finite), max(finite)
    defaults = [low, high] if low != high else [low - max(abs(low) * .01, .01), high + max(abs(high) * .01, .01)]
    limits = panel.get("color_limits", defaults)
    if limits[0] > min(finite) or limits[1] < max(finite) or limits[1] <= limits[0]:
        raise ValueError("Heatmap color_limits must be ordered and cover the data")
    center = panel.get("color_center")
    if center is not None and not limits[0] < center < limits[1]:
        raise ValueError("Heatmap color_center must lie within color_limits")
    norm = mpl.colors.Normalize(*limits) if center is None else mpl.colors.TwoSlopeNorm(center, *limits)
    cmap = mpl.colormaps[panel.get("cmap", "viridis" if center is None else "RdBu_r")]
    for j, y in enumerate(y_order):
        for i, x in enumerate(x_order):
            if (x, y) not in occupied:
                ax.add_patch(Rectangle((i - .5, j - .5), 1, 1, facecolor="#EEEEEE", hatch="//"))
    for i, (x, y, value, refs) in enumerate(rows, 1):
        pos = (x_order.index(x) - .5, y_order.index(y) - .5)
        color = "#EEEEEE" if value is None else cmap(norm(value))
        patch = Rectangle(pos, 1, 1, facecolor=color, edgecolor="white", linewidth=.6,
                          hatch="//" if value is None else None)
        ax.add_patch(patch)
        register(patch, mapping, f"{panel['id']}-cell{i}", panel, panel["color_label"],
                 "heatmap_cell", [{"x": x, "y": y, "value": value, "refs": refs}])
    ax.set_xticks(range(len(x_order)), x_order)
    ax.set_yticks(range(len(y_order)), y_order)
    ax.set_xlim(-.5, len(x_order) - .5)
    ax.set_ylim(len(y_order) - .5, -.5)
    colorbar = ax.figure.colorbar(mpl.cm.ScalarMappable(norm=norm, cmap=cmap), ax=ax, label=panel["color_label"])
    if colorbar.solids is not None:
        colorbar.solids.set_rasterized(False)
    if any(value is None for x, y, value, ref in rows) or len(rows) != len(x_order) * len(y_order):
        ax.legend(handles=[Patch(facecolor="#EEEEEE", hatch="//", label=panel.get("missing_label", "Missing"))],
                  loc="upper center", bbox_to_anchor=(.5, -0.25), frameon=False)


def glyph_fonts(figure, requested):
    chars = {ord(char) for element in figure.findobj(Text)
             for char in element.get_text() if ord(char) >= 32 and char.isprintable()}
    candidates = [requested, "DejaVu Sans", "Arial", "Noto Sans CJK SC", "Microsoft YaHei",
                  "Source Han Sans SC", "SimHei", "WenQuanYi Zen Hei"]
    installed = []
    for family in dict.fromkeys(filter(None, candidates)):
        try:
            path = font_manager.findfont(family, fallback_to_default=False)
        except ValueError:
            continue
        supported = chars.intersection(font_manager.get_font(path).get_charmap())
        if supported or not installed:
            installed.append(family)
            chars -= supported
        if not chars:
            return installed, []
    return installed, [chr(char) for char in sorted(chars)]


def render(plot_plan, tables, root, out):
    plot_style = {"width_mm": 140, "height_mm": 90, "dpi": 300, "font_pt": 9, "axis_pt": 8,
                  "line_pt": 1.1, "colors": list(COLORS), "background": "white", **plot_plan.get("style", {})}
    panels = plot_plan["panels"]
    if not panels or len({p["id"] for p in panels}) != len(panels):
        raise ValueError("Provide at least one panel with a unique ID")
    cols = min(len(panels), int(plot_style.get("columns", 1)))
    if cols < 1 or min(plot_style[k] for k in ("width_mm", "height_mm", "dpi")) <= 0:
        raise ValueError("Physical dimensions, dpi and columns must be positive")
    mapping, omissions, issues = {}, [], []
    with mpl.rc_context({"font.size": plot_style["font_pt"], "axes.labelsize": plot_style["font_pt"],
                         "axes.titlesize": plot_style["font_pt"], "xtick.labelsize": plot_style["axis_pt"],
                         "ytick.labelsize": plot_style["axis_pt"], "lines.linewidth": plot_style["line_pt"],
                         "axes.spines.top": False, "axes.spines.right": False,
                         "svg.fonttype": "none", "svg.hashsalt": "scientific-data-charts",
                         "pdf.fonttype": 42, "axes.unicode_minus": True, "text.usetex": False}):
        fig, axs = plt.subplots(math.ceil(len(panels) / cols), cols, squeeze=False, layout="constrained",
                                figsize=(plot_style["width_mm"]/25.4, plot_style["height_mm"]/25.4),
                                facecolor=plot_style["background"])
        try:
            if plot_style.get("title"):
                fig.suptitle(plot_style["title"])
            for panel, ax in zip(panels, axs.flat):
                if not re.fullmatch(r"[A-Za-z][\w.-]*", panel["id"], flags=re.ASCII):
                    raise ValueError(f"Illegal panel SVG ID: {panel['id']}")
                ax.set_gid(panel["id"])
                table = tables[panel["table"]]
                panel_style = {**plot_style, **panel}
                for field in panel.get("where", {}):
                    if field not in table.columns:
                        raise ValueError(f"Unknown filter field {field} in {table.name}")
                if panel["type"] == "heatmap":
                    draw_heatmap(ax, panel, table, mapping, omissions)
                elif panel["type"] in ("bar", "box", "line", "scatter"):
                    rows = draw_xy(ax, panel, table, panel_style, mapping, omissions)
                    for axis in ("x", "y"):
                        scale = panel.get(f"{axis}scale", "linear")
                        if scale not in ("linear", "log"):
                            raise ValueError(f"Unsupported {axis}scale {scale}")
                        if scale == "log":
                            values = [entry[axis] for points in rows for entry in points if entry["y"] is not None]
                            if axis == "y":
                                values += [entry["y"] - entry["error"][0] for points in rows for entry in points
                                           if entry.get("error")]
                            if any(not isinstance(value, (int, float)) or value <= 0 for value in values):
                                raise ValueError(f"Log {axis} scale would hide data in {panel['id']}")
                        if scale != "linear":
                            getattr(ax, f"set_{axis}scale")(scale)
                        limits = panel.get(f"{axis}_limits")
                        if limits is not None:
                            if limits[0] >= limits[1] or (scale == "log" and limits[0] <= 0):
                                raise ValueError(f"Invalid {axis} limits in {panel['id']}")
                            data_limits = getattr(ax.dataLim, f"interval{axis}")
                            if limits[0] > data_limits[0] or limits[1] < data_limits[1]:
                                issues.append({"panel": panel["id"], "kind": "axis_limits_crop_marks", "axis": axis})
                            getattr(ax, f"set_{axis}lim")(*limits)
                else:
                    raise ValueError(f"Unsupported chart type {panel['type']}")
                ax.set(xlabel=panel_style.get("x_label", ""), ylabel=panel_style.get("y_label", ""))
                if not ax.get_xlabel() or not ax.get_ylabel():
                    issues.append({"panel": panel["id"], "kind": "missing_axis_label"})
                if panel_style.get("x_rotation"):
                    ax.tick_params(axis="x", labelrotation=panel_style["x_rotation"])
                if panel_style.get("grid", panel["type"] != "heatmap"):
                    ax.grid(axis="y", linewidth=.45, color="#DDDDDD")
                    ax.set_axisbelow(True)
                heading = "   ".join(filter(None, (panel.get("panel_label"), panel.get("title"))))
                subtitle = ""
                if panel.get("error_kind"):
                    subtitle = panel.get("error_label", f"Error bars: {panel['error_kind']}")
                if heading or subtitle:
                    ax.set_title("\n".join(filter(None, (heading, subtitle))), loc="left")
                for note in panel.get("annotations", []):
                    original = evidence(note["sources"], root)
                    note_artist = ax.annotate(note["label"], note["xy"], xytext=note.get("offset_pt", [0, 6]),
                                              textcoords="offset points", ha="center", va="bottom")
                    ident = f"{panel['id']}-{note['id']}"
                    note_artist.set_gid(ident)
                    mapping[ident] = {"panel": panel["id"], "element": "source_annotation", "data": [], "sources": original}
            for ax in list(axs.flat)[len(panels):]:
                ax.remove()
            fonts, uncovered = glyph_fonts(fig, plot_style.get("font_family"))
            if uncovered:
                issues.append({"kind": "missing_glyphs", "characters": uncovered})
            if plot_style.get("font_family") and plot_style["font_family"] not in fonts:
                issues.append({"kind": "requested_font_unavailable", "chosen": fonts})
            for element in fig.findobj(Text):
                element.set_fontfamily(fonts)
            with warnings.catch_warnings(record=True) as captures:
                warnings.simplefilter("always")
                fig.canvas.draw()
                metadata = {"Creator": "scientific-data-charts", "Date": None}
                fig.savefig(out / "figure.svg", metadata=metadata)
                pdfmeta = {"Creator": "scientific-data-charts", "CreationDate": None, "ModDate": None}
                fig.savefig(out / "figure.pdf", metadata=pdfmeta)
                fig.savefig(out / "figure.png", dpi=plot_style["dpi"])
            for message in sorted({str(item.message) for item in captures
                                   if "Glyph" in str(item.message) or "constrained_layout" in str(item.message)}):
                issues.append({"kind": "render_warning", "message": message})
        finally:
            plt.close(fig)
    return mapping, omissions, issues, fonts, plot_style


def source_index(mapping):
    index = {}
    for ident, record in mapping.items():
        for source in record.get("sources", []):
            index.setdefault(f"{source['file']}:{source['locator']}", []).append(ident)
        for entry in record["data"]:
            for ref in entry["refs"].values():
                # Include the extracted table key and the original display locator.
                location = f"{ref['file']}:{ref.get('sheet') or ''}:{ref['row']}:{ref['column']}"
                identifiers = index.setdefault(location, [])
                if ident not in identifiers:
                    identifiers.append(ident)
                if "original" in ref:
                    source = ref["original"]
                    key = f"{source['file']}:{source['locator']}"
                    identifiers = index.setdefault(key, [])
                    if ident not in identifiers:
                        identifiers.append(ident)
    return index


def inspect_exports(out, mapping, fonts, style):
    svg = ET.parse(out / "figure.svg").getroot()
    counts = {}
    for element in svg.iter():
        if "id" in element.attrib:
            ident = element.attrib["id"]
            counts[ident] = counts.get(ident, 0) + 1
    expected = set(mapping)
    missing = sorted(expected - set(counts))
    duplicates = sorted(ident for ident, count in counts.items() if count > 1)
    issues = []
    if missing or duplicates:
        issues.append({"kind": "svg_id_mismatch", "missing": missing, "duplicates": duplicates})
    texts, rasters = len(svg.findall(f".//{SVG}text")), len(svg.findall(f".//{SVG}image"))
    if not texts:
        issues.append({"kind": "no_editable_svg_text"})
    checks = {"svg": {"editable_text_count": texts, "embedded_raster_count": rasters, "view_box": svg.get("viewBox"),
                      "mapped_marks_present": len(expected) - len(missing), "fonts_requested_for_render": fonts}}
    with Image.open(out / "figure.png") as image:
        image.load()
        checks["png"] = {"width_px": image.width, "height_px": image.height, "mode": image.mode,
                         "alpha_range": image.getchannel("A").getextrema() if "A" in image.mode else None,
                         "dpi": image.info.get("dpi"), "icc_profile": bool(image.info.get("icc_profile"))}
        expected_px = [style[f"{dimension}_mm"] / 25.4 * style["dpi"] for dimension in ("width", "height")]
        if any(abs(got - want) > 1 for got, want in zip((image.width, image.height), expected_px)):
            issues.append({"kind": "png_dimensions_mismatch", "expected_px": expected_px})
    try:
        import fitz
        with fitz.open(out / "figure.pdf") as pdf:
            page = pdf[0]
            fonts_pdf = [{"name": font[3], "type": font[2], "embedded": bool(pdf.extract_font(font[0])[-1])}
                         for font in page.get_fonts()]
            dims = [page.rect.width * 25.4/72, page.rect.height * 25.4/72]
            checks["pdf"] = {"pages": len(pdf), "size_mm": dims,
                             "fonts": fonts_pdf, "embedded_raster_count": len(page.get_images()),
                             "extractable_text": bool(page.get_text().strip())}
        if any(abs(point - style[f"{key}_mm"]) > .1 for point, key in zip(dims, ("width", "height"))):
            issues.append({"kind": "pdf_dimensions_mismatch"})
    except (ImportError, OSError, RuntimeError, ValueError) as error:
        issues.append({"kind": "pdf_metadata_unavailable", "detail": str(error)})
    for extension, details in checks.items():
        details["sha256"] = sha(out / f"figure.{extension}")
    return checks, issues


def build(plan, root, work, out):
    if plan.get("mode") == "edit_svg":
        from edit_svg import build as edit_existing
        return edit_existing(plan, root, work, out)
    effective, changes = stage_plan(plan)
    tables = {key: SourceTable(spec, root, work) for key, spec in effective["tables"].items()}
    mapping, omissions, issues, fonts, style = render(effective, tables, root, out)
    sources = evidence(plan.get("sources", []), root) if plan.get("sources") else []
    checks, export_issues = inspect_exports(out, mapping, fonts, style)
    table_sources = [table.descriptor() for table in tables.values()]
    for table in table_sources:
        table["locator"] = f"{table['data_rows']} data rows. See source-map.json for element-level anchors."
    source_map = {"mark_to_source": mapping, "source_to_marks": source_index(mapping), "omissions": omissions,
                  "source_files": table_sources, "task_sources": sources}
    if changes:
        before = work / "before"
        before.mkdir(parents=True, exist_ok=True)
        initial, _, _, _, _ = render(plan, tables, root, before)
        if initial != mapping:
            issues.append({"kind": "presentation_edit_changed_data_binding"})
        else:
            for change in changes:
                change["mapping_preserved"] = True
    save(out / "source-map.json", source_map)
    save(out / "plot-plan.json", effective)
    save(out / "export-checks.json", checks)
    referenced = {path for table in tables.values() for path in (table.path, table.anchor_path)
                  if path is not None and path.is_relative_to(work)}
    evidence_files = []
    for path in sorted(referenced):
        relative = path.relative_to(work)
        target = out / "replay" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        evidence_files.append(f"replay/{relative.as_posix()}")
    return complete(out, "figure.svg", ["figure.pdf", "figure.png"], sources + table_sources,
                    changes, [*issues, *export_issues, *plan.get("uncertainty", [])],
                    extra_files=["source-map.json", "plot-plan.json", "export-checks.json", *evidence_files],
                    source_mapping=mapping, source_mapping_file="source-map.json", export_checks=checks,
                    missing_observations=omissions, review=plan.get("review", {}))


if __name__ == "__main__":
    run(build)
