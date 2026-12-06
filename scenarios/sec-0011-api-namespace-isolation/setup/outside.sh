#!/usr/bin/env bash
# A tenant in another namespace, which must not reach api.
set -e
kubectl create namespace "$NS-outside" --dry-run=client -o yaml | kubectl apply -f -
kubectl -n "$NS-outside" run outsider --image=busybox:1.36 --restart=Never --overrides='{"spec":{"terminationGracePeriodSeconds":0}}' -- sleep 86400
kubectl -n "$NS-outside" wait pod/outsider --for=condition=Ready --timeout=120s
