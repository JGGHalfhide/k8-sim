#!/usr/bin/env bash
# Job import fails with a random exit code.
set -e
code=$(( 3 + RANDOM % 120 ))
cat <<EOF | kubectl -n "$NS" apply -f -
apiVersion: batch/v1
kind: Job
metadata:
  name: import
spec:
  backoffLimit: 0
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: import
          image: busybox:1.36
          command: [sh, -c, 'echo "importing batch"; sleep 2; echo "aborting"; exit \$((EXIT_BASE + $code - 1))']
          env: [{name: EXIT_BASE, value: "1"}]
EOF
kubectl -n "$NS" wait job/import --for=condition=Failed --timeout=120s
