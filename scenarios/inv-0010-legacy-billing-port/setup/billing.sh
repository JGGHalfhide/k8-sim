#!/usr/bin/env bash
# legacy-billing listens on a random high port and declares no ports.
set -e
port=$(( 20000 + RANDOM % 10000 ))
cat <<EOF | kubectl -n "$NS" apply -f -
apiVersion: apps/v1
kind: Deployment
metadata:
  name: legacy-billing
spec:
  replicas: 1
  selector:
    matchLabels: {app: legacy-billing}
  template:
    metadata:
      labels: {app: legacy-billing}
    spec:
      terminationGracePeriodSeconds: 0
      containers:
        - name: billing
          image: busybox:1.36
          command: [sh, -c, 'mkdir -p /tmp/w && echo billing > /tmp/w/index.html && exec httpd -f -p $port -h /tmp/w']
EOF
kubectl -n "$NS" rollout status deploy/legacy-billing --timeout=120s
