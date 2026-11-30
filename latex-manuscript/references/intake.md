# Intake: read the case before touching a file

Source of truth: `/input/case.json` and `/input/task.md`, then the material they name.
Read the actual files; never assume content from a label or a filename.

## What to pull out (write it into your working notes, 5–10 lines)

| item | where | why it matters |
|---|---|---|
| `case_id` | `case.json` → `case_id` / `id` | must be echoed in `result.json` |
| action | task text: generate / rewrite / proofread / restructure / migrate | decides the workflow (repair loop vs writing) |
| audience & genre | task text | a reviewer, a journal, a class; article, report, thesis, slides |
| hard constraints | task text, template files | engine named ("compile with XeLaTeX"), template name, language, page/word limit, sections required |
| output contract | `lex.py contract /input/case.json` | every field must appear in `result.json`, non-empty |
| materials | `/input/**` | .tex sources, .bib, figures, template (.cls/.sty/.bst), a PDF or text "fact sheet" |
| scoring evidence named by the task | task text | e.g. "keep a change record", "cite sources for numbers" — produce them explicitly |

`case.json` shapes vary. `lex.py contract` searches for `output_contract` /
`outputContract` / `outputs` / `deliverables` at any depth and accepts a dict
(field → description) or a list (names, or objects with `name`/`field`/`id`). If it
finds no contract, the deliverables are whatever `task.md` asks for: create
`result.json` with those items as fields.

## Material inventory checklist

Run `lex.py scan ROOT` after copying inputs to `/app/work/<case_id>/` and confirm:

- one main file (has `\documentclass`); if several, the task or template says which —
  otherwise the one not `\input` by any other.
- engine hint: magic comment `% !TEX program`, class (`ctex*` → xelatex), packages
  (`fontspec`, `xeCJK` → xelatex), CJK text with no CJK package → xelatex + ctex.
- template family and required fields (`references/build.md#templates`).
- bibliography: `\bibliography{}` (bibtex) or `\addbibresource{}` (biber); the `.bib` exists;
  cited keys exist in it.
- figures and `\input` targets exist.
- a supplied PDF/text as the fact base: extract text (`pdftotext`, PyMuPDF, or the
  provided text layer) and build `SOURCES.md` **before** writing a sentence.

## When the inputs conflict or are incomplete

1. Template rule vs author text (e.g. template demands `\journal{}`, author left it blank):
   fill the field from the material if it states the venue; otherwise insert a visible
   placeholder `\journal{[venue to be confirmed]}` and list it in `uncertainties`.
2. Task asks for a change that would alter a stated number/claim: do not alter facts.
   Record the request and the reason in `uncertainties`.
3. A cited source is not in the `.bib` and its metadata is not in the material: keep the
   `\cite`, record the key in `uncertainties` (the gate accepts that), never invent an entry.
4. A figure file is missing: insert a labelled placeholder box and record it.
5. The template `.cls` itself is missing: this cannot be worked around honestly —
   `status: "failed"` (or `partial` if the rest is delivered), with `kpsewhich` output.

## Budget plan (64 requests / 900 s)

| step | calls | notes |
|---|---|---|
| 1 intake + contract | 1–2 | one combined shell call |
| 2 doctor + scan + audit | 1 | one combined shell call |
| 3 repair rounds | 2–10 | edit, then build; batch all fixes per round |
| 4 writing | 0–3 | only for generate/rewrite cases |
| 5 deliver + verify | 2–3 | |
| reserve | rest | if a round changes nothing, stop looping and record |
