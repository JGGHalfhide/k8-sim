#!/usr/bin/env bash
# Five worker pods; four share a node, one (random) runs on the other agent.
set -e
nodes=(ktl-agent1 ktl-agent2)
major=$(( RANDOM % 2 )); minor=$(( 1 - major ))
odd=$(( RANDOM % 5 ))
for i in 0 1 2 3 4; do
  name="worker-$(head -c 64 /dev/urandom | tr -dc a-z0-9 | head -c 5)"
  node=${nodes[$major]}; [ "$i" -eq "$odd" ] && node=${nodes[$minor]}
  kubectl -n "$NS" run "$name" --image=busybox:1.36 --labels=app=worker --restart=Never \
    --overrides="{\"spec\":{\"nodeName\":\"$node\",\"terminationGracePeriodSeconds\":0}}" -- sleep 86400
done
kubectl -n "$NS" wait pod -l app=worker --for=condition=Ready --timeout=120s
