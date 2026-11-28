#!/usr/bin/env bash
# Minimal synthetic example using case-relative material paths.
set -eu
SKILL_DIR="$(cd "$(dirname "$0")/.." && pwd)"
CASE="$SKILL_DIR/examples/case_min.json"
WORK="${WORK:-/tmp/npr-work}"
OUT="${OUT:-/tmp/npr-out}"

echo "== stage 1+2: extract + candidates (no claims yet, expect exit 2)"
code=0
python "$SKILL_DIR/scripts/np_run.py" --case "$CASE" --workdir "$WORK" --outdir "$OUT" || code=$?
[ "$code" -eq 2 ] || exit 1

echo "== stage 3: bind + validate + export with a claims draft"
python "$SKILL_DIR/scripts/np_run.py" --case "$CASE" \
       --claims "$SKILL_DIR/examples/claims_draft_min.json" \
       --workdir "$WORK" --outdir "$OUT"

echo "== inspect"
python - "$OUT/result.json" <<'PY'
import json, sys
r = json.load(open(sys.argv[1], encoding="utf-8"))
print("status:", r["status"], "|", r["status_reason"])
print("claims:", r["summary"]["claims"], "bound:", r["summary"]["bound_claims"],
      "mean_support:", r["summary"]["mean_support"])
print("uncertainty:", *r["uncertainty"], sep="\n  - ")
PY
