#!/usr/bin/env bash
# pricing gets 4-6 revisions, each with a change-cause; one (never the first or last) enabled
# surge pricing.
set -e
causes=("raise worker pool" "rotate TLS bundle" "tune cache TTL" "update base image" "lower log verbosity" "add tracing headers")
n=$(( 4 + RANDOM % 3 ))
target=$(( 2 + RANDOM % (n - 2) ))
cat <<EOF | kubectl -n "$NS" apply -f -
apiVersion: apps/v1
kind: Deployment
metadata:
  name: pricing
  annotations:
    kubernetes.io/change-cause: "CHG-$(( 1000 + RANDOM % 9000 )): initial release"
spec:
  replicas: 1
  revisionHistoryLimit: 10
  selector:
    matchLabels: {app: pricing}
  template:
    metadata:
      labels: {app: pricing}
    spec:
      containers:
        - name: pricing
          image: nginx:1.27
          env: [{name: BUILD, value: "1"}]
EOF
kubectl -n "$NS" rollout status deploy/pricing --timeout=120s
for rev in $(seq 2 "$n"); do
  if [ "$rev" -eq "$target" ]; then cause="enable surge pricing"; else cause=${causes[$(( RANDOM % ${#causes[@]} ))]}; fi
  kubectl -n "$NS" patch deploy pricing --type=json -p "[
    {\"op\":\"replace\",\"path\":\"/metadata/annotations/kubernetes.io~1change-cause\",\"value\":\"CHG-$(( 1000 + RANDOM % 9000 )): $cause\"},
    {\"op\":\"replace\",\"path\":\"/spec/template/spec/containers/0/env/0/value\",\"value\":\"$rev\"}]"
  kubectl -n "$NS" rollout status deploy/pricing --timeout=120s
done
