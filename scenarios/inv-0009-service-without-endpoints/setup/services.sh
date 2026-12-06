#!/usr/bin/env bash
# Four apps with Services; one Service (random) has a selector typo.
set -e
apps=(catalog search cart profile)
bad=${apps[$(( RANDOM % 4 ))]}
for a in "${apps[@]}"; do
  sel=$a; [ "$a" = "$bad" ] && sel="${a}-api"
  cat <<EOF | kubectl -n "$NS" apply -f -
apiVersion: apps/v1
kind: Deployment
metadata:
  name: $a
spec:
  replicas: 1
  selector:
    matchLabels: {app: $a}
  template:
    metadata:
      labels: {app: $a}
    spec:
      containers:
        - name: $a
          image: nginx:1.27
---
apiVersion: v1
kind: Service
metadata:
  name: $a
spec:
  selector: {app: $sel}
  ports: [{port: 80}]
EOF
done
for a in "${apps[@]}"; do kubectl -n "$NS" rollout status deploy/$a --timeout=120s; done
