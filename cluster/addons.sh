#!/usr/bin/env bash
# Cluster add-ons the scenarios rely on. Idempotent; run against the admin kubeconfig.
#  - Traefik (bundled with k3s) with the Gateway API provider enabled, which also
#    installs the Gateway API CRDs and a `traefik` GatewayClass.
#  - A namespace for lab infrastructure (image pre-pull pods).
set -euo pipefail
: "${KUBECONFIG:=$HOME/.local/share/k8s-ticket-lab/admin.kubeconfig}"
export KUBECONFIG

kubectl apply -f - <<'EOF'
apiVersion: helm.cattle.io/v1
kind: HelmChartConfig
metadata:
  name: traefik
  namespace: kube-system
spec:
  valuesContent: |-
    providers:
      kubernetesGateway:
        enabled: true
    gateway:
      enabled: false
---
apiVersion: v1
kind: Namespace
metadata:
  name: ktl-system
  labels:
    ktl.lab/managed: "true"
EOF

echo "waiting for traefik to roll out with the Gateway provider"
for _ in $(seq 1 60); do
  kubectl get crd gatewayclasses.gateway.networking.k8s.io &>/dev/null && break
  sleep 5
done
kubectl -n kube-system rollout status deploy/traefik --timeout=180s || true
kubectl get gatewayclass 2>/dev/null || true
