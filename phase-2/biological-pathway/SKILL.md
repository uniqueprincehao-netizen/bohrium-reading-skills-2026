---
name: biological-pathway
description: "生物机制与通路图绘制. Produce an editable SVG with source evidence, named compartments, typed connectors, and editable biological entities, and render real PDF and PNG previews."
---

# 生物机制与通路图绘制

Read /input/task.md and /input/case.json. Check source paths, target constraints, output_contract and case_id. Use /app/work and /app/output. Locate the installed skill, normally under /skills/weekly-skill. Run python /skills/weekly-skill/scripts/diagram.py inspect and inspect the original files. For PDFs confirm figures, exact qualifiers and text against the page view. Record source file and page, table cell, panel or line positions.

Trace physiological cell and organism pathways to primary source figures, captions, methods and results. Assign each node the source entity type and retain the exact species, gene/protein distinction, complex composition, cell type and compartment. Keep separately evidenced contexts in separate panels. Only normalize aliases supported by the input. Place membrane or compartment boundaries visibly and route transport to its actual destination. A binding observation is an undirected binding edge, source-supported activation is an arrow and inhibition is a flat end. For modification name the observed modification and label the target or site only when explicitly supported. For proposed links use a distinct dashed route and label its support. Link each edge to an experiment or source locator with condition and evidence kind. Preserve source-limited claims and alternate explanations. Apply this workflow to non-dual-use biology.

Write plan.json in /app/work using the interface in README.md. Assign every critical entity, region, connector, chart and edited object a stable ID and at least one source anchor. Use a source-preserving edit when called for. Compare before and after on identical scales and audit all untargeted elements. Use native editing and renderers where a requested format needs them. Run python /skills/weekly-skill/scripts/diagram.py build. Inspect the actual PDF and PNG for missing markers, clipping, font substitution, color legend consistency and readable label sizes. Fix problems in the draft and render again. Preserve real, useful partial artifacts and explain limits if input or tools are missing.

Return actual editable output, SVG ID map, PNG, PDF, sources and change records. Use the original case_id and output_contract in /app/output/result.json. Fill case-specific contract fields with actual values in /app/work/fields.json, then run finalize. If the task uses a different source format or renderer, write compliant outputs directly and check their formats and paths. See the [synthetic example](examples) and [invocation instructions](README.md).
