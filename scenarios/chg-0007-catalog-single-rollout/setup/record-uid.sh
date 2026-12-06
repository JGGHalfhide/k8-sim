#!/usr/bin/env bash
# Remember the Deployment's UID on the namespace (read-only for the player) so a guard can tell
# an edited Deployment from a recreated one.
set -e
kubectl annotate --overwrite ns "$NS" "ktl.lab/deploy-uid=$(kubectl -n "$NS" get deploy catalog -o jsonpath='{.metadata.uid}')"
