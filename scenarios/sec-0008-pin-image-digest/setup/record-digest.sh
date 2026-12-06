#!/usr/bin/env bash
# Remember which digest nginx:1.27 resolves to on this cluster. The annotation is on the
# namespace, which the player can read but not change.
set -e
id=$(kubectl -n "$NS" get pods -l app=payments-api -o jsonpath='{.items[0].status.containerStatuses[0].imageID}')
kubectl annotate --overwrite ns "$NS" "ktl.lab/expected-digest=${id##*@}"
