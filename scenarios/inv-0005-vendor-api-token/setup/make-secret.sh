#!/usr/bin/env bash
# A fresh random practice token per deployment, so the answer can't be memorised.
tok="vnd_$(head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n')"
kubectl -n "$NS" create secret generic vendor-api --from-literal=token="$tok" --from-literal=account=ktl-lab
kubectl -n "$NS" label secret vendor-api ktl.lab/fixture=original
