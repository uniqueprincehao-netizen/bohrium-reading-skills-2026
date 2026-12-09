---
name: editable-graphical-abstract
description: "制作可编辑的科研图形摘要. Produce an editable SVG with an evidence-linked panel sequence and editable measurements tied to the actual data table, and render real PDF and PNG previews."
---

# 制作可编辑的科研图形摘要

Read /input/task.md and /input/case.json. Check source paths, target constraints, output_contract and case_id. Use /app/work and /app/output. Locate the installed skill, normally under /skills/weekly-skill. Run python /skills/weekly-skill/scripts/diagram.py inspect and inspect the original files. For PDFs confirm figures, exact qualifiers and text against the page view. Record source file and page, table cell, panel or line positions.

Develop one visual storyline from the material: question, method, central result and conclusion. Assign each panel one claim and source. Show the baseline or comparator when required. Keep results tied to conditions, units, populations and uncertainty. Use actual figures or crop paths for central evidence, and keep editable text, labels, arrows and quantitative marks. For a compact nonnegative comparison from an actual CSV/TSV table use measurements. Explicitly specify categories, value_column, category_column, unit and file so the bars read the table directly and leave row-level evidence. Reuse color and visual encoding consistently, label the scale, preserve any relevant proportions or spatial relations and reserve the caption for details that do not belong in the main view.

Write plan.json in /app/work using the interface in README.md. Assign every critical entity, region, connector, chart and edited object a stable ID and at least one source anchor. Use a source-preserving edit when called for. Compare before and after on identical scales and audit all untargeted elements. Use native editing and renderers where a requested format needs them. Run python /skills/weekly-skill/scripts/diagram.py build. Inspect the actual PDF and PNG for missing markers, clipping, font substitution, color legend consistency and readable label sizes. Fix problems in the draft and render again. Preserve real, useful partial artifacts and explain limits if input or tools are missing.

Return actual editable output, SVG ID map, PNG, PDF, sources and change records. Use the original case_id and output_contract in /app/output/result.json. Fill case-specific contract fields with actual values in /app/work/fields.json, then run finalize. If the task uses a different source format or renderer, write compliant outputs directly and check their formats and paths. See the [synthetic example](examples) and [invocation instructions](README.md).
