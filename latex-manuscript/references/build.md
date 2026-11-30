# Build: engine, passes, templates, reproducibility

`lex.py build ROOT` does all of this. This page explains the decisions so you can
override them with `--engine` when the task names an engine.

## Engine selection (`scan` reports engine + reasons)

| evidence in the project | engine |
|---|---|
| `% !TEX program = xelatex` | as stated (highest priority) |
| class `ctexart/ctexrep/ctexbook/ctexbeamer`, or packages `ctex`, `xeCJK` | **xelatex** |
| `fontspec`, `unicode-math`, `polyglossia` | **xelatex** |
| `luatexja`, `\directlua`, `\ifLuaTeX` branch | lualatex |
| CJK text, no CJK package | **xelatex** + add `\usepackage[UTF8]{ctex}` |
| `pstricks`/`psfrag` | needs latex+dvips — convert figures or use `auto-pst-pdf`; report if impossible |
| `\usepackage[utf8]{inputenc}` + `fontenc`, Latin only | pdflatex |
| task/case names an engine | **the task wins** |

If the named engine is absent, `build` falls back to xelatex → lualatex → pdflatex →
tectonic and says so. A fallback that changes typesetting (pdflatex ↔ xelatex) must be
recorded in `uncertainties`.

## Pass protocol

1. engine, `-interaction=nonstopmode -file-line-error -no-shell-escape`, env
   `max_print_line=100000` (keeps every diagnostic on one line).
2. after pass 1: `biber` if biblatex, else `bibtex` if `\citation` is in the `.aux`.
3. engine again until: no errors, no undefined refs/cites, no "Rerun" signal — or until
   the `.aux` stops changing (`stalled: true`, i.e. a key is genuinely missing).
4. success = PDF on disk **and** zero errors **and** refs/cites resolved (or recorded).
   Exit code alone is never trusted.

Expected passes: 2 for a document without floats/bib, 3 with bib or labels.

## What the harness cannot know

- `-no-shell-escape` blocks `minted`, `svg` and similar. If the task truly needs them,
  state it in `uncertainties`; do not enable shell escape silently.
- `biber` (Perl) can take 60–90 s on some systems. Run it once, then rebuild.

## Templates (`scan` → `template_name`, `template_missing_fields`)

| family (`\documentclass`) | mandatory front matter | common traps |
|---|---|---|
| `elsarticle` | `\title`, `\author`, `abstract` env inside `frontmatter`, `keyword` env, `\journal{}` | `\begin{frontmatter}` must wrap title/author/abstract; `\journal` before `\begin{document}` |
| `IEEEtran` | `\title`, `\author`, `abstract` env, `IEEEkeywords` env, `\markboth{}` | no `\usepackage{geometry}`/`setspace`; captions below figures |
| `acmart` | `\title`, `\author`, `abstract`, `keywords`, `\ccsdesc` | `\settopmatter{printacmref=false}` only if the venue allows |
| `llncs` / `svjour*` | `\title`, `\author`, `\institute`, `abstract`, `\keywords` | `\institute` not `\affil`; 10 pt only |
| `revtex4-2` | `\title`, `\author`, `\abstract{}`, `\pacs{}` (optional now) | `\affiliation` + `\author` blocks |
| `ctexart` (Chinese) | `\title`, `\author`, `\date`, `abstract` env | no `\keywords` macro: define one or use a bold line |
| thesis classes (e.g. `ustcthesis`, `thuthesis`) | class options set degree/school; cover fields in `\cmaketitle` | never hand-edit the class; fill its config macros |

Rules: keep the template's section order; never delete a mandatory field to silence an
error; never load a package that clashes with the class (geometry in IEEEtran, fullpage
in most journal classes, `caption` where the class forbids it).

## Fonts (XeLaTeX/LuaLaTeX)

- Chinese: prefer the class default (`ctex` ships **Fandol**, always available). A
  `\setCJKmainfont{SimSun}` line fails on Linux: remove it or use a font `doctor` lists.
- Latin: `Latin Modern` is always present; only request another family if the task does.
- `Missing character: There is no X in font Y` means the glyph silently vanished from the
  PDF — fix the font, do not ignore it.

## Reproducibility (what to hand over)

`build` writes `.lex/`: `build.json` (machine), `build.log` (full), `build_report.md`
(human), `provenance.json` — engine + version line, distribution (TeX Live year), exact
command, passes, package versions seen in the log, fonts, PDF sha256. Together with the
`.tex`/`.bib`/figures this lets another person reproduce the same PDF with:
`<engine> main.tex && bibtex main && <engine> main.tex && <engine> main.tex`.
