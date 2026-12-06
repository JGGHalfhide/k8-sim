#!/usr/bin/env bash
# Retained PVs outlive the namespace; remove the ones this ticket's class provisioned.
for pv in $(kubectl get pv -o jsonpath='{range .items[?(@.spec.storageClassName=="t-req-0008-retain")]}{.metadata.name}{"\n"}{end}'); do
  kubectl delete pv "$pv" --wait=false
done
