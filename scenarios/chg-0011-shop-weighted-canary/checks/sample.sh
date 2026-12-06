#!/usr/bin/env bash
# 60 requests through Traefik; print how many reached v2.
kubectl -n "$NS" exec client -- sh -c "
  n=0; i=0
  while [ \$i -lt 60 ]; do
    wget -qO- -T 3 --header 'Host: shop.$NS.lab' http://traefik.kube-system 2>/dev/null | grep -q 'shop v2' && n=\$((n+1))
    i=\$((i+1))
  done
  echo \$n"
