# Writing and formatting rules (what "改得对" means)

Two layers: the author's **facts** (never change) and the manuscript's **form** (must
satisfy genre + template). Every rule below is checkable; `audit` and `build` check most
of them for you.

## Facts and sources
- Every number, term, claim and citation you write traces to supplied material: one row
  in `SOURCES.md` (`fact | value | source file | page/section/line`).
- If a source cannot be found: do not write it as fact. Put it in `uncertainties`.
- Rewriting keeps meaning: shorten, reorder, fix grammar; do not add results.

## Formulas
- Variables italic (default), units upright: `\mathrm{km}`, or `siunitx` →
  `\qty{12.5}{\hour}` (v3) / `\SI{12.5}{\hour}` (v2). Check the loaded version.
- Multi-letter names are text: `\text{precision}`, not \(precision\).
- One equation, one number: `equation` (numbered) or `\[…\]`/`equation*` (not).
  Multi-line: `align` with `\\` between rows; one `&` per row unless intentionally aligned.
- Refer to equations with `\eqref{eq:x}` (adds parentheses); label after the equation body.
- Subscripts with several tokens need braces: `d_{ij}`, `x_{i,j}`.
- Brackets scale: `\left( … \right)`; text inside math via `\text{…}`.

## Tables  {#tables}
- Three-line table: `\toprule`, `\midrule`, `\bottomrule` (booktabs). No vertical rules.
- Units in the column header (`Time (h)`), not repeated in every cell. One decimal
  convention per column.
- Wide tables: `tabularx` with `X` columns, or `\small` + `\setlength{\tabcolsep}{4pt}`,
  or `sidewaystable` (rotating). `\resizebox` changes font size and hides overflow — the
  last resort, and then it is recorded in `uncertainties`.
- `longtable` for tables that span pages (no `table` float around it).
- Merged cells: `\multicolumn{n}{c}{…}`, `\multirow{n}{*}{…}`.
- Caption **above** tables (most STEM journals), label right after it; every float cited
  in the text as `Table~\ref{tab:x}`.
- Numbers aligned on the decimal: `siunitx` column type `S`.

## Floats and cross-references
- `\label{fig:x}` / `\label{tab:x}` / `\label{sec:x}` / `\label{eq:x}` — always after
  `\caption` or inside the numbered command.
- `Figure~\ref{…}` with a non-breaking tilde; never a typed number ("Figure 1").
- Placement `[htbp]` or `[t]`; `\FloatBarrier` (placeins) before a new section.

## Citations
- Keys exist in the `.bib`; one key per entry; `\cite{a,b}` fine.
- biblatex: `\autocite` / `\textcite`; natbib: `\citet` / `\citep` per the template.
- Reference list prints only cited keys unless `\nocite{*}`.
- Bibliography style is set by the template: never change `.bst`/`style=` to please taste.

## Structure and templates
- Keep the template's section order and mandatory fields; fill, never delete.
- Title case per template; abstract as one paragraph, no citations in it unless the
  template allows.
- Bilingual abstract: same numbers and terms in both; the second language after the
  first, each with its own `abstract`-like environment as the class provides.

## Language hygiene for scientific text
- Past tense for what was done, present for what is true; hedged claims ("suggests")
  unless the material states a result.
- Define an abbreviation at first use: `China–Europe Railway Express (CRE)`.
- Consistent terminology: one term per concept (audit cannot check this; read once).
