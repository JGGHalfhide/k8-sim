#!/usr/bin/env bash
# Pod gateway with three containers; one (random) exits every ~10 seconds.
set -e
names=(proxy auth cache)
bad=${names[$(( RANDOM % 3 ))]}
c() {
  if [ "$1" = "$bad" ]; then cmd='sleep 10; echo "worker exited"; exit 1'; else cmd='exec sleep 86400'; fi
  printf '    - name: %s\n      image: busybox:1.36\n      command: [sh, -c, %s]\n' "$1" "'$cmd'"
}
{
  printf 'apiVersion: v1\nkind: Pod\nmetadata:\n  name: gateway\nspec:\n  terminationGracePeriodSeconds: 0\n  containers:\n'
  for n in "${names[@]}"; do c "$n"; done
} | kubectl -n "$NS" apply -f -
kubectl -n "$NS" wait pod/gateway --for=jsonpath='{.status.phase}'=Running --timeout=120s
