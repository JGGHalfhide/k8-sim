#!/usr/bin/env bash
# 4-6 revisions; exactly one (never the first or the last) ran 4 replicas.
set -e
chart="$SCENARIO_DIR/files/charts/billing"
n=$(( 4 + RANDOM % 3 ))
target=$(( 2 + RANDOM % (n - 2) ))
helm install -n "$NS" billing "$chart" --set replicaCount=1
for rev in $(seq 2 "$n"); do
  if [ "$rev" -eq "$target" ]; then r=4; else r=$(( 1 + RANDOM % 3 )); fi
  helm upgrade -n "$NS" billing "$chart" --reuse-values --set replicaCount=$r \
    --set config.LOG_LEVEL=$(shuf -n1 -e info debug warn) >/dev/null
done
