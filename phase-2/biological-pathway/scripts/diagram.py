"""Draw or edit an evidence-anchored scientific diagram."""
import csv
import math
import re
from xml.etree import ElementTree as ET

from core import complete, evidence, local, run, save

SVG = "{http://www.w3.org/2000/svg}"
ET.register_namespace("", SVG[1:-1])
ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
INK = "#213648"
COLORS = ("#e6f3fa", "#e8f5ed", "#fff0d6", "#f3eafa", "#f4f5f7")
RELATIONS = {
    "flow": ("arrow", False), "activation": ("arrow", False),
    "inhibition": ("bar", False), "transport": ("arrow", False),
    "association": (None, False), "hypothesis": ("arrow", True),
    "assembly": (None, False), "material": ("arrow", False),
    "signal": ("arrow", True), "energy": ("arrow", False),
    "modification": ("arrow", False), "binding": (None, False),
    "localization": ("arrow", True),
}

def svg_element(parent, tag, text=None, **attrs):
    element = ET.SubElement(parent, SVG + tag, {k.replace("_", "-"): str(v) for k, v in attrs.items()})
    element.text = text
    return element

def label(parent, x, y, value, size=22, center=False, weight=400):
    lines = str(value).splitlines()
    for index, line in enumerate(lines):
        svg_element(parent, "text", line, x=x, y=y + index * size * 1.24,
                    fill=INK, font_size=size, text_anchor="middle" if center else "start",
                    font_weight=weight)

def box(node):
    return tuple(float(node[k]) for k in ("x", "y", "w", "h"))

def intersects(a, b):
    x, y, w, h = a
    ex, ey, ew, eh = b
    return x < ex + ew and ex < x + w and y < ey + eh and ey < y + h

def center(rect):
    x, y, w, h = rect
    return x + w/2, y + h/2

def border(rect, goal):
    x, y = center(rect)
    dx, dy = goal[0] - x, goal[1] - y
    _, _, w, h = rect
    ratio = max(abs(dx) / (w/2), abs(dy) / (h/2))
    if ratio == 0:
        raise ValueError("An edge needs separated endpoints or explicit waypoints")
    return x + dx / ratio, y + dy / ratio

def connector(parent, points, marker, dashed, name=None, color=INK):
    group = svg_element(parent, "g", **({"id":name} if name else {}))
    attrs = {"stroke_dasharray":"6 5"} if dashed else {}
    svg_element(group, "polyline", fill="none", stroke=color, stroke_width=2.1,
                points=" ".join(f"{x:.2f},{y:.2f}" for x,y in points), **attrs)
    if marker is None:
        return
    tx, ty = points[-1]
    px, py = next((p for p in reversed(points[:-1]) if p != points[-1]), points[-1])
    length = math.hypot(tx-px,ty-py)
    if length < 1e-6:
        raise ValueError(f"Relationship has zero length: {name}")
    ux, uy = (tx-px)/length, (ty-py)/length
    side_a = (-uy*5,ux*5)
    side_b = (uy*5,-ux*5)
    if marker == "bar":
        tx, ty = tx-ux*3, ty-uy*3
        svg_element(group,"line",x1=tx+side_a[0],y1=ty+side_a[1],
                    x2=tx+side_b[0],y2=ty+side_b[1],stroke=color,stroke_width=2.5)
    else:
        bx,by = tx-ux*11,ty-uy*11
        coords = ((tx,ty),(bx+side_a[0],by+side_a[1]),(bx+side_b[0],by+side_b[1]))
        svg_element(group,"polygon",fill=color,points=" ".join(f"{x:.2f},{y:.2f}" for x,y in coords))

def rectangle(parent, rect, color, stroke, radius=10):
    x, y, w, h = rect
    return svg_element(parent, "rect", x=x, y=y, width=w, height=h, rx=radius,
                       fill=color, stroke=stroke, stroke_width=1.5)

def edit_tree(path, patches, source_by_id, changes):
    raw = path.read_bytes()
    if re.search(br"<!DOCTYPE|<!ENTITY", raw, re.I):
        raise ValueError("DTD and entity declarations are unsupported for imported SVG")
    tree = ET.fromstring(raw)
    if tree.tag != SVG + "svg":
        raise ValueError("Starting figure must be an SVG document")
    tags = {el.get("id"): el for el in tree.iter() if el.get("id")}
    ids = [el.get("id") for el in tree.iter() if el.get("id")]
    if len(tags) != len(ids):
        raise ValueError("Resolve duplicate SVG IDs before editing")
    for patch in patches:
        name = patch["id"]
        if name not in tags or name not in source_by_id:
            raise ValueError(f"Edit target needs a unique existing ID and an evidence anchor: {name}")
        entry = tags[name]
        replacement = patch["value"]
        if patch["op"] == "text":
            if entry.tag not in (SVG + "text", SVG + "tspan") or len(entry):
                raise ValueError("Target leaf text or tspan by ID to preserve SVG structure")
            before = entry.text or ""
            entry.text = str(replacement)
        elif patch["op"] == "attribute":
            attr = patch["name"]
            if attr not in {"x","y","x1","x2","y1","y2","width","height","d","points",
                            "transform","fill","stroke","stroke-width","stroke-dasharray",
                            "marker-end","marker-start","font-size","display","opacity"}:
                raise ValueError(f"Unsupported edit attribute: {attr}")
            before = entry.get(attr)
            entry.set(attr, str(replacement))
        else:
            raise ValueError(f"Unsupported edit operation: {patch['op']}")
        changes.append({"id":name, "operation":patch["op"], "attribute":patch.get("name"),
                        "before":before, "after":str(replacement), "source":source_by_id[name]})
    return tree

def physical_size(tree):
    css_units = {"":.75,"px":.75,"pt":1,"pc":12,"in":72,"cm":72/2.54,"mm":72/25.4}
    box = [float(x) for x in re.split(r"[ ,]+",tree.get("viewBox","").strip()) if x]
    result = []
    for index, key in enumerate(("width","height")):
        value = tree.get(key,"")
        match = re.fullmatch(r"([0-9.]+)\s*([a-z]*)",value.strip(),re.I)
        if match and match[2].lower() in css_units:
            result.append(float(match[1])*css_units[match[2].lower()])
        elif len(box)==4 and (not value or value.endswith("%")):
            result.append(box[index+2]*.75)
        else:
            raise ValueError(f"Resolve the SVG {key} to an explicit size")
    if not all(math.isfinite(value) and 0 < value <= 4500 for value in result):
        raise ValueError("SVG export dimensions are outside the supported range")
    return result

def chromium_path():
    import shutil
    from pathlib import Path
    candidates = ("chromium","chromium-browser","google-chrome","msedge",
                  "C:/Program Files/Google/Chrome/Application/chrome.exe",
                  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
    return next((shutil.which(name) or name for name in candidates
                 if shutil.which(name) or Path(name).is_file()), None)

def render_in_browser(binary, tree, target, width, height):
    import subprocess
    from pathlib import Path
    from tempfile import TemporaryDirectory
    with TemporaryDirectory(prefix="schematic-render-") as tmp:
        directory=Path(tmp)
        html=directory/"figure.html"
        css=(f"@page{{size:{width}pt {height}pt;margin:0}}"
             f"html,body{{padding:0;margin:0;background:white}}"
             f"body>svg{{display:block;width:{width}pt;height:{height}pt}}")
        html.write_text('<!doctype html><meta charset="utf-8"><style>'+css+'</style>'+
                        ET.tostring(tree,encoding="unicode"),encoding="utf-8")
        subprocess.run([binary,"--headless=new","--disable-gpu","--disable-background-networking",
                        "--no-first-run","--no-default-browser-check","--no-pdf-header-footer",
                        "--user-data-dir="+str(directory/"profile"),"--print-to-pdf="+str(target),
                        html.as_uri()],check=True,capture_output=True,timeout=35)

def render_svg(path, out, dpi):
    """Render the same vector master, using CSS units and the target physical page."""
    import shutil
    import subprocess
    import fitz
    from tempfile import TemporaryDirectory
    from pathlib import Path
    tree = ET.parse(path).getroot()
    width,height = physical_size(tree)
    pdf = out / "figure.pdf"
    png = out / "figure.png"
    with TemporaryDirectory(prefix="schematic-pdf-") as temp:
        raw = Path(temp)/"render.pdf"
        renderer = None
        browser = chromium_path()
        if shutil.which("inkscape"):
            subprocess.run(["inkscape", str(path), "--export-filename=" + str(raw)], check=True, timeout=90)
            renderer = "Inkscape"
        elif shutil.which("rsvg-convert"):
            with raw.open("wb") as stream:
                subprocess.run(["rsvg-convert", "-f", "pdf", str(path)], stdout=stream, check=True, timeout=90)
            renderer = "librsvg"
        elif browser:
            try:
                render_in_browser(browser,tree,raw,width,height)
                if raw.is_file() and raw.stat().st_size:
                    renderer = "Chromium"
            except (OSError, subprocess.SubprocessError):
                pass
        if renderer is None:
            try:
                import cairosvg
            except ImportError:
                with fitz.open(path) as svg:
                    raw.write_bytes(svg.convert_to_pdf())
                renderer = "MuPDF"
            else:
                cairosvg.svg2pdf(url=str(path), write_to=str(raw))
                renderer = "CairoSVG"
        with fitz.open(raw) as document:
            if len(document) != 1:
                raise ValueError("Figure export must contain one PDF page")
            source=document[0]
            if renderer=="Chromium":
                crop=fitz.Rect(0,0,min(source.rect.width,width),min(source.rect.height,height))
            else:
                crop=source.rect
            with fitz.open() as normalized:
                page=normalized.new_page(width=width,height=height)
                page.show_pdf_page(page.rect,document,0,clip=crop,keep_proportion=False)
                normalized.save(pdf,garbage=3,deflate=True)
    with fitz.open(pdf) as document:
        page = document[0]
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        pix.save(png)
        fonts = sorted({font[3].split("+")[-1] for font in page.get_fonts()})
        return {"renderer":renderer, "dpi":dpi, "pixels":[pix.width,pix.height],
                "pdf_points":[round(page.rect.width,2),round(page.rect.height,2)],
                "png_colorspace":pix.colorspace.name, "pdf_fonts":fonts,
                "preview_text":page.get_text().strip()}

def inspect_tree(tree):
    """Allow embedded image data and internal fragments in rendered SVG."""
    for entry in tree.iter():
        tag = entry.tag if isinstance(entry.tag, str) else ""
        if tag.rsplit("}",1)[-1] in {"script", "foreignObject"}:
            raise ValueError("Convert embedded script/HTML to static SVG before rendering")
        styles = [str(v) for v in entry.attrib.values()]
        if tag == SVG + "style":
            styles.append(entry.text or "")
        for key, val in entry.attrib.items():
            if key.startswith("on"):
                raise ValueError("Remove SVG event handlers")
            if key.rsplit("}",1)[-1] in {"href","src"} and not val.startswith(("#","data:image/png;","data:image/jpeg;","data:image/webp;")):
                raise ValueError("Use local SVG fragments or embedded raster images")
        if any(re.search(r"@import|url\(\s*['\"]?(?!['\"#])", v, re.I) for v in styles):
            raise ValueError("Use inline styles and local SVG fragment references")

def measurement_panels(plan, root):
    """Read chart values and evidence from the cited source table."""
    panels = []
    for panel in plan.get("measurements", []):
        path = local(root, panel["file"])
        with path.open(encoding="utf-8-sig", newline="") as stream:
            table = list(csv.DictReader(stream,delimiter="\t" if path.suffix.lower()==".tsv" else ","))
        records = []
        for category in panel["categories"]:
            matches = [(index,row) for index,row in enumerate(table,1)
                       if row[panel["category_column"]] == category]
            if len(matches) != 1:
                raise ValueError(f"Expected one data row for {category!r} in {panel['file']}")
            index,row = matches[0]
            value = float(row[panel["value_column"]])
            if not math.isfinite(value) or value < 0:
                raise ValueError("This bar panel requires nonnegative finite measurement values")
            records.append({"category":category,"value":value,"file":panel["file"],"data_row":index,
                            "csv_line":index+1,"column":panel["value_column"],"unit":panel["unit"]})
        if not records or not max(r["value"] for r in records) > 0:
            raise ValueError("Use numeric annotations or a different scale for all-zero bars")
        panels.append({**panel,"records":records})
    return panels

def draw_measurements(graph, panels, width, height, entities, issues):
    for panel in panels:
        x,y,w,h=box(panel)
        if min(x,y) < 0 or min(w,h) <= 80 or x+w > width or y+h > height:
            raise ValueError("Measurement panel is outside the canvas or too small")
        if any(intersects((x,y,w,h),pos) for pos in entities.values()):
            issues.append(f"Measurement panel intersects another entity: {panel['id']}")
        group=svg_element(graph,"g",id=panel["id"])
        rectangle(group,(x,y,w,h),"#f6f9fc","#a9bdcb")
        label(group,x+15,y+25,panel["title"],17,weight=700)
        baseline=y+h-29
        bar_height=h-95
        slots=w/len(panel["records"])
        maximum=max(row["value"] for row in panel["records"])
        svg_element(group,"line",x1=x+8,x2=x+w-8,y1=baseline,y2=baseline,stroke=INK,stroke_width=1)
        for index,row in enumerate(panel["records"]):
            middle=x+slots*(index+.5)
            extent=bar_height*row["value"]/maximum
            bar_width=slots*.46
            svg_element(group,"rect",id=f"{panel['id']}-bar-{index+1}", x=middle-bar_width/2,
                        y=baseline-extent,width=bar_width,height=extent,fill="#2f7795")
            label(group,middle,baseline-extent-7,f"{row['value']:g} {panel['unit']}",14,center=True)
            label(group,middle,baseline+19,row["category"],14,center=True)
            row["svg_id"]=f"{panel['id']}-bar-{index+1}"

def generate(plan, source_by_id, issues, panels):
    size = plan.get("size", [1200,670])
    width, height = (int(v) for v in size)
    if not 200 <= width <= 6000 or not 160 <= height <= 6000:
        raise ValueError("Canvas size outside supported range")
    graph = ET.Element(SVG + "svg", {"width":str(width), "height":str(height),
                      "viewBox":f"0 0 {width} {height}", "role":"img"})
    font = plan.get("font", "Arial, Liberation Sans, sans-serif")
    graph.set("font-family", font)
    svg_element(graph, "title", plan["title"])
    svg_element(graph, "rect", width=width, height=height, fill="#ffffff")
    general = svg_element(graph, "g", id="headings")
    label(general, 36, 44, plan["title"], 28, weight=700)
    if plan.get("subtitle"):
        label(general, 36, 72, plan["subtitle"], 17)
    groups_layer = svg_element(graph,"g",id="regions")
    edge_layer = svg_element(graph,"g",id="relationships")
    node_layer = svg_element(graph,"g",id="entities")
    text_layer = svg_element(graph,"g",id="relationship-labels")
    rects = {}
    regions = {}
    all_ids = {"regions","relationships","entities","relationship-labels","headings","legend"}
    used = {}
    for kind in ("regions", "nodes", "edges", "measurements"):
        for item in plan.get(kind, []):
            name = item["id"]
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", name) or name in all_ids:
                raise ValueError(f"Non-unique or invalid SVG ID: {name}")
            all_ids.add(name)
            if name not in source_by_id:
                raise ValueError(f"Missing source anchor for {name}")
            if kind in {"regions","nodes"}:
                x,y,w,h = box(item)
                if not all(math.isfinite(v) for v in (x,y,w,h)) or min(x,y) < 0 or min(w,h) <= 0 or x+w > width or y+h > height:
                    raise ValueError(f"Element is outside the canvas: {name}")
    for item in plan.get("regions", []):
        rect = regions[item["id"]] = box(item)
        group = svg_element(groups_layer, "g", id=item["id"])
        rectangle(group,rect,item.get("fill","#f6f9fc"),"#a9bdcb")
        x,y,_,_ = rect
        label(group,x+16,y+22,item["label"],16,weight=700)
    for node in plan["nodes"]:
        name = node["id"]
        rect = box(node)
        for other, position in rects.items():
            if intersects(rect,position):
                issues.append(f"Overlapping entity boxes: {other}, {name}")
        rects[name] = rect
        region = node.get("region")
        if region:
            x,y,w,h = rect
            rx,ry,rw,rh = regions[region]
            if not (x>=rx and y>=ry and x+w<=rx+rw and y+h<=ry+rh):
                issues.append(f"Entity {name} falls outside region {region}")
        x,y,w,h = rect
        group = svg_element(node_layer,"g",id=name)
        kind = node.get("shape","box")
        fill=node.get("fill",COLORS[0])
        if kind == "ellipse":
            svg_element(group,"ellipse",cx=x+w/2,cy=y+h/2,rx=w/2,ry=h/2,
                        fill=fill,stroke="#526981",stroke_width=1.5)
        elif kind == "decision":
            svg_element(group,"polygon",points=f"{x+w/2},{y} {x+w},{y+h/2} {x+w/2},{y+h} {x},{y+h/2}",
                        fill=fill,stroke="#526981",stroke_width=1.5)
        elif kind == "box":
            rectangle(group,rect,fill,"#526981")
        else:
            raise ValueError(f"Unsupported entity shape: {kind}")
        nlines = len(node["label"].splitlines())
        font_size = float(node.get("size",20))
        label(group,x+w/2,y+h/2 + font_size*.34-(nlines-1)*font_size*.62,
              node["label"],font_size,center=True,weight=600)
        for line in node["label"].splitlines():
            units = sum(1 if ord(c)>255 else .56 for c in line)
            if units*font_size>w-16 or nlines*font_size*1.24>h:
                issues.append(f"Check label fit in {name}")
                break
    for edge in plan.get("edges", []):
        name = edge["id"]
        a, b = rects[edge["from"]], rects[edge["to"]]
        stops = [tuple(map(float, waypoint)) for waypoint in edge.get("via",[])]
        points = [tuple(edge["start_xy"]) if "start_xy" in edge else border(a,stops[0] if stops else center(b)),
                  *stops,
                  tuple(edge["end_xy"]) if "end_xy" in edge else border(b,stops[-1] if stops else center(a))]
        if not all(math.isfinite(x) and math.isfinite(y) and 0<=x<=width and 0<=y<=height for x,y in points):
            raise ValueError(f"Off-canvas route: {name}")
        kind = edge["type"]
        marker, dashed = RELATIONS[kind]
        color = edge.get("stroke",INK)
        kind_style = (kind, bool(dashed or edge.get("dashed")),color)
        connector(edge_layer, points, marker, kind_style[1],name,color)
        used.setdefault(kind_style, edge.get("legend",kind))
        if edge.get("label"):
            x,y = edge.get("label_xy", [(points[0][0]+points[-1][0])/2,
                                        (points[0][1]+points[-1][1])/2-13])
            label(text_layer,x,y,edge["label"],15,center=True)
    draw_measurements(graph, panels, width, height, rects, issues)
    if used and plan.get("show_legend",True):
        legend = svg_element(graph,"g",id="legend")
        cursor = 36
        y = height-33
        for (kind,dashed,color), description in used.items():
            marker,_ = RELATIONS[kind]
            connector(legend,[(cursor,y),(cursor+34,y)],marker,dashed,color=color)
            label(legend,cursor+44,y+5,description,15)
            cursor += 75 + sum(15 if ord(char)>255 else 8 for char in description)
        if cursor>width+10:
            issues.append("Legend may extend past right edge")
    return graph

def build(plan, root, work, out):
    sources = evidence(plan["sources"], root)
    source_by_id = {}
    for src in sources:
        for name in src["elements"]:
            source_by_id.setdefault(name, []).append(src)
    changes = []
    issues = list(plan.get("uncertainty", []))
    panels = measurement_panels(plan,root)
    if plan.get("starting_svg"):
        starting = local(root,plan["starting_svg"])
        for key in ("baseline.png","baseline.pdf"):
            if (out/key).exists():
                (out/key).unlink()
        try:
            baseline_dir = work / "baseline"
            baseline_dir.mkdir(exist_ok=True)
            original = edit_tree(starting,[],source_by_id,[])
            inspect_tree(original)
            baseline_svg = baseline_dir/"original.svg"
            ET.ElementTree(original).write(baseline_svg, encoding="utf-8", xml_declaration=True)
            render_svg(baseline_svg,baseline_dir,int(plan.get("dpi",300)))
            (out/"baseline.png").write_bytes((baseline_dir/"figure.png").read_bytes())
        except Exception as exc:
            issues.append(f"Starting SVG preview: {exc}")
        tree = edit_tree(starting,plan["edits"],source_by_id,changes)
    else:
        tree = generate(plan,source_by_id,issues,panels)
        changes.extend({"id":name,"operation":"create","source":src} for name,src in source_by_id.items())
    inspect_tree(tree)
    if not tree.findall(".//" + SVG + "text"):
        issues.append("No editable SVG text elements detected")
    ET.ElementTree(tree).write(out/"figure.svg",encoding="utf-8",xml_declaration=True)
    checks = {}
    previews = ["figure.pdf", "figure.png"]
    dpi = int(plan.get("dpi",300))
    if not 72 <= dpi <= 600:
        raise ValueError("DPI must be between 72 and 600 for this renderer")
    baseline = ["baseline.png"] if (out/"baseline.png").is_file() and plan.get("starting_svg") else []
    try:
        checks = render_svg(out/"figure.svg",out,dpi)
        requested_font = plan.get("font")
        if requested_font:
            canonical = lambda value: re.sub(r"[^a-z]", "", value.lower())
            requested = [canonical(value) for value in requested_font.split(",")]
            if not any(value and value in canonical(font) for font in checks["pdf_fonts"] for value in requested):
                issues.append(f"Requested font differs from PDF fonts: {requested_font}")
        if plan.get("expected_pixels") is not None and plan["expected_pixels"] != checks["pixels"]:
            issues.append(f"PNG dimensions differ from target: {checks['pixels']}")
        if plan.get("expected_pdf_points") is not None and any(
            abs(want-have)>.1 for want,have in zip(plan["expected_pdf_points"],checks["pdf_points"],strict=True)
        ):
            issues.append(f"PDF dimensions differ from target: {checks['pdf_points']}")
        if not checks["preview_text"]:
            issues.append("PDF has no extractable text. Review the font mapping or convert using an SVG renderer.")
        if checks["renderer"] == "MuPDF" and any(el.get("marker-end") or el.get("marker-start") or el.tag == SVG + "marker" for el in tree.iter()):
            issues.append("MuPDF may omit markers in imported SVG. Re-export using Inkscape or a browser.")
    except Exception as exc:
        issues.append(f"Preview rendering failed: {exc}")
    save(out/"figure-map.json",{"sources":sources,"changes":changes,
                              "entities":plan.get("nodes",[]),"relationships":plan.get("edges",[]),
                              "measurement_mapping":panels,
                              "starting_svg":plan.get("starting_svg"),"export_checks":checks})
    return complete(out,"figure.svg",previews,sources,changes,issues,
                    extra_files=["figure-map.json",*baseline], export_checks=checks,
                    entity_mapping=plan.get("nodes",[]), relationship_mapping=plan.get("edges",[]),
                    measurement_mapping=panels, start_source=plan.get("starting_svg"))

if __name__ == "__main__":
    run(build)
