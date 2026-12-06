#!/usr/bin/env bash
# The last-applied annotation would keep a copy of the literal password after the player fixes
# the env var; this ticket is about the pod template, so start without it.
kubectl -n "$NS" annotate deploy billing kubectl.kubernetes.io/last-applied-configuration-
