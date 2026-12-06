#!/usr/bin/env bash
for _ in $(seq 1 60); do
  r=$(kubectl -n "$NS" get pods -l app=indexer -o jsonpath='{.items[0].status.containerStatuses[0].lastState.terminated.reason}' 2>/dev/null)
  [ "$r" = OOMKilled ] && exit 0
  sleep 2
done
echo "indexer was never OOMKilled" >&2; exit 1
