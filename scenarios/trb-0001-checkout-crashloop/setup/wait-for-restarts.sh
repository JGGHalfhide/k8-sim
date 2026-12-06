#!/usr/bin/env bash
# Wait until a checkout-api pod has restarted at least once, so the ticket opens on a visible crash loop.
for _ in $(seq 1 60); do
  n=$(kubectl -n "$NS" get pods -l app=checkout-api -o jsonpath='{.items[*].status.containerStatuses[0].restartCount}' 2>/dev/null | tr ' ' '\n' | sort -rn | head -1)
  [ "${n:-0}" -ge 1 ] && exit 0
  sleep 2
done
echo "checkout-api never restarted" >&2; exit 1
