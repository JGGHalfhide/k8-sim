"""Checks for the prod overlay. Usage: prod.py overlay|live. Exit 0 = pass."""
import json
import os
import subprocess
import sys

import yaml

NS, WD = os.environ["NS"], os.environ["WORKDIR"]


def sh(*args):
    return subprocess.run(args, capture_output=True, text=True)


def built():
    p = sh("kubectl", "kustomize", f"{WD}/overlays/prod")
    if p.returncode:
        sys.exit(f"overlay does not build: {p.stderr.strip()}")
    return {(d["kind"], d["metadata"]["name"].split("-")[0] if d["kind"] == "ConfigMap" else d["metadata"]["name"]): d
            for d in yaml.safe_load_all(p.stdout) if d}


def need(cond, msg):
    if not cond:
        sys.exit(msg)


def prod_shape(dep, svc, cm):
    c = dep["spec"]["template"]["spec"]["containers"][0]
    need(dep["spec"].get("replicas") == 3, "replicas != 3")
    need(c["image"] == "nginx:1.27-alpine", f"image is {c['image']}")
    need(dep["metadata"].get("labels", {}).get("env") == "prod", "Deployment lacks env=prod")
    need(dep["spec"]["template"]["metadata"].get("labels", {}).get("env") == "prod", "pod template lacks env=prod")
    need(svc["metadata"].get("labels", {}).get("env") == "prod", "Service lacks env=prod")
    need(cm.get("data", {}) .get("LOG_LEVEL") == "warn", "LOG_LEVEL != warn")
    need(cm.get("data", {}).get("FEATURE_BANNER") == "off", "FEATURE_BANNER missing")
    need(cm["metadata"].get("labels", {}).get("env") == "prod", "ConfigMap lacks env=prod")


mode = sys.argv[1]
b = built()
need(("Deployment", "web") in b and ("Service", "web") in b and ("ConfigMap", "web") in b, "overlay lacks web resources")
if mode == "overlay":
    prod_shape(b[("Deployment", "web")], b[("Service", "web")], b[("ConfigMap", "web")])
else:
    get = lambda *a: json.loads(sh("kubectl", "-n", NS, "get", *a, "-o", "json").stdout or "{}")  # noqa: E731
    dep, svc = get("deploy", "web"), get("svc", "web")
    need(dep and svc, "web Deployment/Service missing")
    refs = [e["configMapRef"]["name"] for e in dep["spec"]["template"]["spec"]["containers"][0].get("envFrom", [])
            if "configMapRef" in e]
    want = b[("ConfigMap", "web")]["metadata"]["name"]
    need(refs == [want], f"live Deployment uses ConfigMap {refs}, overlay builds {want}")
    prod_shape(dep, svc, get("cm", want))
