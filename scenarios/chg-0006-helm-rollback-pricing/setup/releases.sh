#!/usr/bin/env bash
# Revision 1 works; revision 2 points at an image tag that was never published.
set -e
chart="$SCENARIO_DIR/files/charts/pricing"
helm install -n "$NS" pricing "$chart" --set replicaCount=2 --set config.LOG_LEVEL=info
kubectl -n "$NS" rollout status deploy/pricing --timeout=120s
helm upgrade -n "$NS" pricing "$chart" --reuse-values --set image.tag=1.27-hotfix --set config.LOG_LEVEL=debug
