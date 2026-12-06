#!/usr/bin/env bash
# Four ServiceAccounts can read pods; one (random) can also delete them.
set -e
sas=(builder reporter janitor viewer)
bad=${sas[$(( RANDOM % 4 ))]}
kubectl -n "$NS" create role pod-reader --verb=get,list,watch --resource=pods
kubectl -n "$NS" create role pod-maintenance --verb=get,list,delete --resource=pods,pods/log
for s in "${sas[@]}"; do
  kubectl -n "$NS" create serviceaccount "$s"
  kubectl -n "$NS" create rolebinding "read-$s" --role=pod-reader --serviceaccount="$NS:$s"
done
kubectl -n "$NS" create rolebinding "ops-$(head -c 64 /dev/urandom | tr -dc a-z0-9 | head -c 6)" \
  --role=pod-maintenance --serviceaccount="$NS:$bad"
