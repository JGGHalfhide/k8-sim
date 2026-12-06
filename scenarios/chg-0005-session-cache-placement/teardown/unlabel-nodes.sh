#!/usr/bin/env bash
# Remove the ticket's node label from every node (the player may have labelled more than one).
for n in $(kubectl get nodes -l cache-tier=t-chg-0005 -o name); do
  kubectl label "$n" cache-tier-
done
