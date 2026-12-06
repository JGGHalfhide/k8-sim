#!/usr/bin/env bash
# The dev version of web is already running, deployed from the base.
set -e
kubectl apply -n "$NS" -k "$SCENARIO_DIR/files/base"
