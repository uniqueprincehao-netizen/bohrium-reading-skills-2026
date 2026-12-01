---
name: latex-manuscript
description: >-
  Write, repair, format and compile LaTeX manuscripts that must build cleanly under a
  specified engine and (journal/thesis) template. Use when a task involves .tex sources,
  compile errors or logs, formulas, tables, citations/references (.bib, bibtex/biber),
  template adaptation (elsarticle, IEEEtran, ctex, thesis classes), bilingual abstracts,
  or a deliverable that must be editable source plus a reproducible PDF.
  Triggers: LaTeX, tex, 编译, 报错, 模板, 公式, 表格, 引用, 交叉引用, 参考文献, 改稿, 投稿模板,
  xelatex, pdflatex, biber, bibtex, "does not compile", undefined control sequence, missing $.
---

# LaTeX writing and compilation

Locate scripts/lex.py next to this file. In Harbor use the installed path below. Read the applicable raw log and source when summaries are incomplete.

```bash
SK=/skills/weekly-skill
LEX="python3 $SK/scripts/lex.py"
```

## 1. Read the task before touching any file (1–2 calls)

```bash
ls -laR /input | head -80; cat /input/task.md; python3 $SK/scripts/lex.py contract /input/case.json
```
Extract and keep in mind: **case_id**, the action required (generate / rewrite / proofread /
restructure / migrate), **audience**, genre, hard format constraints (engine, template,
language, length), the **output_contract fields**, and every supplied material. Details:
`references/intake.md`.

Copy inputs to `/app/work/<case_id>/` and edit **only** there. Never modify `/input`.

## 2. Diagnose with evidence, not guesses (1 call)

```bash
$LEX doctor; $LEX scan /app/work/<case_id>; $LEX audit /app/work/<case_id>
```
- `doctor` — which engines, bibtex/biber, fonts, PDF readers really exist. If no engine:
  preserve the editable project and static audit; report which compilation and PDF checks remain unavailable.
- `scan` — main file, engine (+ why), template family and its **required fields**, bib
  wiring, missing figures/subfiles, counts.
- `audit` — what is wrong *without compiling*: unbalanced braces/environments, `\ref`
  without `\label`, cited keys missing from the .bib, `.bib` never connected, CJK under
  pdflatex, unescaped `_`, `\label` before `\caption`, floats never cited, hard-coded
  "Table 1", wide/scaled tables, packages used but not loaded, template fields missing.
  Each finding has `file:line` and a `fix`.

## 3. Repair loop (≤ 5 rounds, 1–2 calls each)

```bash
$LEX build /app/work/<case_id>
```
Read only `verdict`, `fix_batch`, `layout`, `content_check`, `next`:

| field | meaning | what you do |
|---|---|---|
| `fix_batch` | root errors only, each with `file:line`, class, concrete `advice` | fix **all** items in one edit pass; entries with `cascade_of` are symptoms — do not chase them |
| `layout.ok=false` | compiles but overflows the margin by N pt | fix layout for real (`references/writing.md#tables`); `\resizebox` is not a fix |
| `content_check.coverage<0.9` | PDF text lost content (lost spaces, missing glyphs, dropped subfile) | inspect `missing_samples`, repair source |
| `undefined_cite` / `undefined_ref` | unresolved keys after convergence | add real entries/labels, or record the key in `uncertainties` |

After each edit: `build` again. **Stop when `verdict=clean`, `layout.ok=true`,
`content_check.coverage≥0.9`, and nothing is unresolved except items you have recorded.**

Rules for every edit: change only what the task or an error requires; keep the author's
wording, numbers and citations; never delete a citation, label, table row or sentence to
make something compile. Playbook for each error class: `references/errors.md`.

## 4. Writing / formatting work (0–3 calls)

If the case asks you to *write* (sections, abstract, bilingual abstract) or *restructure*
(migrate into a template), follow `references/writing.md` and `references/build.md`:
formulas (upright units via `siunitx`), three-line tables (`booktabs`, `tabularx`), `~\ref`,
`\cite` keys that exist, every mandatory template field. Every number, term and claim you
write must trace to supplied material in `SOURCES.md`; anything you cannot source is not
written as fact — it is listed in `uncertainties`.

## 5. Deliver (2 calls)

```bash
$LEX deliver /app/work/<case_id> /app/output
$LEX result /input/case.json /app/work/<case_id> --patch /app/work/<case_id>/patch.json --out /app/output/result.json
$LEX verify /app/output --case /input/case.json
```
Open the delivered preview PNGs to check tables, formulas and page breaks. If delivery reports that an input changed, rebuild from the edited sources before exporting again.

Write by hand, next to the sources (format in `references/output.md`):
- **CHANGES.md** — one row per edit: file:line, before → after, why (error id / template rule / task instruction).
- **SOURCES.md** — fact → where it comes from (file, page/section, line). Numbers, terms, citations.
- **patch.json** — values for every `output_contract` field plus `status`, `summary`,
  `changes`, `facts`, `uncertainties`.

`status` is `complete` only if every contract item is delivered, compiles clean, and nothing
is unresolved; `partial` if anything is missing, unresolved or needs human confirmation
(say exactly what); `failed` if the toolchain or material makes the task impossible.

## 6. Gate

For a complete deliverable, `verify` must report `ok: true`. A failing gate is fixed or — only when the cause is
outside your control (missing material, absent font, absent class) — recorded in
`uncertainties` with the exact key/line, which the gate accepts as an honest exemption.
Never weaken a gate by editing the evidence files. Full checklist and failure table:
`references/checklist.md`.

## Failure handling (short)

| situation | action |
|---|---|
| no TeX engine / biber missing (`doctor`) | try the alternate engine or `bibtex`; else `failed`/`partial` with the exact missing tool |
| `.cls` not found | the template is absent: stop, report; do not substitute another class silently |
| font not found (`font_missing`) | drop the `\setCJKmainfont` line to let `ctex` use bundled Fandol, or name a font `doctor` lists |
| CJK under pdflatex (`cjk_engine`, `Unicode character … not set up`) | compile with xelatex + `\usepackage[UTF8]{ctex}` |
| biber/bibtex slow or times out | keep `--timeout 300`; run it once by hand, then rebuild |
| errors unchanged after 5 rounds | keep the best compiling state, mark unresolved items, `partial` |
| task is ambiguous (template vs source conflict) | follow the template's mandatory fields, keep the author's facts, list the conflict in `uncertainties` |

## What not to do

Do not submit a PDF without its editable `.tex`; do not invent bibliographic entries,
numbers or figures (use a **visible** placeholder and record it); do not scale tables to
hide overflow; do not claim `complete` with unresolved references; do not paste raw logs
into the answer — cite `.lex/build_report.md`.
