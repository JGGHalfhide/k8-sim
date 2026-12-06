#!/usr/bin/env bash
# metrics-server needs a scrape or two before new pods appear in `kubectl top`.
for _ in $(seq 1 60); do
  n=$(kubectl -n "$NS" top pods --no-headers 2>/dev/null | wc -l)
  top=$(kubectl -n "$NS" top pods --no-headers --sort-by=memory 2>/dev/null | head -1 | awk '{print $1}')
  [ "$n" -eq 4 ] && [ "$top" = render-3 ] && exit 0
  sleep 3
done
echo "metrics never showed all four pods" >&2; exit 1
