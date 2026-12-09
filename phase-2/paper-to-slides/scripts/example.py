"""Create and exercise invented slide cases. All material is synthetic."""
from copy import deepcopy
from pathlib import Path
import argparse

from pptx import Presentation
from pptx.util import Inches

from core import save

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("create", "edit", "adapt", "timed"))
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    mode = args.mode
    root = args.directory.resolve()
    material = root / "input"
    work = root / "work"
    material.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    contract = {"editable_file": "string", "page_evidence": "array", "exports": "array",
                "render_record": "object", "version_record": "object", "change_log": "array"}
    if mode == "timed":
        contract.update(timing="object", qa="array")
    if mode == "adapt":
        contract["template_record"] = "object"
    save(material / "case.json", {"case_id": f"synthetic-slide-{mode}", "output_contract": contract})
    (material / "task.md").write_text("Synthetic demonstration only. Make a two-slide report.\n",
                                      encoding="utf-8")
    (material / "study.md").write_text(
        "# Bench drying\n\n"
        "## Design\nTwo inert materials were weighed after 30 min with the same apparatus.\n\n"
        "## Result\nThe two measured mass losses were 4 mg and 7 mg.\n\n"
        "## Limits\nThis was one run, so reproducibility is unknown.\n", encoding="utf-8")
    (material / "values.csv").write_text("Material,Mass loss (mg)\nA,4\nB,7\n", encoding="utf-8")
    template = Presentation()
    template.slide_width = Inches(13.333)
    template.slide_height = Inches(7.5)
    template.save(material / "target-layout.pptx")
    start = Presentation()
    start_slide = start.slides.add_slide(start.slide_layouts[0])
    start_slide.shapes.title.text = "Bench drying test"
    start_slide.placeholders[1].text = "Single run at 30 min"
    start_slide.notes_slide.notes_text_frame.text = "Protocol remained constant."
    second = start.slides.add_slide(start.slide_layouts[1])
    second.shapes.title.text = "Drying results"
    second.placeholders[1].text = "Two masses in mg"
    second.notes_slide.notes_text_frame.text = "Keep this note when editing the title."
    start.save(material / "starting.pptx")
    design = {"file": "study.md", "locator": "§ Design",
              "quote": "Two inert materials were weighed after 30 min"}
    result = {"file": "study.md", "locator": "§ Result",
              "quote": "The two measured mass losses were 4 mg and 7 mg."}
    limit = {"file": "study.md", "locator": "§ Limits",
             "quote": "This was one run, so reproducibility is unknown."}
    dataset = {"file": "values.csv", "locator": "rows 1–2, Mass loss (mg)"}
    first = {"role": "cover", "title": "Bench drying test", "body": ["Single run at 30 min"],
             "notes": "Introduce the two materials and explain why the weighing time was held constant.",
             "sources": [design]}
    comparison = {"role": "result", "title": "Mass loss after 30 min",
                  "body": ["Material B lost 7 mg", "Material A lost 4 mg"],
                  "notes": "Explain that the measured difference comes from a single run. Ask whether repeats would preserve the difference.",
                  "sources": [result, dataset, limit],
                  "visuals": [{"kind": "table", "file": "values.csv", "columns": ["Material", "Mass loss (mg)"],
                               "box": [0.57, 0.32, 0.34, 0.32], "caption": "Measured mass loss"}],
                  "slots": {"body_box": [0.07, 0.27, 0.46, 0.55]}}
    plan = {"mode": mode, "slide_count": 2, "slides": [first, comparison],
            "template": "target-layout.pptx"}
    if mode in {"edit", "adapt"}:
        plan["starting_deck"] = "starting.pptx"
        for index, slide in enumerate(plan["slides"], 1):
            slide["source_slide"] = index
    if mode == "edit":
        del plan["template"]
        plan["edits"] = [{"slide": 2, "op": "replace_text", "shape_id": second.shapes.title.shape_id,
                          "old_text": "Drying results", "text": "Mass loss after 30 min",
                          "reason": "State the endpoint directly."}]
        comparison["body"] = ["Two masses in mg"]
        comparison.pop("visuals")
    if mode == "timed":
        plan.update(audience="lab colleagues", goal="Explain the two measurements and their limits",
                    duration_seconds=60, reserve_seconds=5,
                    qa=[{"question": "Does the experiment establish repeatability?",
                         "answer": "Repeatability remains unknown after one run.",
                         "boundary": "Evidence concerns the observed run.",
                         "slides": [2], "sources": [limit]}])
        first.update(seconds=20, transition="Connect the timing control to the mass comparison.")
        comparison.update(seconds=35)
    save(work / "plan.json", plan)

if __name__ == "__main__":
    main()
