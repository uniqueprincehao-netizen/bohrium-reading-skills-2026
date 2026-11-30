#!/usr/bin/env python3
"""export.py — 把 work/draft.md 导出为 .tex / .docx（无第三方依赖，纯标准库）。

用法:
  python3 export.py --src work/draft.md --out /app/output/draft.docx --format docx
  python3 export.py --src work/draft.md --out /app/output/draft.tex --format tex
  python3 export.py --src work/draft.md --out /app/output/draft.md  --format md   # 直通

用途:
  任务的 output_contract 要求 docx/tex 时，用它把同一份正文换壳，避免为了格式重写内容。
  markdown 始终是唯一内容源（single source of truth），导出物只是视图。

限制（写进 limits）:
  * docx 为最小 OOXML：标题/正文/编号列表/段落，不含参考文献域、交叉引用与自动编号域。
  * tex 用 article（中文自动切 ctexart），不含期刊模板；需要特定期刊样式时替换导言区。
  * 不生成 PDF：PDF 预览交给平台的 latex-compiler / office-renderer。
"""
from __future__ import annotations

import argparse
import re
import sys
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path

CJK = re.compile(r"[\u4e00-\u9fff]")

DOCX_CT = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
</Types>"""

DOCX_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""

DOCX_DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""

DOCX_STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:docDefaults><w:rPrDefault><w:rPr>
<w:rFonts w:ascii="Times New Roman" w:eastAsia="SimSun" w:hAnsi="Times New Roman"/><w:sz w:val="22"/></w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="320" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>
<w:pPr><w:spacing w:before="240" w:after="120"/><w:outlineLvl w:val="0"/></w:pPr>
<w:rPr><w:b/><w:sz w:val="32"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/>
<w:pPr><w:spacing w:before="200" w:after="100"/><w:outlineLvl w:val="1"/></w:pPr>
<w:rPr><w:b/><w:sz w:val="26"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading3"><w:name w:val="heading 3"/><w:basedOn w:val="Normal"/>
<w:pPr><w:spacing w:before="160" w:after="80"/><w:outlineLvl w:val="2"/></w:pPr>
<w:rPr><w:b/><w:i/><w:sz w:val="24"/></w:rPr></w:style>
</w:styles>"""


def xml_escape(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
             .replace('"', "&quot;"))


def parse_md(text: str) -> list[tuple[str, str]]:
    """→ [('h1|h2|h3|p|li', content)]，忽略 HTML 注释与空行。"""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    blocks: list[tuple[str, str]] = []
    buf: list[str] = []

    def flush():
        if buf:
            blocks.append(("p", " ".join(x.strip() for x in buf if x.strip())))
            buf.clear()

    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            flush()
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            flush()
            lvl = min(len(m.group(1)), 3)
            blocks.append((f"h{lvl}", m.group(2).strip()))
            continue
        m = re.match(r"^\s*(\d{1,2})[.)]\s+(.*)$", line)
        if m:
            flush()
            blocks.append(("oli", m.group(2).strip()))
            continue
        m = re.match(r"^\s*\[\d{1,3}\]\s+", line)
        if m:
            flush()
            blocks.append(("ref", line.strip()))
            continue
        m = re.match(r"^\s*[-*]\s+(.*)$", line)
        if m:
            flush()
            blocks.append(("uli", m.group(1).strip()))
            continue
        buf.append(line)
    flush()
    return [b for b in blocks if b[1]]


def to_docx(blocks: list[tuple[str, str]], out: Path) -> None:
    parts = []
    counter = 0
    for kind, content in blocks:
        if kind == "oli":
            counter += 1
            content = f"{counter}. {content}"
        elif kind == "uli":
            counter = 0
            content = "• " + content
        else:
            counter = 0
        txt = xml_escape(content)
        if kind.startswith("h"):
            style = f"Heading{kind[1]}"
            parts.append(f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr>'
                         f'<w:r><w:t xml:space="preserve">{txt}</w:t></w:r></w:p>')
        elif kind in ("oli", "uli"):
            parts.append('<w:p><w:pPr><w:ind w:left="420" w:hanging="210"/></w:pPr>'
                         f'<w:r><w:t xml:space="preserve">{txt}</w:t></w:r></w:p>')
        else:
            parts.append(f'<w:p><w:r><w:t xml:space="preserve">{txt}</w:t></w:r></w:p>')
    body = "".join(parts)
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           f"<w:body>{body}<w:sectPr><w:pgSz w:w=\"11906\" w:h=\"16838\"/>"
           '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/></w:sectPr>'
           "</w:body></w:document>")
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", DOCX_CT)
        z.writestr("_rels/.rels", DOCX_RELS)
        z.writestr("word/_rels/document.xml.rels", DOCX_DOC_RELS)
        z.writestr("word/styles.xml", DOCX_STYLES)
        z.writestr("word/document.xml", doc)


TEX_SPECIAL = {"%": r"\%", "&": r"\&", "_": r"\_", "#": r"\#", "$": r"\$",
               "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}


UNIT = re.compile(r"(\d)\s+(ms|μs|us|ns|s|sec|min|h|km|kg|GB|MB|dB|%|‰)(?![\w])")


def tex_escape(s: str) -> str:
    out = []
    for ch in s:
        out.append(TEX_SPECIAL.get(ch, ch))
    txt = "".join(out)
    return UNIT.sub(r"\1~\2", txt)  # 数值与单位之间用不断行空格


def to_tex(blocks: list[tuple[str, str]], out: Path, zh: bool) -> None:
    lines = ["% generated by intro-related-work/export.py — 内容源为 draft.md",
             "\\documentclass[11pt]{ctexart}" if zh else "\\documentclass[11pt]{article}",
             "\\usepackage{geometry}", "\\geometry{a4paper,margin=2.5cm}",
             "\\usepackage{enumitem}", "\\setlist{nosep,leftmargin=1.6em}",
             "\\begin{document}", ""]
    i, n = 0, len(blocks)
    while i < n:
        kind, content = blocks[i]
        if kind in ("oli", "uli"):
            env = "enumerate" if kind == "oli" else "itemize"
            lines.append(f"\\begin{{{env}}}")
            while i < n and blocks[i][0] == kind:
                lines.append("\\item " + tex_escape(blocks[i][1]))
                i += 1
            lines.append(f"\\end{{{env}}}")
            lines.append("")
            continue
        if kind == "h1":
            lines += ["\\section*{" + tex_escape(content) + "}"]
        elif kind == "h2":
            lines += ["\\subsection*{" + tex_escape(content) + "}"]
        elif kind == "h3":
            lines += ["\\subsubsection*{" + tex_escape(content) + "}"]
        else:
            lines += [tex_escape(content), ""]
        i += 1
    lines += ["", "\\end{document}", ""]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="/app/work/draft.md")
    ap.add_argument("--out", required=True)
    ap.add_argument("--format", default=None, choices=[None, "docx", "tex", "md"])
    a = ap.parse_args()
    src, out = Path(a.src), Path(a.out)
    if not src.exists():
        print(f"[export] src not found: {src}", file=sys.stderr)
        return 2
    text = src.read_text(encoding="utf-8", errors="replace")
    fmt = a.format or out.suffix.lstrip(".").lower()
    if fmt == "md":
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    else:
        blocks = parse_md(text)
        if fmt == "docx":
            to_docx(blocks, out)
        elif fmt == "tex":
            to_tex(blocks, out, zh=bool(CJK.search(text)))
        else:
            print(f"[export] unsupported format: {fmt}", file=sys.stderr)
            return 2
    size = out.stat().st_size
    print(f"[export] {src.name} -> {out} ({fmt}, {size} bytes, blocks={len(parse_md(text))})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
