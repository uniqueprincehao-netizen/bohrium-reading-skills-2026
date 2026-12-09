---
name: scientific-schematic
description: "Create or edit a scientific relationship schematic from supplied notes, papers, diagrams and tables. Use for 科研示意图生成与编辑, evidence-linked concept and process diagrams, and source-preserving SVG revisions with PDF/PNG exports."
---

# 科研示意图生成与编辑

Use the actual work order. Read /input/task.md and /input/case.json, including case_id, output_contract, target size and export constraints. Work in /app/work and deliver in /app/output. Keep the original materials intact. Resolve the installed Skill directory first. The official Harness mounts it under /skills/weekly-skill.

## Read sources and model the figure

1. Run `python /skills/weekly-skill/scripts/diagram.py inspect`. Open the actual files listed in inventory.json. For PDFs use the extracted page text to locate candidate passages, then render the relevant page to verify captions, labels, legends and visual relations. For a scan use OCR as a search aid and check the rendering. Record a page or section, figure and panel, table row, or text line for each critical item.
2. Read the edit instructions against the actual starting artifact. For each element record its observed label, scope, direction, category and anchor. Distinguish containment, association, directional information, activation, inhibition and inferred relations. Preserve both endpoints, polarity, units and condition specificity. Mark ambiguity explicitly and omit unsupported links. Use parallel panels when different conditions would otherwise be conflated.
3. Make a compact graph specification in /app/work/plan.json. Use stable element IDs and attach source anchors to nodes, edges, regions and changed objects. Match source categories to legend entries and preserve original scales unless the work order explicitly changes them. Place nodes before assigning routes. Keep links outside unrelated nodes and labels. Use via and label_xy to resolve crossings. Use the required dimensions, language and typography. Check installed fonts before choosing one.
4. For SVG edits, identify elements by actual XML ID. Use edit mode for text or attribute changes. Keep the original groups, layers, styles and shapes. If edits require more operations, make the narrow change directly on a working SVG copy and compare untargeted objects by ID, geometry and style before export. For layered non-SVG inputs use the format's native editor when available and retain the editable master. A flattened reference can guide a reconstruction, with reconstructed parts recorded explicitly.
5. Run `python /skills/weekly-skill/scripts/diagram.py build`. Open both PNG and PDF. Review direction, polarity, labels, margins, legend correspondence, missing glyphs and empty regions at output size. For an edit compare baseline.png with the refreshed view and check the before/after record against the target instructions. Revise and rerun when needed.

## Deliver

Supply editable source, preview files, figure-map.json, and result.json. The builder reads the original contract. Put explicitly keyed case-specific fields in /app/work/fields.json and use the finalize action to merge valid values. If the task calls for a different editor or artifact structure, generate the actual artifacts directly and write /app/output/result.json using the case's original fields and types. Verify that every name in the result resolves to a real output file. Document missing inputs, unresolved claims or limitations of the export and retain useful partial artifacts. Use [README.md](README.md) for invocation and [examples](examples) for a synthetic input.

Review biological materials within applicable biosafety boundaries. Use source descriptions at a safe level and record any scope limitations.
