#!/usr/bin/env bash
for _ in $(seq 1 30); do
  kubectl -n "$NS" logs payments-gateway -c audit 2>/dev/null | grep -q DECLINED && exit 0
  sleep 1
done
exit 1
