# Acceptance checklist and failure handling

Run `python3 $SK/scripts/lex.py verify /app/output --case /input/case.json` last.
`ok: true` is required before you finish. The four questions the deliverable must answer:

## 编译得通 (it builds)
- [ ] `doctor` found an engine; the engine matches the task/template (`scan.engine_reasons`).
- [ ] `build.verdict == "clean"`, ≥ 2 passes, `converged` or `stalled` with a recorded cause.
- [ ] bibliography step ran (`build.bib`) when the document cites anything.

## 改得对 (it is right)
- [ ] every number, symbol, table value and citation in the output equals the source (SOURCES.md).
- [ ] formulas: units upright, subscripts braced, equations referenced with `\eqref`.
- [ ] tables: booktabs rules, units in headers, caption above, label after caption, cited in text.
- [ ] template mandatory fields all present (`audit` → no `template_field` finding).
- [ ] `layout.ok == true` (no overflow > 5 pt); no `\resizebox` hiding a table.
- [ ] `content_check.coverage ≥ 0.9` and no `Missing character` warning.

## 交得可用 (it is usable)
- [ ] editable `.tex` (+ `.bib`, figures, class) in `/app/output`, not only a PDF.
- [ ] CHANGES.md lists each edit with file:line, before/after and reason.
- [ ] `result.json` has `case_id` and **every** contract field non-empty; status honest.
- [ ] every unresolved item is in `uncertainties` with its location and what is needed.

## 复现得了 (it reproduces)
- [ ] `evidence/provenance.json`: engine + version, distribution, exact command, passes, sha256.
- [ ] `evidence/build_report.md` matches the final sources (rebuild after the last edit!).
- [ ] a clean rebuild works: copy sources to an empty dir and run `build --clean` once.
- [ ] `verify` → `evidence_fresh` and `evidence_matches_delivered_pdf` pass (no edit after the last build).

## Failure handling

| symptom | likely cause | action |
|---|---|---|
| `build` → `no_engine` | TeX not installed | `status: failed`, name the missing tool; no PDF claimed |
| `missing_file` for `.cls` | template absent | report; do not substitute a class |
| same errors after an edit | edited the cascade line, not the root | read `cause`; look above the reported line for an unclosed `{ $ \begin` |
| `stalled: true` with `undefined_cite` | key absent from `.bib` | add entry from material, or record key |
| errors > 30 (`errors` truncated) | a preamble failure (missing `.sty`) | fix the first root, rebuild; the list shrinks |
| biber rc ≠ 0 | missing `.bcf`, bad `.bib` | read `build.bib[].output` tail; fix the entry syntax |
| `build` timeout (rc 124) | runaway (infinite loop / `\loop`) | `--timeout 120`, inspect `log` tail; look for `\newcommand` recursion |
| PDF pages = 0 | empty body or aborted run | check `\begin{document}` content |
| audit false positive in verbatim/lstlisting | code listing | ignore with a note; audit skips those environments, nested ones may slip |
| `content_check.available=false` | no PDF text tool | rely on log warnings; say so in `summary` |

## Loop discipline

- Max 5 repair rounds. If a round leaves `error_count` unchanged, stop editing blindly:
  read the top root error's `source` line, decide, and if it needs material you do not
  have, record it and finish as `partial`.
- Re-run `build` after the **last** edit so evidence matches the delivered sources.
- Never edit files under `.lex/` by hand.
