"""Harbor slide build, scoped editing, timing, and template conformance."""
import argparse
import csv
import hashlib
from io import BytesIO
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from zipfile import ZipFile

from core import case_info, complete, evidence, finalize, inventory, load, local, read, save

SLIDE_W = 12192000
SLIDE_H = 6858000
EMU_PER_PT = 12700
OFFICE_EXT = {".pptx", ".potx"}
TEMPLATE_PARTS = ("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/")
SLIDE_PARTS = ("ppt/slides/", "ppt/notesSlides/")
CONTENT_NAMES = {
    "slide_map": "page_evidence", "evidence_map": "page_evidence",
    "slide_evidence": "page_evidence", "page_mapping": "page_evidence",
    "slide_evidence_map": "page_evidence", "slide_plan": "slides",
    "outline": "slides", "presentation": "editable_source",
    "presentation_file": "editable_source", "pptx_path": "editable_source",
    "pdf_path": "pdf", "pdf_file": "pdf", "png": "preview_png",
    "png_previews": "preview_pngs", "render_report": "render_record",
    "rendering_record": "render_record", "render_validation": "render_record",
    "version_info": "version_record", "slide_diff": "change_log",
    "changes": "change_log", "template_mapping": "template_record",
    "template_compliance": "template_record", "timing_plan": "timing",
    "q_and_a": "qa", "speaker_notes": "notes", "source_evidence": "page_evidence",
    "source_locations": "sources", "limitations": "uncertainty",
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def archive_hashes(path, prefixes):
    with ZipFile(path) as archive:
        return {name: digest(archive.read(name)) for name in archive.namelist()
                if name.startswith(prefixes) and not name.endswith("/")}


def open_deck(path):
    from pptx import Presentation
    from pptx.opc.constants import CONTENT_TYPE
    from zipfile import ZIP_DEFLATED
    with ZipFile(path) as archive:
        content_types = archive.read("[Content_Types].xml")
        if CONTENT_TYPE.PML_TEMPLATE_MAIN.encode() not in content_types:
            return Presentation(str(path))
        buffer = BytesIO()
        with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as converted:
            for name in archive.namelist():
                blob = archive.read(name) if name != "[Content_Types].xml" else content_types
                if name == "[Content_Types].xml":
                    blob = blob.replace(CONTENT_TYPE.PML_TEMPLATE_MAIN.encode(),
                                        CONTENT_TYPE.PML_PRESENTATION_MAIN.encode())
                converted.writestr(name, blob)
        buffer.seek(0)
    return Presentation(buffer)


def box(shape):
    return [int(value or 0) for value in (shape.left, shape.top, shape.width, shape.height)]


def layout_info(layout, master_index, layout_index):
    return {
        "master": master_index,
        "index": layout_index,
        "layout": layout.name,
        "part": str(layout.part.partname).lstrip("/"),
        "placeholders": [
            {"idx": ph.placeholder_format.idx, "type": ph.placeholder_format.type.name,
             "name": ph.name, "box_emu": box(ph)}
            for ph in layout.placeholders
        ],
    }


def shape_info(shape):
    row = {"id": shape.shape_id, "name": shape.name, "box_emu": box(shape)}
    if shape.is_placeholder:
        row.update(idx=shape.placeholder_format.idx, placeholder=shape.placeholder_format.type.name)
    if shape.has_text_frame:
        row["text"] = shape.text
    if shape.has_table:
        row["table"] = [[cell.text for cell in line.cells] for line in shape.table.rows]
    if shape.has_chart:
        row["chart"] = True
    if hasattr(shape, "image"):
        row["image"] = shape.image.ext
    return row


def describe_office(root, work):
    reports = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in OFFICE_EXT:
            continue
        row = {"file": path.relative_to(root).as_posix(), "sha256": digest(path.read_bytes())}
        try:
            deck = open_deck(path)
            row.update(
                size_emu=[deck.slide_width, deck.slide_height],
                layouts=[layout_info(layout, m, i)
                         for m, master in enumerate(deck.slide_masters)
                         for i, layout in enumerate(master.slide_layouts)],
                slides=[{"slide": i, "slide_id": slide.slide_id, "layout": slide.slide_layout.name,
                         "shapes": [shape_info(shape) for shape in slide.shapes],
                         "notes": slide.notes_slide.notes_text_frame.text if slide.has_notes_slide
                         else ""}
                        for i, slide in enumerate(deck.slides, 1)],
            )
        except Exception as exc:
            row["inspection_issue"] = f"{type(exc).__name__}: {exc}"
        reports.append(row)
    save(work / "slide-inventory.json", reports)
    return reports


def office_executable():
    candidates = [
        shutil.which("soffice"), shutil.which("libreoffice"),
        Path("C:/Program Files/LibreOffice/program/soffice.com"),
        Path("C:/Program Files/LibreOffice/program/soffice.exe"),
    ]
    return next((str(path) for path in candidates if path and Path(path).exists()), None)


def render(path, out, work, prefix="deck", png=True):
    import fitz
    soffice = office_executable()
    if not soffice:
        raise RuntimeError("LibreOffice/soffice is unavailable")
    out.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="office-", dir=work) as temp_dir:
        temp = Path(temp_dir)
        export_filter = 'pdf:impress_pdf_Export:{"UseTaggedPDF":{"type":"boolean","value":"false"}}'
        command = [soffice, f"-env:UserInstallation={(temp / 'profile').as_uri()}",
                   "--headless", "--convert-to", export_filter,
                   "--outdir", str(temp), str(path)]
        run = subprocess.run(command, capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=100, check=False)
        exported = temp / (path.stem + ".pdf")
        if run.returncode or not exported.is_file():
            raise RuntimeError(f"LibreOffice export failed ({run.returncode}): "
                               f"{run.stderr.strip()} {run.stdout.strip()}")
        pdf = out / (prefix + ".pdf")
        exported.replace(pdf)
    pngs = []
    pages = []
    with fitz.open(pdf) as document:
        for index, page in enumerate(document, 1):
            file = f"{prefix}-{index:02}.png"
            if png:
                page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False).save(out / file)
                pngs.append(file)
            pages.append({"slide": index, "preview": file if png else None,
                          "width_pt": page.rect.width, "height_pt": page.rect.height,
                          "fonts": sorted({font[3] for font in page.get_fonts()}),
                          "text_chars": len(page.get_text().strip())})
    return {"pdf": pdf.name, "png_files": pngs, "pages": pages,
            "engine": "LibreOffice Impress PDF export + PyMuPDF page rendering",
            "pymupdf": fitz.VersionBind, "command_stdout": run.stdout.strip()}


def source_pdf(path, page_number):
    import fitz
    document = fitz.open(path)
    if document.needs_pass or not 1 <= page_number <= len(document):
        document.close()
        raise ValueError(f"Source PDF page {page_number} unavailable for {path.name}")
    return document


def preview_source(root, work, name, page):
    path = local(root, name)
    if path.suffix.lower() in OFFICE_EXT:
        if path.suffix.lower() == ".potx":
            work.mkdir(parents=True, exist_ok=True)
            normalized = work / "template-preview.pptx"
            open_deck(path).save(normalized)
            path = normalized
        result = render(path, work / "source-previews", work, path.stem)
        print(json.dumps(result, ensure_ascii=False))
        return
    with source_pdf(path, page) as document:
        label = work / "source-previews" / f"{path.stem}-{page:02}.png"
        label.parent.mkdir(parents=True, exist_ok=True)
        source = document[page - 1]
        source.get_pixmap(alpha=False).save(label)
        print(json.dumps({"png": str(label), "rect_pt": list(source.rect)}, ensure_ascii=False))


def remove_demo_slides(deck):
    for slide_id in list(deck.slides._sldIdLst):
        deck.part.drop_rel(slide_id.rId)
        deck.slides._sldIdLst.remove(slide_id)


def best_layout(deck, entry):
    choices = [(m, i, layout) for m, master in enumerate(deck.slide_masters)
               for i, layout in enumerate(master.slide_layouts)]
    selector = entry.get("layout")
    if isinstance(selector, dict):
        matches = [(m, i, layout) for m, i, layout in choices
                   if (m, i) == (selector["master"], selector["index"])]
    elif selector:
        matches = [(m, i, layout) for m, i, layout in choices
                   if layout.name.casefold() == selector.casefold()]
    else:
        matches = []
    if selector is not None and len(matches) != 1:
        raise ValueError(f"Unknown or ambiguous layout {selector!r}")
    if matches:
        return matches[0]
    cover = entry.get("role") in {"cover", "title"}
    def score(choice):
        _, _, layout = choice
        titles = {"TITLE", "CENTER_TITLE", "VERTICAL_TITLE"}
        bodies = {"BODY", "OBJECT", "SUBTITLE", "VERTICAL_BODY", "VERTICAL_OBJECT"}
        placeholders = {ph.placeholder_format.type.name: ph for ph in layout.placeholders}
        kinds = placeholders.keys()
        title_top = min((ph.top for kind, ph in placeholders.items() if kind in titles),
                        default=deck.slide_height)
        needs_picture = any("placeholder" in block for block in entry.get("visuals", []))
        return (4 * bool(titles & kinds) + 3 * bool(bodies & kinds)
                + 5 * (("SUBTITLE" in kinds) if cover else ("SUBTITLE" not in kinds))
                + 2 * (not cover and title_top <= 0.18 * deck.slide_height)
                + 2 * ("PICTURE" in kinds and needs_picture))
    return max(choices, key=score)


def default_language(entry):
    return "zh" if re.search(r"[\u3400-\u9fff]", entry.get("title", "")) else "en"


def set_frame(frame, lines, *, size=None, bold=False, color=None, plain=True,
              language="en", font_name=None):
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_AUTO_SIZE
    from pptx.oxml.xmlchemy import OxmlElement
    from pptx.util import Pt
    frame.clear()
    frame.word_wrap = True
    frame.auto_size = MSO_AUTO_SIZE.NONE
    for i, text in enumerate(lines):
        paragraph = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
        if plain:
            ppr = paragraph._p.get_or_add_pPr()
            bullet = OxmlElement("a:buNone")
            ppr.append(bullet)
        run = paragraph.add_run()
        run.text = str(text)
        if size is not None:
            run.font.size = Pt(size)
        if bold:
            run.font.bold = True
        if color:
            run.font.color.rgb = RGBColor.from_string(color)
        if font_name:
            run.font.name = font_name
            if language == "zh":
                props = run._r.get_or_add_rPr()
                east_asian = OxmlElement("a:ea")
                east_asian.set("typeface", font_name)
                props.append(east_asian)


def text_width(text, size):
    char_units = sum(1.0 if unicodedata.east_asian_width(ch) in "WF" else
                     0.30 if ch in " il.,:;'!" else 0.56 for ch in text)
    return size * char_units


def layout_size(lines, bounds, requested, floor, tag, issues):
    _, _, width, height = bounds
    available_width = max(1, width / EMU_PER_PT - 20)
    available_height = max(1, height / EMU_PER_PT - 12)
    for candidate in range(requested, floor - 1, -1):
        estimate = sum(max(1, math.ceil(text_width(str(text), candidate) / available_width))
                       for text in lines) * candidate * 1.24
        if estimate <= available_height:
            return candidate
    issues.append(f"{tag}: estimated overflow at {floor} pt; shorten or enlarge the slot")
    return floor


def region(deck, x, y, w, h):
    return tuple(round(v * d) for v, d in [(x, deck.slide_width), (y, deck.slide_height),
                                          (w, deck.slide_width), (h, deck.slide_height)])


def make_text(slide, bounds, name):
    shape = slide.shapes.add_textbox(*bounds)
    shape.name = name
    return shape


def ph_by_idx(slide, idx):
    return next((ph for ph in slide.placeholders if ph.placeholder_format.idx == idx), None)


def editable_slot(slide, idx, defaults, kinds, caption, allow_create):
    if idx is not None:
        shape = ph_by_idx(slide, idx)
        if shape is None or not shape.has_text_frame:
            raise ValueError(f"Text placeholder {idx} missing for {caption}")
        return shape, True
    shape = next((ph for ph in slide.placeholders if ph.has_text_frame
                  and ph.placeholder_format.type.name in kinds), None)
    if shape is not None:
        return shape, True
    if not allow_create:
        raise ValueError(f"No placeholder for {caption}, set a layout or explicit fallback")
    return make_text(slide, defaults, caption), False


def source_anchor(root, source):
    anchor = evidence([source], root)[0]
    quote = anchor.get("quote")
    if not quote:
        return anchor
    path = local(root, anchor["file"])
    if path.suffix.lower() == ".pdf":
        page = anchor.get("page")
        if not isinstance(page, int):
            raise ValueError(f"Quoted PDF source needs its 1-based page: {anchor['file']}")
        with source_pdf(path, page) as document:
            actual = document[page - 1].get_text()
    elif path.suffix.lower() in {".txt", ".md", ".csv", ".tsv", ".json"}:
        actual = read(path)
    else:
        return {**anchor, "quote_verification": "manual"}
    def normalize(value):
        return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value)).casefold()
    if normalize(quote) not in normalize(actual):
        raise ValueError(f"Anchor quote not found at {anchor['file']} {anchor['locator']}")
    return {**anchor, "quote_verification": "matched"}


def set_notes(slide, entry, anchors, *, append=False):
    notes = entry.get("notes", "")
    if isinstance(notes, list):
        notes = "\n".join(notes)
    if not notes or not str(notes).strip():
        return False
    line = []
    if entry.get("seconds") is not None:
        line.append(f"{entry['seconds']} s")
    line.append(str(notes))
    if entry.get("transition"):
        line.append(str(entry["transition"]))
    if anchors:
        line.extend(f"{a['file']} · {a['locator']}" for a in anchors)
    frame = slide.notes_slide.notes_text_frame
    if frame is None:
        return False
    if append and frame.text.strip():
        line.insert(0, frame.text)
    frame.text = "\n\n".join(line)
    return True


def file_picture(root, visual, baseline):
    if visual.get("from_slide"):
        if baseline is None:
            raise ValueError("A starting deck is required to reuse a slide picture")
        slide = baseline.slides[visual["from_slide"] - 1]
        shape = next((shape for shape in slide.shapes
                      if shape.shape_id == visual["shape_id"]), None)
        if shape is None or not hasattr(shape, "image"):
            raise ValueError("Requested starting-slide picture is unavailable")
        return BytesIO(shape.image.blob)
    path = local(root, visual["file"])
    if path.suffix.lower() != ".pdf":
        return str(path)
    import fitz
    page = visual["page"]
    with source_pdf(path, page) as document:
        source = document[page - 1]
        rect = fitz.Rect(visual["clip_pt"]) if "clip_pt" in visual else source.rect
        if rect.is_empty or not source.rect.contains(rect):
            raise ValueError(f"Invalid PDF crop for {path.name} page {page}")
        return BytesIO(source.get_pixmap(matrix=fitz.Matrix(2.6, 2.6), clip=rect,
                                         alpha=False).tobytes("png"))


def csv_table(root, visual):
    path = local(root, visual["file"])
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream, delimiter=delimiter))
    indices = visual.get("rows", list(range(1, len(rows) + 1)))
    columns = visual["columns"]
    return [columns, *[[rows[i - 1][column] for column in columns] for i in indices]]


def format_caption(slide, caption, bounds, issue_prefix, issues, language, template):
    shape = make_text(slide, bounds, "Evidence caption")
    size = layout_size([caption], bounds, 13, 10, issue_prefix, issues)
    set_frame(shape.text_frame, [caption], size=size, color=None if template else "334155",
              language=language)


def put_visual(slide, visual, bounds, root, baseline, issues, language, template,
               placeholder=None):
    from PIL import Image
    from pptx.util import Pt
    x, y, w, h = bounds
    caption = visual.get("caption", "")
    caption_height = min(round(h * 0.22), Pt(31)) if caption else 0
    if visual.get("kind", "image") == "table":
        if "columns" in visual:
            values = csv_table(root, visual)
        else:
            values = visual["cells"]
        rows, cols = len(values), len(values[0])
        if not all(len(row) == cols for row in values) or rows < 2 or rows > 12 or cols > 7:
            raise ValueError("Use a rectangular table with one header and at most 11 rows / 7 columns")
        shape = slide.shapes.add_table(rows, cols, x, y, w, h - caption_height)
        shape.name = "Editable evidence table"
        row_h = (h - caption_height) / rows
        for row, cells in enumerate(values):
            for col, value in enumerate(cells):
                cell = shape.table.cell(row, col)
                cell.margin_top = cell.margin_bottom = Pt(2)
                cell.margin_left = cell.margin_right = Pt(4)
                slot = (0, 0, w / cols + Pt(14), row_h + Pt(8))
                size = layout_size([value], slot, 16, 10, "Table cell", issues)
                set_frame(cell.text_frame, [value], size=size, bold=(row == 0), language=language)
    else:
        picture = file_picture(root, visual, baseline)
        with Image.open(picture) as image:
            source_w, source_h = image.size
        if isinstance(picture, BytesIO):
            picture.seek(0)
        scale = min(w / source_w, (h - caption_height) / source_h)
        target_w, target_h = round(source_w * scale), round(source_h * scale)
        picture_box = (round(x + (w - target_w) / 2),
                       round(y + (h - caption_height - target_h) / 2), target_w, target_h)
        if placeholder is not None and hasattr(placeholder, "insert_picture"):
            shape = placeholder.insert_picture(picture)
            shape.crop_left = shape.crop_top = shape.crop_right = shape.crop_bottom = 0
            shape.left, shape.top, shape.width, shape.height = picture_box
        else:
            shape = slide.shapes.add_picture(picture, *picture_box)
        shape.name = "Source evidence image"
    if caption:
        format_caption(slide, caption, (x, y + h - caption_height, w, caption_height),
                       "Evidence caption", issues, language, template)
    return {key: value for key, value in visual.items() if key != "cells"} | {
        "shape_id": shape.shape_id, "box_emu": box(shape),
        "bound_placeholder": shape.placeholder_format.idx if shape.is_placeholder else None,
    }


def project_new_slide(deck, entry, root, baseline, template, issues):
    from pptx.util import Pt
    master, index, layout = best_layout(deck, entry)
    slide = deck.slides.add_slide(layout)
    title = entry["title"]
    body = entry.get("body", [])
    if isinstance(body, str):
        body = [body]
    cover = entry.get("role") in {"title", "cover"}
    language = entry.get("language", default_language(entry))
    visuals = entry.get("visuals", [])
    slots = entry.get("slots", {})
    title_bound = region(deck, 0.07, 0.27 if cover else 0.09, 0.86, 0.22 if cover else 0.15)
    body_bound = region(deck, 0.07, 0.51 if cover else 0.27,
                        0.37 if visuals else 0.86, 0.60 if not cover else 0.28)
    if template:
        title_shape, title_slot = editable_slot(
            slide, slots.get("title"), title_bound,
            {"TITLE", "CENTER_TITLE", "VERTICAL_TITLE"}, "Title",
            entry.get("allow_fallback", True))
        body_shape, body_slot = editable_slot(
            slide, slots.get("body"), body_bound,
            {"BODY", "OBJECT", "SUBTITLE", "VERTICAL_BODY", "VERTICAL_OBJECT"},
            "Body", entry.get("allow_fallback", True)) if body else (None, False)
        if slots.get("body_box") and body_shape is not None:
            body_shape.left, body_shape.top, body_shape.width, body_shape.height = region(
                deck, *slots["body_box"])
    else:
        for placeholder in list(slide.placeholders):
            placeholder._element.getparent().remove(placeholder._element)
        title_shape = make_text(slide, title_bound, "Title")
        body_shape = make_text(slide, body_bound, "Body") if body else None
        title_slot = body_slot = False
    deviations = []
    if template and not title_slot:
        deviations.append("Title uses a native textbox because the layout has no title slot")
    if template and body and not body_slot:
        deviations.append("Body uses a native textbox because the layout has no body slot")
    if template and slots.get("body_box") and body_shape is not None:
        deviations.append("Body position overridden for this slide")
    if title_shape.has_text_frame:
        title_size = layout_size([title], box(title_shape), 38 if cover else 32, 21,
                                 title, issues)
        title_override = entry.get("title_pt")
        set_frame(title_shape.text_frame, [title],
                  size=title_override or (None if title_slot and title_size >= 32 else title_size),
                  bold=not title_slot, color=None if template else "10243A", language=language)
    if body_shape is not None:
        body_size = layout_size(body, box(body_shape), 23, 16, title + " body", issues)
        body_override = entry.get("body_pt")
        set_frame(body_shape.text_frame, body,
                  size=body_override or (None if body_slot and body_size >= 23 else body_size),
                  color=None if template else "334155", plain=not body_slot or cover,
                  language=language)
        if not template:
            for paragraph in body_shape.text_frame.paragraphs:
                paragraph.space_after = Pt(12)
    if len(visuals) > 2:
        issues.append(f"{title}: at most two visual blocks fit the default layout")
    visual_records = []
    for i, visual in enumerate(visuals[:2]):
        try:
            placeholder = ph_by_idx(slide, visual["placeholder"]) if "placeholder" in visual else None
            if "placeholder" in visual and placeholder is None:
                raise ValueError(f"Missing visual placeholder {visual['placeholder']}")
            if "box" in visual:
                target = region(deck, *visual["box"])
            elif placeholder is not None:
                target = box(placeholder)
            elif template and body_shape is not None:
                raise ValueError("Specify an empty visual slot or explicit visual box for this layout")
            else:
                start = 0.48 if body_shape is not None else 0.07
                width = 0.93 - start
                target = region(deck, start, 0.26 + i * 0.29, width,
                                0.58 if len(visuals) == 1 else 0.28)
            target_idx = placeholder.placeholder_format.idx if placeholder is not None else None
            record = put_visual(slide, visual, target, root, baseline, issues, language,
                                template, placeholder)
            record["requested_placeholder"] = target_idx
            if target_idx is not None and record["bound_placeholder"] != target_idx:
                deviations.append(f"Visual {i + 1} uses a native shape in placeholder {target_idx}'s box")
            visual_records.append(record)
        except Exception as exc:
            issues.append(f"{title} visual {i + 1}: {type(exc).__name__}: {exc}")
    info = layout_info(layout, master, index)
    info["title_placeholder"] = title_shape.placeholder_format.idx if title_slot else None
    info["body_placeholder"] = body_shape.placeholder_format.idx if body_slot else None
    info["visuals"] = visual_records
    info["deviations"] = deviations
    return slide, info


def update_text(shape, text, expected, shape_id):
    if not shape.has_text_frame or shape.text != expected:
        raise ValueError(f"Shape {shape_id} text differs from the inspected original")
    lines = text.split("\n")
    old_paragraphs = list(shape.text_frame.paragraphs)
    if len(lines) == len(old_paragraphs) and all(len(p.runs) <= 1 for p in old_paragraphs):
        for old, line in zip(old_paragraphs, lines):
            (old.runs[0] if old.runs else old.add_run()).text = line
        return "preserved paragraph and run formatting"
    if len(lines) == len(old_paragraphs):
        from copy import deepcopy
        for old, line in zip(old_paragraphs, lines):
            props = old.runs[0]._r.rPr if old.runs else None
            for run in list(old.runs):
                run._r.getparent().remove(run._r)
            run = old.add_run()
            if props is not None:
                run._r.append(deepcopy(props))
            run.text = line
        return "preserved paragraph formatting and first run style per paragraph"
    paragraph = old_paragraphs[0]
    from copy import deepcopy
    old_style = deepcopy(paragraph._p)
    for item in list(paragraph._p):
        if item.tag.rsplit("}", 1)[-1] in {"r", "br", "fld"}:
            paragraph._p.remove(item)
    for old in old_paragraphs[1:]:
        old._p.getparent().remove(old._p)
    for i, line in enumerate(lines):
        target = paragraph if i == 0 else shape.text_frame.add_paragraph()
        style = old_style.pPr
        if i and style is not None:
            target._p.insert(0, deepcopy(style))
        run = target.add_run()
        first_style = next((child.rPr for child in old_style.r_lst if child.rPr is not None), None)
        if first_style is not None:
            run._r.append(deepcopy(first_style))
        run.text = line
    return "used original first paragraph style for the revised line count"


def patch_deck(deck, plan, root, before, issues):
    changes = []
    pages = {index: entry for index, entry in enumerate(plan.get("slides", []), 1)}
    for edit in plan.get("edits", []):
        try:
            index = edit["slide"]
            if not 1 <= index <= len(deck.slides):
                raise ValueError(f"Slide {index} not found")
            slide = deck.slides[index - 1]
            operation = edit["op"]
            change = {"slide": index, "op": operation, "reason": edit.get("reason", "")}
            if operation == "notes":
                original = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""
                if "old_text" in edit and original != edit["old_text"]:
                    raise ValueError("Speaker notes differ from the inspected original")
                anchors = [source_anchor(root, item) for item in edit.get("sources", [])]
                if not set_notes(slide, edit, anchors):
                    raise ValueError("Provide notes text and a notes-body placeholder")
                change.update(before=original, after=slide.notes_slide.notes_text_frame.text)
            elif operation == "insert_visual":
                visual = edit["visual"]
                if "box" not in visual:
                    raise ValueError("Insert visual with an explicit box")
                info = put_visual(slide, visual, region(deck, *visual["box"]), root,
                                  before, issues, edit.get("language", "en"), True)
                change.update(after=info)
            else:
                target = next((shape for shape in slide.shapes
                               if shape.shape_id == edit.get("shape_id")), None)
                if target is None:
                    raise ValueError(f"Shape {edit.get('shape_id')} not found")
                change["shape_id"] = target.shape_id
                if operation == "replace_text":
                    change["before"] = target.text
                    change["formatting"] = update_text(target, edit["text"], edit["old_text"],
                                                       target.shape_id)
                    change["after"] = target.text
                elif operation == "move":
                    if box(target) != edit["old_box_emu"]:
                        raise ValueError("Shape differs from the inspected original geometry")
                    change["before"] = box(target)
                    target.left, target.top, target.width, target.height = region(deck, *edit["box"])
                    change["after"] = box(target)
                else:
                    raise ValueError(f"Unsupported edit operation: {operation}")
            changes.append(change)
        except Exception as exc:
            issues.append(f"Edit {edit.get('slide')} {edit.get('op')}: {type(exc).__name__}: {exc}")
    return changes, pages


def clean_text(text):
    return "".join(ch for ch in unicodedata.normalize("NFKC", text).casefold()
                   if ch.isalnum())


def verify_render(pdf_path, deck, slides, issues):
    import fitz
    with fitz.open(pdf_path) as document:
        if len(document) != len(deck.slides):
            issues.append(f"Render has {len(document)} pages, expected {len(deck.slides)}")
        for number, (page, row, slide) in enumerate(zip(document, slides, deck.slides), 1):
            actual = clean_text(page.get_text())
            checks = [row.get("title", "")]
            checks.extend(row.get("body", []))
            missing = [text for text in checks if len(clean_text(text)) >= 6
                       and clean_text(text) not in actual]
            if missing:
                issues.append({"slide": number, "render_text_review": missing,
                               "note": "Text extraction differs. Inspect PDF for clipping, glyphs or order."})
            bad = []
            for shape in slide.shapes:
                if shape.is_placeholder and not shape.has_table and not shape.has_chart:
                    if shape.has_text_frame and not shape.text.strip():
                        continue
                x, y, w, h = box(shape)
                tolerance = EMU_PER_PT * 4
                if min(x, y) < -tolerance or x + w > deck.slide_width + tolerance or y + h > deck.slide_height + tolerance:
                    bad.append(shape.shape_id)
            if bad:
                issues.append({"slide": number, "shapes_outside_page": bad})


def page_metadata(index, entry, slide, root, issues, layout=None):
    anchors = []
    for source in entry.get("sources", []):
        try:
            anchors.append(source_anchor(root, source))
        except Exception as exc:
            issues.append(f"Slide {index} source: {exc}")
    if not anchors:
        issues.append(f"Slide {index} has no verified source file and locator")
    title_shape = slide.shapes.title
    title = entry.get("title", title_shape.text if title_shape is not None else "")
    body = entry.get("body", [])
    if isinstance(body, str):
        body = [body]
    return {"slide": index, "slide_id": slide.slide_id, "title": title,
            "role": entry.get("role"), "claim": entry.get("claim", title),
            "body": body, "sources": anchors, "source_slide": entry.get("source_slide"),
            "notes": entry.get("notes"), "transition": entry.get("transition"),
            "seconds": entry.get("seconds"), "spoken": entry.get("spoken", True),
            "uncertainty": entry.get("uncertainty", []), "format": layout or
            {"layout": slide.slide_layout.name, "part": str(slide.slide_layout.part.partname)}}


def timed_review(plan, pages, issues):
    target = plan.get("duration_seconds")
    running = 0
    rows = []
    for row in pages:
        seconds = row.get("seconds")
        if not row["spoken"]:
            if seconds not in (None, 0):
                issues.append(f"Backup slide {row['slide']} has spoken time")
            continue
        if not isinstance(seconds, int) or isinstance(seconds, bool) or seconds <= 0:
            issues.append(f"Slide {row['slide']} needs positive integer seconds")
            continue
        rows.append({"slide": row["slide"], "start_s": running, "end_s": running + seconds,
                     "seconds": seconds, "transition": row["transition"]})
        running += seconds
    reserve = plan.get("reserve_seconds", 0)
    if not isinstance(reserve, int) or isinstance(reserve, bool) or reserve < 0:
        issues.append("Reserve seconds must be a nonnegative integer")
        reserve = 0
    if not isinstance(target, int) or target <= 0 or running + reserve != target:
        issues.append(f"Talk timing mismatch: {running} slide seconds + {reserve} reserve != {target}")
    if not plan.get("audience") or not plan.get("goal"):
        issues.append("Audience and presentation goal need to be specified")
    return {"target_seconds": target, "spoken_seconds": running, "reserve_seconds": reserve,
            "audience": plan.get("audience"), "goal": plan.get("goal"), "pages": rows}


def verify_qa(plan, pages, root, issues):
    prepared = []
    for item in plan.get("qa", []):
        row = dict(item)
        refs = row.get("slides", [])
        if not refs or any(not isinstance(i, int) or not 1 <= i <= len(pages) for i in refs):
            issues.append(f"Invalid Q&A slide references: {item.get('question')}")
        try:
            row["sources"] = [source_anchor(root, src) for src in row.get("sources", [])]
        except Exception as exc:
            issues.append(f"Q&A source: {exc}")
        if not row.get("answer") or not row.get("boundary") or not row.get("sources"):
            issues.append(f"Q&A needs an answer, boundary and source: {item.get('question')}")
        prepared.append(row)
    return prepared


def comparable_parts(path, output_path, selected, before, output_deck):
    base = archive_hashes(path, TEMPLATE_PARTS + SLIDE_PARTS)
    after = archive_hashes(output_path, TEMPLATE_PARTS + SLIDE_PARTS)
    allowed = {str(before.slides[i - 1].part.partname).lstrip("/") for i in selected}
    allowed.update(str(output_deck.slides[i - 1].part.partname).lstrip("/") for i in selected)
    for i in selected:
        for deck in (before, output_deck):
            slide = deck.slides[i - 1]
            if slide.has_notes_slide:
                allowed.add(str(slide.notes_slide.part.partname).lstrip("/"))
    for part in list(allowed):
        path_part = Path(part)
        allowed.add((path_part.parent / "_rels" / (path_part.name + ".rels")).as_posix())
    unexpected = [name for name in sorted(set(base) | set(after))
                  if base.get(name) != after.get(name) and name not in allowed]
    return {"compared_files": len(set(base) | set(after)), "expected_change_parts": sorted(allowed),
            "unexpected_changes": unexpected}


def save_deck(deck, out):
    path = out / "deck.pptx"
    tmp = out / ".deck.pptx.tmp"
    deck.save(tmp)
    tmp.replace(path)
    return path


def build(plan, root, work, out):
    import pptx
    mode = plan["mode"]
    if mode not in {"create", "edit", "adapt", "timed"}:
        raise ValueError(f"Unknown mode: {mode}")
    issues = list(plan.get("uncertainty", []))
    required_start = mode in {"edit", "adapt"}
    template = local(root, plan["template"]) if plan.get("template") else None
    start = local(root, plan["starting_deck"]) if plan.get("starting_deck") else None
    if required_start and start is None:
        raise ValueError(f"{mode} needs the actual starting deck")
    if mode == "adapt" and template is None:
        raise ValueError("Adaptation requires the actual target template")
    baseline = open_deck(start) if start else None
    if mode == "edit":
        deck = open_deck(start)
    elif template:
        deck = open_deck(template)
        remove_demo_slides(deck)
    else:
        deck = pptx.Presentation()
        deck.slide_width, deck.slide_height = SLIDE_W, SLIDE_H
        remove_demo_slides(deck)
    entries = plan.get("slides", [])
    pages = []
    if mode == "edit":
        changes, edit_pages = patch_deck(deck, plan, root, baseline, issues)
        selected = {change["slide"] for change in changes}
        if not changes:
            issues.append("No edit operation applied")
        for index, slide in enumerate(deck.slides, 1):
            entry = edit_pages.get(index, {})
            if not entry.get("sources"):
                entry["sources"] = [{"file": plan["starting_deck"], "locator": f"slide {index}"}]
            pages.append(page_metadata(index, entry, slide, root, issues))
    else:
        changes = []
        for index, entry in enumerate(entries, 1):
            try:
                if mode == "adapt":
                    origin = entry.get("source_slide")
                    if not isinstance(origin, int) or not 1 <= origin <= len(baseline.slides):
                        issues.append(f"Slide {index} needs a valid starting-slide mapping")
                    else:
                        entry.setdefault("sources", []).append(
                            {"file": plan["starting_deck"], "locator": f"slide {origin}"})
                slide, layout = project_new_slide(deck, entry, root, baseline, bool(template), issues)
                row = page_metadata(index, entry, slide, root, issues, layout)
                if not set_notes(slide, entry, row["sources"]):
                    issues.append(f"Slide {index} has no usable speaker notes")
                pages.append(row)
                changes.append({"slide": index, "op": "adapt" if mode == "adapt" else "create",
                                "source_slide": row["source_slide"], "title": row["title"],
                                "layout": layout["layout"], "deviations": layout["deviations"],
                                "reason": entry.get("reason", "")})
            except Exception as exc:
                if len(deck.slides) > len(pages):
                    orphan = deck.slides._sldIdLst[-1]
                    deck.part.drop_rel(orphan.rId)
                    deck.slides._sldIdLst.remove(orphan)
                issues.append(f"Slide {index}: {type(exc).__name__}: {exc}")
    if not len(deck.slides):
        raise ValueError(f"No valid slides produced: {issues}")
    expected_count = plan.get("slide_count")
    if expected_count is not None and expected_count != len(deck.slides):
        issues.append(f"PPTX has {len(deck.slides)} slides, expected {expected_count}")
    path = save_deck(deck, out)
    reopened = open_deck(path)
    template_ref = start if mode == "edit" else template
    template_record = {"file": (template_ref.relative_to(root).as_posix() if template_ref else None),
                       "size_emu": [reopened.slide_width, reopened.slide_height],
                       "version": digest(template_ref.read_bytes()) if template_ref else None,
                       "per_slide": [row["format"] for row in pages]}
    if template_ref:
        prior = archive_hashes(template_ref, TEMPLATE_PARTS)
        current = archive_hashes(path, TEMPLATE_PARTS)
        different = [name for name, hashed in sorted(prior.items()) if current.get(name) != hashed]
        added = sorted(set(current) - set(prior))
        template_record.update(master_layout_theme_parts=len(prior), changed_parts=different,
                               added_parts=added)
        if different:
            issues.append({"template_parts_review": different})
    version = {"python": sys.version.split()[0], "python_pptx": pptx.__version__,
               "mode": mode, "deck_sha256": digest(path.read_bytes()), "slide_count": len(deck.slides)}
    extra_files = ["slide-map.json", "run-report.json", "change-log.json"]
    if start:
        version["starting_deck_sha256"] = digest(start.read_bytes())
        baseline_copy = work / "starting-deck.pptx"
        shutil.copyfile(start, baseline_copy)
        try:
            baseline_render = render(baseline_copy, work / "before", work, "before")
            version["baseline_pdf_in_work"] = f"before/{baseline_render['pdf']}"
            if mode == "edit":
                shutil.copyfile(work / "before" / baseline_render["pdf"],
                                out / "before.pdf")
                extra_files.append("before.pdf")
        except Exception as exc:
            issues.append(f"Starting deck render: {exc}")
    if mode == "edit":
        scope = comparable_parts(start, path, selected, baseline, reopened)
        version["scope_check"] = scope
        if scope["unexpected_changes"]:
            issues.append({"outside_edit_scope": scope["unexpected_changes"]})
        for change in changes:
            part = reopened.slides[change["slide"] - 1].part
            change["slide_part"] = str(part.partname).lstrip("/")
    timing = timed_review(plan, pages, issues) if mode == "timed" or plan.get("duration_seconds") else {}
    qa = verify_qa(plan, pages, root, issues)
    if mode == "timed" and not qa:
        issues.append("No evidence-linked Q&A prepared")
    if timing or qa:
        save(out / "talk-plan.json", {"timing": timing, "qa": qa,
                                     "tradeoffs": plan.get("tradeoffs", [])})
        extra_files.append("talk-plan.json")
    rendered = {}
    previews = []
    try:
        rendered = render(path, out, work)
        previews = [rendered["pdf"], *rendered["png_files"]]
        verify_render(out / rendered["pdf"], reopened, pages, issues)
    except Exception as exc:
        issues.append(f"Deck rendering: {type(exc).__name__}: {exc}")
    save(out / "slide-map.json", {"slides": pages})
    save(out / "change-log.json", {"changes": changes})
    save(out / "run-report.json", {"render": rendered, "version": version,
                                  "template": template_record, "uncertainty": issues})
    sources = [dict(anchor, slide=row["slide"]) for row in pages for anchor in row["sources"]]
    return complete(
        out, path.name, previews, sources, changes, issues, extra_files=extra_files,
        page_evidence=pages, slides=pages, slide_count=len(deck.slides),
        notes=[{"slide": row["slide"], "notes": slide.notes_slide.notes_text_frame.text}
               for row, slide in zip(pages, reopened.slides) if slide.has_notes_slide
               and slide.notes_slide.notes_text_frame is not None],
        pdf=rendered.get("pdf"), preview_png=next(iter(rendered.get("png_files", [])), None),
        preview_pngs=rendered.get("png_files", []), render_record=rendered,
        version_record=version, template_record=template_record,
        timing=timing, qa=qa, audience=plan.get("audience"), duration_seconds=plan.get("duration_seconds"),
        goal=plan.get("goal"),
    )


def finish(root, work, out, report):
    for alias, original in CONTENT_NAMES.items():
        if original in report:
            report.setdefault(alias, report[original])
    finalize(root, work, out, report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("inspect", "preview", "build", "finalize"))
    parser.add_argument("--input", type=Path, default=Path("/input"))
    parser.add_argument("--work", type=Path, default=Path("/app/work"))
    parser.add_argument("--out", type=Path, default=Path("/app/output"))
    parser.add_argument("--file")
    parser.add_argument("--page", type=int, default=1)
    args = parser.parse_args()
    root, work, out = (path.resolve() for path in (args.input, args.work, args.out))
    if args.action == "inspect":
        inventory(root, work)
        describe_office(root, work)
        print(f"Inspect {work / 'slide-inventory.json'} for actual masters, layouts and slides")
        return
    if args.action == "preview":
        if not args.file:
            parser.error("--file is required for preview")
        preview_source(root, work, args.file, args.page)
        return
    if args.action == "build":
        out.mkdir(parents=True, exist_ok=True)
        work.mkdir(parents=True, exist_ok=True)
        try:
            report = build(load(work / "plan.json"), root, work, out)
        except Exception as exc:
            report = {"status": "partial", "sources": [], "artifacts": [], "change_log": [],
                      "uncertainty": [f"{type(exc).__name__}: {exc}"]}
            if (out / "deck.pptx").exists():
                report["editable_source"] = "deck.pptx"
                report["artifacts"].append("deck.pptx")
        save(work / "built.json", report)
    else:
        report = load(work / "built.json")
    finish(root, work, out, report)


if __name__ == "__main__":
    main()
