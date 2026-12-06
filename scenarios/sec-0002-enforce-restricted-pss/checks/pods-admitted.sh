#!/usr/bin/env bash
# Every running pod must pass admission in this (restricted) namespace: re-submit each pod's
# spec as a server-side dry-run create and let Pod Security Admission judge it.
set -u
pods=$(kubectl -n "$NS" get pods --field-selector=status.phase=Running -o name)
[ -n "$pods" ] || exit 1
for p in $pods; do
  kubectl -n "$NS" get "$p" -o json | python3 -I -c '
import json, sys
pod = json.load(sys.stdin)
spec = pod["spec"]
spec.pop("nodeName", None)
print(json.dumps({"apiVersion": "v1", "kind": "Pod",
                  "metadata": {"generateName": "psa-probe-"}, "spec": spec}))' |
    kubectl -n "$NS" create --dry-run=server -f - >/dev/null 2>&1 || { echo "$p would be rejected"; exit 1; }
done
