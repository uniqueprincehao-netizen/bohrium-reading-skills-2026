"""Output writers: the contract JSON, a human-readable markdown, jsonl, tables."""

from __future__ import annotations

import json
import os
import sys

import tables as tblmod

_LOG: list[str] = []


def reset_log():
    _LOG.clear()


def soft_warn(msg: str):
    _LOG.append(msg)
    sys.stderr.write(f"[pdfdoc][warn] {msg}\n")


def log_lines() -> list[str]:
    return list(_LOG)


def write_all(outdir, result, doc, want_pages=False):
    os.makedirs(outdir, exist_ok=True)
    os.makedirs(os.path.join(outdir, "tables"), exist_ok=True)

    with open(os.path.join(outdir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    with open(os.path.join(outdir, "blocks.jsonl"), "w", encoding="utf-8") as f:
        for b in result["blocks"]:
            f.write(json.dumps(b, ensure_ascii=False) + "\n")

    md = render_markdown(result)
    with open(os.path.join(outdir, "document.md"), "w", encoding="utf-8") as f:
        f.write(md)

    for i, t in enumerate(result["tables"]):
        name = f"table_{t['page']:03d}_{i:02d}.md"
        body = tblmod.table_to_markdown(t["grid"])
        head = (
            f"<!-- table pages={t['pages']} bbox={t['bbox']} "
            f"extracted_by={t['extracted_by']} confidence={t['confidence']} -->\n"
        )
        if t.get("caption"):
            head += f"**{t['caption']['text']}**\n\n"
        with open(os.path.join(outdir, "tables", name), "w", encoding="utf-8") as f:
            f.write(head + body + "\n")

    if want_pages:
        d = os.path.join(outdir, "pages")
        os.makedirs(d, exist_ok=True)
        for i in range(doc.page_count):
            doc[i].get_pixmap(dpi=110).save(os.path.join(d, f"page_{i+1:03d}.png"))


def _anchor(item, kind_note=""):
    return (
        f"<!-- p{item['page']} bbox={','.join(str(v) for v in item['bbox'])}"
        f"{kind_note} -->"
    )


def render_markdown(result):
    out = []
    d = result["document"]
    out.append(f"# {d.get('title') or result['input']['path']}\n")
    meta = [
        f"`{result['input']['path']}`",
        f"sha256 `{result['input']['sha256'][:16]}…`",
        f"{result['input'].get('pages')} pages",
        f"status **{result['status']}**",
    ]
    if d.get("authors"):
        meta.insert(1, d["authors"])
    out.append("> " + " · ".join(m for m in meta if m) + "\n")
    for r in result.get("status_reasons", []):
        out.append(f"> - {r}")
    out.append("")

    outline = {o["order"]: o for o in result["outline"]}
    table_by_order = {}
    for t in result["tables"]:
        table_by_order.setdefault(t["page"], []).append(t)
    eq_by_order = {e["order"]: e for e in result["equations"]}
    emitted_tables = set()

    for b in result["blocks"]:
        if b["kind"] in ("header", "footer"):
            continue
        order = b["order"]
        note = f" {b['extracted_by']}"
        if order in outline:
            o = outline[order]
            lvl = min(6, max(1, o["level"] + 1))
            title = (f"{o['number']} {o['title']}".strip()) if o["number"] else o["title"]
            out.append(_anchor(b, note))
            out.append("#" * lvl + " " + title + "\n")
            continue
        if order in eq_by_order:
            e = eq_by_order[order]
            out.append(_anchor(b, note))
            num = f"  ({e['equation_number']})" if e.get("equation_number") else ""
            out.append("$$\n" + (e.get("latex_like") or e["raw_text"]) + num + "\n$$\n")
            continue
        if b["kind"] == "table":
            continue  # tables are rendered from the table model, see below
        if b["kind"] == "figure":
            out.append(_anchor(b, note) + f"*[figure p{b['page']}]*\n")
            continue
        if b["kind"] == "caption":
            out.append(_anchor(b, note) + f"*{b['text']}*\n")
            continue
        if b["kind"] == "reference":
            out.append(_anchor(b, note) + b["text"] + "\n")
            continue
        out.append(_anchor(b, note))
        out.append(b["text"] + "\n")

    # tables, in page order, appended where the page first appears
    if result["tables"]:
        out.append("\n---\n\n## Tables\n")
        for i, t in enumerate(result["tables"]):
            key = (t["page"], id(t))
            out.append(
                f"<!-- table pages={t['pages']} bbox={t['bbox']} "
                f"extracted_by={t['extracted_by']} confidence={t['confidence']} -->"
            )
            if t.get("caption"):
                out.append(f"**{t['caption']['text']}** (p{t['caption']['page']})\n")
            out.append(tblmod.table_to_markdown(t["grid"]) + "\n")
            for w in t.get("warnings", []):
                out.append(f"> note: {w}")
            out.append("")

    out.append("\n---\n\n## Extraction notes\n")
    out.append(f"- order violations: {len(result['coverage'].get('order_violations', []))}")
    out.append(f"- text coverage: {result['coverage'].get('ratio')}")
    for w in result.get("warnings", []):
        out.append(f"- **{w['code']}**: {w['message']}")
    for c in result.get("cannot_determine", []):
        out.append(f"- cannot determine {c['item']}: {c['reason']}")
    return "\n".join(out) + "\n"
