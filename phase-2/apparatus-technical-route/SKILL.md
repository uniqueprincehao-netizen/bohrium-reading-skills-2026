---
name: apparatus-technical-route
description: "实验装置图与技术路线图. Produce an editable SVG with source ports, distinct material and signal paths, interface labels, and route endpoints, and render real PDF and PNG previews."
---

# 实验装置图与技术路线图

Read /input/task.md and /input/case.json. Check source paths, target constraints, output_contract and case_id. Use /app/work and /app/output. Locate the installed skill, normally under /skills/weekly-skill. Run python /skills/weekly-skill/scripts/diagram.py inspect and inspect the original files. For PDFs confirm figures, exact qualifiers and text against the page view. Record source file and page, table cell, panel or line positions.

Start with an assembly and interface inventory from the parts list, diagram and methods. Separate spatial membership, structural coupling, material routes, energy routes and data/control arrows. Use labeled ports on the relevant edge of each component, point connectors at the true interface, and trace every branch to its sink, return or stated endpoint. Use start_xy/end_xy and via for explicit port coordinates and elbow turns. Record component quantities, dimensions, units and whether the schematic is to scale. For a technical route use numbered stages, decision branches, milestones and merge points only where supported. Validate branch directions and part labels against the original work order. Retain any relevant setup geometry and note missing or conflicting information in the map.

Write plan.json in /app/work using the interface in README.md. Assign every critical entity, region, connector, chart and edited object a stable ID and at least one source anchor. Use a source-preserving edit when called for. Compare before and after on identical scales and audit all untargeted elements. Use native editing and renderers where a requested format needs them. Run python /skills/weekly-skill/scripts/diagram.py build. Inspect the actual PDF and PNG for missing markers, clipping, font substitution, color legend consistency and readable label sizes. Fix problems in the draft and render again. Preserve real, useful partial artifacts and explain limits if input or tools are missing.

Return actual editable output, SVG ID map, PNG, PDF, sources and change records. Use the original case_id and output_contract in /app/output/result.json. Fill case-specific contract fields with actual values in /app/work/fields.json, then run finalize. If the task uses a different source format or renderer, write compliant outputs directly and check their formats and paths. See the [synthetic example](examples) and [invocation instructions](README.md).
