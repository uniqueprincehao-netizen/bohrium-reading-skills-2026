# Output contract and evidence layout

Final artifacts live under `/app/output/`:

```
/app/output/
  result.json          case_id + every output_contract field + evidence blocks
  main.tex, *.tex      editable sources (and sections/, figures/, *.bib, *.cls as used)
  main.pdf             the compiled PDF
  CHANGES.md           change record
  SOURCES.md           fact → source map
  evidence/            .lex/build.json, build_report.md, build.log, provenance.json
```

## result.json

`lex.py result /input/case.json WORK --patch patch.json --out /app/output/result.json`
creates it with **every** contract field (missing ones are `null` and reported in
`empty_fields`), then overlays `patch.json`.

`patch.json` you write by hand:

```json
{
  "status": "complete | partial | failed",
  "<contract field>": "<value or path>",
  "summary": "one paragraph: what was asked, what was delivered, what is open",
  "changes": [
    {"file": "sections/method.tex", "line": 42, "before": "$d_ij$", "after": "$d_{ij}$",
     "why": "E2 Double subscript", "kind": "compile | template | task | typography"}
  ],
  "facts": [
    {"claim": "precision 0.81", "value": "0.81", "source": "manus.tex:6 (author abstract)"}
  ],
  "uncertainties": [
    {"item": "missing_key", "where": "main.tex:27", "why": "not in refs.bib nor the material",
     "needs": "author to supply the entry"}
  ]
}
```

Status rules:

| status | when |
|---|---|
| `complete` | every contract item delivered; `verify` all green; no open item |
| `partial` | something is missing, unresolved or needs human confirmation — each one named in `uncertainties` |
| `failed` | toolchain/template/material absent so the main deliverable cannot exist — name the exact blocker |

A `partial` with precise limits beats a `complete` that hides them.

## CHANGES.md

One table row per edit. No edits → write "No changes required" plus the verification line.

```
| file:line | before | after | why |
|---|---|---|---|
| main.tex:15 | 50_node | 50-node | E1 Missing $ inserted (unescaped _) |
| main.tex:3-4 | graphicx loaded twice | merged into one load, added xcolor | E1 Option clash |
| manuscript.tex:31 | \label before \caption | \caption then \label | template rule: \ref must show this table |
```

## SOURCES.md

Only needed when the case supplies a fact base and asks for writing or rewriting;
otherwise a line stating "no new facts introduced; all content unchanged from input".

```
| fact / number | value | source | used at |
|---|---|---|---|
| network size | 50 nodes, 120 edges | case.md §2, p.1 | abstract |
| recovery rate | 0.08 h^-1 | table 3 of material.pdf | Tab. 1 |
```

## What `verify` checks (and what an exemption means)

main file found · build evidence present · compiles clean · PDF exists with ≥1 page ·
refs resolved · cites resolved · converged with resolved references · no missing glyph ·
no overflow > 5 pt · hashes of the delivered local inputs match those used in compilation · delivered PDF is the built one ·
editable source · CHANGES.md · SOURCES.md · result.json · every contract field filled ·
case_id matches · honest status · uncertainties recorded.

An empty `uncertainties: []` is a valid answer ("nothing open"); a null is not.

`refs/cites/overflow` pass with a recorded exemption only when the exact key (or the
word "overflow/溢出") appears in `result.json.uncertainties`. That is a declaration, not
a fix: it must stay in the final status as `partial`.
