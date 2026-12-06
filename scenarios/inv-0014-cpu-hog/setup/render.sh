#!/usr/bin/env bash
# Four render pods; one (random) spins a CPU core. Waits until metrics-server reports all four.
set -e
hog=$(( RANDOM % 4 ))
for i in 0 1 2 3; do
  name="render-$(head -c 64 /dev/urandom | tr -dc a-z0-9 | head -c 5)"
  if [ "$i" -eq "$hog" ]; then cmd='while :; do :; done'; else cmd='exec sleep 86400'; fi
  kubectl -n "$NS" run "$name" --image=busybox:1.36 --labels=app=render --restart=Never \
    --overrides="{\"spec\":{\"terminationGracePeriodSeconds\":0,\"containers\":[{\"name\":\"$name\",\"image\":\"busybox:1.36\",\"command\":[\"sh\",\"-c\",\"$cmd\"],\"resources\":{\"requests\":{\"cpu\":\"10m\"},\"limits\":{\"cpu\":\"300m\"}}}]}}"
done
kubectl -n "$NS" wait pod -l app=render --for=condition=Ready --timeout=120s
for i in $(seq 1 60); do
  [ "$(kubectl -n "$NS" top pods -l app=render --no-headers 2>/dev/null | wc -l)" -eq 4 ] && exit 0
  sleep 5
done
echo "metrics never arrived" >&2; exit 1
