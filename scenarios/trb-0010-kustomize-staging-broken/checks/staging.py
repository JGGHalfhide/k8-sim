"""Checks for the staging overlay. Usage: staging.py overlay|live. Exit 0 = pass."""
import json
import os
import subprocess
import sys

import yaml

NS, WD = os.environ["NS"], os.environ["WORKDIR"]


def need(cond, msg):
    if not cond:
        sys.exit(msg)


p = subprocess.run(["kubectl", "kustomize", f"{WD}/overlays/staging"], capture_output=True, text=True)
need(p.returncode == 0, f"overlay does not build: {p.stderr.strip()}")
docs = [d for d in yaml.safe_load_all(p.stdout) if d]
deps = [d for d in docs if d["kind"] == "Deployment"]
need(len(deps) == 1 and deps[0]["metadata"]["name"] == "staging-web", "overlay must build Deployment staging-web")
dep = deps[0]
c = dep["spec"]["template"]["spec"]["containers"][0]
need(dep["spec"].get("replicas") == 2, "overlay replicas != 2")
need(c.get("resources", {}).get("limits", {}).get("memory") == "128Mi", "overlay memory limit != 128Mi")
cm = next((d["metadata"]["name"] for d in docs if d["kind"] == "ConfigMap"), None)
need(cm and cm.startswith("staging-web-config-"), "overlay ConfigMap is not prefixed")

if sys.argv[1] == "live":
    out = subprocess.run(["kubectl", "-n", NS, "get", "deploy", "staging-web", "-o", "json"], capture_output=True, text=True)
    need(out.returncode == 0, "Deployment staging-web not found")
    live = json.loads(out.stdout)
    lc = live["spec"]["template"]["spec"]["containers"][0]
    refs = [e["configMapRef"]["name"] for e in lc.get("envFrom", []) if "configMapRef" in e]
    need(refs == [cm], f"live staging-web uses {refs}, overlay builds {cm}")
    need(lc.get("resources", {}).get("limits", {}).get("memory") == "128Mi", "live memory limit != 128Mi")
    need(live.get("status", {}).get("readyReplicas") == 2, "staging-web does not have 2 ready replicas")
