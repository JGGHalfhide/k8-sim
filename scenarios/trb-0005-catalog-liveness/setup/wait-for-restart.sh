#!/usr/bin/env bash
for _ in $(seq 1 60); do
  n=$(kubectl -n "$NS" get pods -l app=catalog -o jsonpath='{.items[*].status.containerStatuses[0].restartCount}' | tr ' ' '\n' | sort -rn | head -1)
  [ "${n:-0}" -ge 1 ] && exit 0
  sleep 2
done
exit 1
