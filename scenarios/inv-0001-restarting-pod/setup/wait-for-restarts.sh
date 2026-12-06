#!/usr/bin/env bash
# Wait until worker-c has restarted at least twice.
for _ in $(seq 1 90); do
  n=$(kubectl -n "$NS" get pod worker-c -o jsonpath='{.status.containerStatuses[0].restartCount}' 2>/dev/null)
  [ "${n:-0}" -ge 2 ] && exit 0
  sleep 2
done
echo "worker-c did not restart" >&2; exit 1
