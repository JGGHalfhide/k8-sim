#!/usr/bin/env bash
# Call the API from inside the config-watcher pod with its own token; print the HTTP status.
kubectl -n "$NS" exec deploy/config-watcher -- sh -c '
  sa=/var/run/secrets/kubernetes.io/serviceaccount
  [ -r $sa/token ] || { echo notoken; exit 0; }
  curl -s -o /dev/null -w "%{http_code}" --cacert $sa/ca.crt -H "Authorization: Bearer $(cat $sa/token)" \
    "https://kubernetes.default.svc/api/v1/namespaces/$(cat $sa/namespace)/'"$1"'"'
