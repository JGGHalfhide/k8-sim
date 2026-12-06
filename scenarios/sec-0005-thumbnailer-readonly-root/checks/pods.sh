#!/usr/bin/env bash
# Print the thumbnailer pods that are live (not terminating), ready and never restarted.
# Exit 1 if any live pod isn't.
kubectl -n "$NS" get pods -l app=thumbnailer -o json | python3 -Ic '
import json, sys
bad, ok = False, []
for p in json.load(sys.stdin)["items"]:
    if p["metadata"].get("deletionTimestamp"):
        continue
    cs = p.get("status", {}).get("containerStatuses", [])
    if cs and all(c.get("ready") and c.get("restartCount", 0) == 0 for c in cs):
        ok.append(p["metadata"]["name"])
    else:
        bad = True
print(" ".join(ok))
sys.exit(1 if bad or not ok else 0)'
