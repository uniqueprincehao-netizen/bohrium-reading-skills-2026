# Error playbook

`lex.py build` returns each error with `class`, `file:line`, the real source line,
`cause`, `fix`, and often a concrete `advice`. Fix every item of `fix_batch` in one edit
pass, then rebuild. Entries carrying `cascade_of` are symptoms: fixing the root clears them.

Golden rule: **an error's line is where TeX noticed, not always where the mistake is.**
If the cited line looks fine, look at the unclosed `{`, `$`, `\begin{…}` just above it.

## missing_file
- `.sty`: `kpsewhich name.sty`. Absent → remove the `\usepackage` and replace its macros
  with equivalents, or record it. Never vendor a random copy.
- `.cls`: the template is missing. Stop and report; do not swap the class.
- figure: fix path/extension, add `\graphicspath{{figures/}}`; file truly absent → visible
  placeholder + `uncertainties`.
- `.bib`: create it from the material, or fix the `\bibliography{}` name.
- `.bbl`/`.aux`: stale intermediates → `build --clean`.

## undefined_command
`advice` names the macro → package. Typical: `\toprule`→booktabs, `\text`/`\eqref`→amsmath,
`\SI`→siunitx, `\cref`→cleveref (load **after** hyperref), `\tikz`→tikz, `\todo`→todonotes,
`\url`→hyperref/url. If no package is named: spelling, a macro defined later than first
use, or the command belongs to a class the document does not use
(e.g. `\keywords` in `ctexart`).

## math_mode (`Missing $ inserted`, `invalid in math mode`, `Extra }, or forgotten $`)
- bare `_`/`^` in text (file names, identifiers like `50_node`): `\_`, or `50-node`.
- Greek/math macros in a table cell: `$\mu$`.
- unbalanced `$`: a later paragraph silently becomes math — check `odd_dollar` in audit.

## table_syntax / float_syntax
- `Misplaced alignment tab &`: an unescaped `&` in text → `\&`.
- `Extra alignment tab`: more `&` than declared columns → fix the preamble or the row.
- `\caption outside float`: move inside, or `\captionof{table}{…}` (caption package).

## brace_imbalance (`Missing }`, `Too many }'s`, `Runaway argument`, `Paragraph ended before…`)
`\newcommand{\x}[1]{…}` with a wrong arity, an unclosed `\text{`, `\multicolumn{2}{c}{…`
without the closing brace, `\caption{… %` with the brace after the comment.
`audit` reports the file with a net brace imbalance; bisect from the reported line upward.

## env_undefined / env_mismatch
`align/gather/multline`→amsmath, `tabularx`→tabularx, `algorithmic`→algpseudocode,
`lstlisting`→listings, `tikzpicture`→tikz. Mismatched `\begin`/`\end`: audit names both.

## encoding / cjk_engine / glyph_missing
`Unicode character … not set up` under pdflatex → switch to xelatex + `ctex` (or replace
the character). Invalid UTF-8 → convert the file (GBK→UTF-8) and say so in CHANGES.md.

## font_missing
One bad `\setCJKmainfont`/`\setmainfont` produces many lines — all cascade to that one
declaration. Remove it (class default) or name a font that `doctor` lists.

## option_clash / cmd_conflict
Merge options into the first `\usepackage`, or `\PassOptionsToPackage{opt}{pkg}` before
`\documentclass`. `Command \x already defined` → `\renewcommand`, or delete a duplicate
`\newcommand` (often a copied preamble).

## ref_undefined / cite_undefined / bib_not_run
- Add `\label{key}` **after** `\caption` (before it, `\ref` prints the previous number).
- Cited key missing: add the entry from the material, or record the key.
- `bib_not_connected`: `\bibliography{}` absent while `\cite` is used.
- biblatex: `biber <jobname>` must run between passes (the harness does it).

## numeric / macro_misuse (`Missing number`, `Illegal unit of measure`, `doesn't match its definition`)
`\setlength{\x}{10}` without unit; `\includegraphics[width=]{}; \resizebox{}{}{}` with an
empty optional argument; `\cite` given a non-key argument.

## capacity / fatal
`TeX capacity exceeded` → recursive macro or runaway argument; `Emergency stop` → the
error above it is the cause. A missing `.sty` early in the preamble aborts the run, so
only the **first** root is real until it is fixed.

## Warnings that matter (all surfaced by `build`)
| warning | why it matters | fix |
|---|---|---|
| `Overfull \hbox (N pt)` | text runs into the margin; N > 5 pt is visible | `layout.ok=false`; see writing.md#tables |
| `Missing character` | glyph silently absent from the PDF | change font or character |
| `Token not allowed in a PDF string` | math in a section title breaks the bookmark | `\texorpdfstring{$x$}{x}` |
| `Label(s) may have changed` | one more pass needed | harness reruns automatically |
| `Float too large for page` | figure taller than the text block | reduce width or use `\includegraphics[height=0.9\textheight]` |
