"""Surgically edit a supplied SVG and render both previews from the edited vector."""
import re
import shutil
import subprocess
from xml.etree import ElementTree as ET

from core import complete, evidence, local, save
from table import SourceTable, sha

NS = "{http://www.w3.org/2000/svg}"
STYLE_PROPERTIES = {
    "fill", "fill-opacity", "stroke", "stroke-width", "stroke-dasharray",
    "stroke-opacity", "opacity", "font-family", "font-size", "font-weight", "font-style",
    "letter-spacing", "text-decoration", "text-anchor", "paint-order", "stroke-linecap",
    "stroke-linejoin",
}


def elements(tree):
    result = {}
    for node in tree.iter():
        if node.get("id"):
            if node.get("id") in result:
                raise ValueError(f"Duplicate SVG id: {node.get('id')}")
            result[node.get("id")] = node
    return result


def change(target, patch):
    key = patch["field"]
    value = str(patch["value"])
    if key == "text":
        if target.tag not in (NS + "text", NS + "tspan") or len(target):
            raise ValueError("Text patches must select a leaf text or tspan by ID")
        before = target.text
        target.text = value
    elif key in STYLE_PROPERTIES:
        before = target.get(key)
        target.set(key, value)
        if re.search(rf"(?:^|;)\s*{re.escape(key)}\s*:", target.get("style", "")):
            raise ValueError(f"{key} has inline CSS precedence. Use style:{key} for this target.")
    elif key.startswith("style:") and key[6:] in STYLE_PROPERTIES:
        prop = key[6:]
        if ";" in value or re.search(r"url\s*\(", value, re.I):
            raise ValueError(f"Provide a single inline CSS value for {prop}")
        before = target.get("style")
        old = before or ""
        pattern = rf"(^|;)\s*{re.escape(prop)}\s*:[^;]*"
        changed, n = re.subn(pattern, lambda match: f"{match[1]}{prop}:{value}", old)
        target.set("style", changed if n else f"{old.rstrip(';')};{prop}:{value}".lstrip(";"))
    else:
        raise ValueError(f"Unsupported SVG edit field {key!r}; edit source geometry with source-backed instructions")
    if patch.get("before") is not None and patch["before"] != before:
        raise ValueError(f"SVG source value changed for {patch['target']} / {key}. Found {before!r}")
    return before


def inspect_render_references(svg):
    for node in svg.iter():
        if node.tag in (NS + "script", NS + "foreignObject"):
            raise ValueError("SVG renderer requires static SVG content")
        for key, value in node.attrib.items():
            if key.rsplit("}", 1)[-1] == "href" and not value.lstrip().startswith(("#", "data:")):
                raise ValueError(f"Package linked image or font assets locally in the SVG before rendering: {value}")
        values = " ".join(node.attrib.values())
        if node.tag == NS + "style":
            values += " " + (node.text or "")
        for match in re.findall(r"url\(\s*['\"]?([^\)'\"]+)", values):
            if not match.startswith(("#", "data:")):
                raise ValueError(f"Unresolved external SVG resource: {match}")


def render_previews(out, dpi):
    import fitz
    svg_path = out / "figure.svg"
    pdf_path = out / "figure.pdf"
    inkscape = shutil.which("inkscape")
    if inkscape:
        command = [inkscape, str(svg_path), "--export-area-page", f"--export-filename={pdf_path}"]
        subprocess.run(command, check=True, timeout=90, capture_output=True)
        renderer = "Inkscape"
    else:
        with fitz.open(svg_path, filetype="svg") as svg:
            pdf_path.write_bytes(svg.convert_to_pdf())
        renderer = "MuPDF"
    with fitz.open(pdf_path) as pdf:
        if len(pdf) != 1:
            raise ValueError("Edited SVG preview must be a single page")
        page = pdf[0]
        page.get_pixmap(dpi=dpi, alpha=False).save(out / "figure.png")
        dimensions_mm = [p * 25.4/72 for p in (page.rect.width, page.rect.height)]
    return dimensions_mm, renderer


def element_evidence(plan, root, work, ids):
    result = {}
    tables = {key: SourceTable(spec, root, work) for key, spec in plan.get("tables", {}).items()}
    rows = {key: dict(table.rows) for key, table in tables.items()}
    reverse = {}
    for item in plan.get("element_sources", []):
        ident = item["element_id"]
        if ident not in ids:
            raise ValueError(f"Missing evidence target SVG ID: {ident}")
        entry = result.setdefault(ident, {"cells": [], "documents": []})
        for cell in item.get("cells", []):
            table_key, row = cell["table"], cell["row"]
            reference = tables[table_key].reference(row, rows[table_key][row], cell["column"])
            entry["cells"].append(reference)
            key = f"{reference['file']}:{reference.get('sheet') or ''}:{row}:{cell['column']}"
            reverse.setdefault(key, []).append(ident)
        for source in evidence(item["sources"], root) if item.get("sources") else []:
            entry["documents"].append(source)
            reverse.setdefault(f"{source['file']}:{source['locator']}", []).append(ident)
    return result, reverse, [table.descriptor() for table in tables.values()]


def build(plan, root, work, out):
    from chart import inspect_exports

    source = local(root, plan["source_svg"])
    original_hash = sha(source)
    for _, (namespace_prefix, namespace_uri) in ET.iterparse(source, events=("start-ns",)):
        if not re.fullmatch(r"ns\d+", namespace_prefix):
            ET.register_namespace(namespace_prefix, namespace_uri)
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True, insert_pis=True))
    svg = ET.parse(source, parser=parser)
    if svg.getroot().tag != NS + "svg":
        raise ValueError("Expected an SVG root element")
    ids = elements(svg)
    operations = plan.get("edits", [])
    if not operations:
        raise ValueError("Supply one or more requested SVG edits")
    changes = []
    excluded = set()
    for patch in operations:
        if patch["field"] == "text" and not patch.get("sources"):
            raise ValueError(f"Anchor replacement wording for {patch['target']} to the case task or source data")
        anchors = evidence(patch["sources"], root) if patch.get("sources") else []
        target = ids[patch["target"]]
        before = change(target, patch)
        field = patch["field"]
        excluded.add((patch["target"], "style" if field.startswith("style:") else field))
        changes.append({"element_id": patch["target"], "field": field, "before": before,
                        "after": patch["value"], "reason": patch["reason"], "sources": anchors})
    inspect_render_references(svg)
    destination = out / "figure.svg"
    svg.write(destination, encoding="utf-8", xml_declaration=True)
    original = ET.parse(source)
    modified = ET.parse(destination)
    for tree in (original, modified):
        by_id = elements(tree)
        for ident, field in excluded:
            if field == "text":
                by_id[ident].text = None
            else:
                by_id[ident].attrib.pop(field, None)
    same_untargeted_xml = ET.canonicalize(ET.tostring(original.getroot()), rewrite_prefixes=True) == ET.canonicalize(
        ET.tostring(modified.getroot()), rewrite_prefixes=True)
    issues = list(plan.get("uncertainty", []))
    if not same_untargeted_xml or original_hash != sha(source):
        issues.append({"kind": "svg_edit_preservation_check_failed"})
    element_map, reverse, table_sources = element_evidence(plan, root, work, ids)
    sources = [{"file": plan["source_svg"], "locator": "SVG DOM element IDs", "sha256": original_hash}]
    sources.extend(evidence(plan["sources"], root) if plan.get("sources") else [])
    dpi = int(plan.get("dpi", 300))
    checks = {"proof": {"source_svg_sha256": original_hash, "unaltered_xml_outside_target_fields": same_untargeted_xml}}
    try:
        dimensions, renderer = render_previews(out, dpi)
        export_checks, export_issues = inspect_exports(out, element_map, [],
                                                       {"width_mm": dimensions[0], "height_mm": dimensions[1], "dpi": dpi})
        checks.update(export_checks, renderer=renderer)
        issues.extend(export_issues)
    except (ImportError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        issues.append({"kind": "preview_render_failed", "detail": str(error)})
    save(out / "source-map.json", {"mark_to_source": element_map, "source_to_marks": reverse,
                                  "source_files": [*sources, *table_sources]})
    save(out / "edit-plan.json", plan)
    save(out / "export-checks.json", checks)
    return complete(out, "figure.svg", ["figure.pdf", "figure.png"], [*sources, *table_sources], changes, issues,
                    extra_files=["source-map.json", "edit-plan.json", "export-checks.json"],
                    source_mapping=element_map, source_mapping_file="source-map.json",
                    export_checks=checks, review=plan.get("review", {}))
