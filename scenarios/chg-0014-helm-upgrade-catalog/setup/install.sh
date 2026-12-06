#!/usr/bin/env bash
# Release catalog runs chart 1.4.0 with team-specific values.
set -e
helm install -n "$NS" catalog "$SCENARIO_DIR/files/charts/catalog-1.4.0" \
  --set replicaCount=2 --set config.LOG_LEVEL=warn --set config.CACHE_TTL=300
kubectl -n "$NS" rollout status deploy/catalog --timeout=120s
