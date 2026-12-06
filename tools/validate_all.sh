#!/usr/bin/env bash
# Validate every scenario (or those matching a glob): bash tools/validate_all.sh [pattern] [--static-only]
set -uo pipefail
cd "$(dirname "$0")/.."
PY=${PY:-.venv/bin/python}
pattern="*"; extra=()
for a in "$@"; do
  case "$a" in --*) extra+=("$a") ;; *) pattern="$a" ;; esac
done
pass=(); fail=()
for d in scenarios/$pattern/; do
  [[ -f "$d/scenario.yaml" ]] || continue
  if "$PY" tools/validate_scenario.py "$d" "${extra[@]}"; then pass+=("$(basename "$d")"); else fail+=("$(basename "$d")"); fi
  echo
done
echo "passed: ${#pass[@]}  failed: ${#fail[@]}"
for f in "${fail[@]}"; do echo "  FAILED $f"; done
[[ ${#fail[@]} -eq 0 ]]
