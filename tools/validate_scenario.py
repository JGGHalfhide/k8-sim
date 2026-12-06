#!/usr/bin/env python3
"""Validate a scenario: statically against the schema and lint rules, then dynamically
on the live cluster. On success the scenario's `validation` block is (re)written.

    python tools/validate_scenario.py scenarios/trb-0001-checkout-crashloop
    python tools/validate_scenario.py scenarios/trb-0001-checkout-crashloop --static-only
    python tools/validate_scenario.py scenarios/... --keep     # leave the solved ticket deployed

Dynamic validation:
  1. deploy the scenario (same code path as the game)
  2. run the checks: at least one requirement must fail
  3. apply the reference solution *with the player's kubeconfig* (proves it is solvable
     with the player's permissions); every check must pass (polled, up to --solve-timeout)
  4. for each shortcut: redeploy, run it with the admin kubeconfig, at least one check must keep
     failing for --shortcut-window seconds
  5. tear down: the namespace, every cleanup object and the player's RBAC must be gone
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import time
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))

from app.checker import run_checks  # noqa: E402
from app.config import load_config  # noqa: E402
from app.deploy import Deployer  # noqa: E402
from app.kube import substitute  # noqa: E402
from app.scenarios import Scenario, load_scenario  # noqa: E402

SCHEMA = REPO / "schemas" / "scenario.schema.json"
PREFIX = {"request": "req", "troubleshoot": "trb", "security": "sec", "change": "chg", "rbac": "rbac", "investigate": "inv"}
CLUSTER_SCOPED_KINDS = {
    "Namespace", "PersistentVolume", "StorageClass", "ClusterRole", "ClusterRoleBinding", "PriorityClass",
    "CustomResourceDefinition", "IngressClass", "GatewayClass", "RuntimeClass", "Node",
    "ValidatingWebhookConfiguration", "MutatingWebhookConfiguration", "ValidatingAdmissionPolicy",
    "ValidatingAdmissionPolicyBinding", "CSIDriver",
}
SHORTCUT_SWEEP_KINDS = ["clusterrolebinding", "clusterrole", "persistentvolume", "storageclass", "priorityclass"]

GREEN, RED, YEL, DIM, RST = "\033[32m", "\033[31m", "\033[33m", "\033[2m", "\033[0m"


class Failed(Exception):
    pass


def say(msg: str, color: str = "") -> None:
    print(f"{color}{msg}{RST if color else ''}", flush=True)


# ---------------------------------------------------------------------------- static
def iter_images(doc) -> list[str]:
    out = []
    if isinstance(doc, dict):
        for k, v in doc.items():
            if k == "image" and isinstance(v, str):
                out.append(v)
            else:
                out += iter_images(v)
    elif isinstance(doc, list):
        for v in doc:
            out += iter_images(v)
    return out


def manifest_docs(path: Path, s: Scenario) -> list[dict]:
    text = substitute(path.read_text(), f"t-{s.id}", s.id)
    return [d for d in yaml.safe_load_all(text) if d]


def static_validate(s: Scenario) -> list[str]:
    import jsonschema

    errs: list[str] = []
    schema = json.loads(SCHEMA.read_text())
    v = jsonschema.Draft202012Validator(schema)
    for e in sorted(v.iter_errors(s.data), key=lambda e: list(e.path)):
        errs.append(f"schema: {'/'.join(map(str, e.path)) or '(root)'}: {e.message}")
    if errs:
        return errs

    # Tools the ticket needs beyond kubectl must be declared, so the pool can skip it on hosts
    # without them.
    text = yaml.safe_dump(s.data)
    if re.search(r"(^|[\s;|&(`\"'])helm\s", text) and "helm" not in s.requires:
        errs.append("uses helm: add `requires: [helm]`")
    for tool in s.missing_tools():
        errs.append(f"requires {tool}, which is not installed on this host")

    if not s.id.startswith(PREFIX[s.type] + "-"):
        errs.append(f"id {s.id} must start with {PREFIX[s.type]}- for type {s.type}")
    if not s.dir.name.startswith(s.id):
        errs.append(f"directory {s.dir.name} must start with the id {s.id}")

    kinds = [c.get("kind", "requirement") for c in s.checks]
    if "guard" not in kinds:
        errs.append("needs at least one guard check")
    if "requirement" not in kinds:
        errs.append("needs at least one requirement check")
    if sorted(h["tier"] for h in s.hints) != [1, 2, 3]:
        errs.append("hints must have tiers 1, 2 and 3")
    if s.type == "investigate":
        if not s.answer:
            errs.append("investigate tickets need an answer.prompt")
        if not s.solution.get("answer"):
            errs.append("investigate tickets need solution.answer (a snippet printing the right answer)")
    elif s.answer:
        errs.append("only investigate tickets take an answer")

    # Files referenced by steps / solution must exist; manifests must parse.
    manifests: list[Path] = []
    for where, steps in (("setup", s.setup_steps), ("teardown", s.teardown_steps)):
        for st in steps:
            for k in ("apply", "run"):
                if k in st:
                    p = s.dir / st[k]
                    if not p.is_file():
                        errs.append(f"{where}: {st[k]} does not exist")
                    elif k == "apply":
                        manifests.append(p)
    if s.solution.get("apply"):
        p = s.dir / s.solution["apply"]
        if not p.is_file():
            errs.append(f"solution.apply: {s.solution['apply']} does not exist")
        else:
            manifests.append(p)

    used_images: set[str] = set()
    setup_names: set[str] = set()
    for p in manifests:
        try:
            docs = manifest_docs(p, s)
        except yaml.YAMLError as e:
            errs.append(f"{p.relative_to(s.dir)}: invalid YAML: {e}")
            continue
        for d in docs:
            md = d.get("metadata") or {}
            if "namespace" in md:
                errs.append(f"{p.relative_to(s.dir)}: {d.get('kind')}/{md.get('name')} sets metadata.namespace")
            used_images.update(iter_images(d))
            if p.parent.name == "setup" and d.get("kind") in CLUSTER_SCOPED_KINDS:
                setup_names.add(md.get("name", ""))
    missing = used_images - set(s.images) - set(s.data.get("broken_images") or [])
    if missing:
        errs.append(f"images used in manifests but not listed in images: {sorted(missing)}")

    for c in s.cleanup:
        name = substitute(c, f"t-{s.id}", s.id).split("/", 1)[1]
        if name not in s.description and name not in setup_names:
            errs.append(f"cleanup object {c} is neither named in the description nor created by setup")

    hard_ns = re.compile(rf"(-n|--namespace)[ =]t-{re.escape(s.id)}\b")
    for c in s.checks:
        if hard_ns.search(c["run"]):
            errs.append(f"check {c['name']!r} hardcodes {hard_ns}; use $NS")
    return errs


# ---------------------------------------------------------------------------- dynamic
def cwd_for(dep: Deployer, s: Scenario) -> Path:
    """Solutions and shortcuts run where the player works: the ticket's working directory if it has one."""
    return dep.workdir(s) if s.files_dir else s.dir


def apply_solution(dep: Deployer, s: Scenario, player_kc: Path) -> None:
    ns = dep.ns(s)
    sol = s.solution
    if sol.get("apply"):
        say(f"  applying {sol['apply']} as the player", DIM)
        text = substitute((s.dir / sol["apply"]).read_text(), ns, s.id)
        dep.kube.apply(text, ns, kubeconfig=player_kc, timeout=120)
    for cmd in sol.get("commands") or []:
        say(f"  $ {cmd}", DIM)
        p = dep.kube.shell(cmd, cwd=cwd_for(dep, s), env=dep.script_env(s), timeout=180, kubeconfig=player_kc)
        if p.returncode != 0:
            raise Failed(f"solution command failed as the player ({p.returncode}): {cmd}\n{p.stdout}{p.stderr}")


def expected_answer(dep: Deployer, s: Scenario) -> str:
    p = dep.kube.shell(s.solution["answer"], cwd=s.dir, env=dep.script_env(s), timeout=60)
    if p.returncode != 0 or not p.stdout.strip():
        raise Failed(f"solution.answer produced no answer: {p.stderr}")
    return p.stdout.strip()


def checks_line(results) -> str:
    return ", ".join(f"{GREEN if r.passed else RED}{r.name}{RST}" for r in results)


def sweep_shortcut_objects(dep: Deployer, s: Scenario) -> None:
    ns = dep.ns(s)
    for kind in SHORTCUT_SWEEP_KINDS:
        p = dep.kube.kubectl(["get", kind, "-o", "name"], check=False)
        for name in p.stdout.split():
            if name.split("/", 1)[1].startswith(ns):
                dep.kube.kubectl(["delete", name, "--ignore-not-found", "--wait=false"], check=False)


def dynamic_validate(dep: Deployer, s: Scenario, solve_timeout: float, keep: bool,
                     shortcut_window: float = 40) -> float:
    t_start = time.monotonic()
    logf = lambda m: say(f"  {m}", DIM)  # noqa: E731

    say("deploy")
    kc = dep.deploy(s, logf)

    say("checks before solving (a requirement must fail)")
    answer0 = "" if s.type != "investigate" else "__no_answer__"
    res = run_checks(dep, s, answer0, lambda m: None)
    say("  " + checks_line(res))
    if not any(not r.passed and r.kind == "requirement" for r in res):
        raise Failed("no requirement check fails on the fresh deployment")

    say("apply the reference solution")
    apply_solution(dep, s, kc)
    answer = expected_answer(dep, s) if s.type == "investigate" else ""
    if answer:
        say(f"  expected answer: {answer}", DIM)
    deadline = time.monotonic() + solve_timeout
    while True:
        res = run_checks(dep, s, answer, lambda m: None)
        if all(r.passed for r in res):
            say("  " + checks_line(res))
            break
        if time.monotonic() > deadline:
            say("  " + checks_line(res))
            raise Failed(f"checks still failing {solve_timeout:.0f}s after the solution")
        time.sleep(5)

    for i, sc in enumerate(s.shortcuts, 1):
        say(f"shortcut {i}: {sc}")
        dep.deploy(s, logf)
        p = dep.kube.shell(sc, cwd=cwd_for(dep, s), env=dep.script_env(s), timeout=120)
        if s.type == "investigate":
            guess = p.stdout.strip()
            say(f"  guessed answer: {guess!r}", DIM)
        else:
            guess = ""
            if p.returncode != 0:
                say(f"  (shortcut exited {p.returncode}: {(p.stderr or p.stdout).strip()[:200]})", YEL)
            time.sleep(5)
        # Controllers converge: keep checking for a while. A tripped guard means the shortcut
        # was caught for good, so stop early.
        deadline = time.monotonic() + (0 if s.type == "investigate" else shortcut_window)
        while True:
            res = run_checks(dep, s, guess, lambda m: None)
            if all(r.passed for r in res):
                say("  " + checks_line(res))
                sweep_shortcut_objects(dep, s)
                raise Failed(f"shortcut passes every check: {sc}")
            if any(not r.passed and r.kind == "guard" for r in res) or time.monotonic() >= deadline:
                break
            time.sleep(8)
        say("  " + checks_line(res))
        sweep_shortcut_objects(dep, s)

    if keep:
        say("re-deploying and applying the solution (--keep)")
        dep.deploy(s, logf)
        apply_solution(dep, s, kc)
        say(f"left deployed in {dep.ns(s)}", YEL)
        return time.monotonic() - t_start

    say("teardown")
    dep.teardown(s, logf)
    if not dep.namespace_gone(s):
        raise Failed(f"namespace {dep.ns(s)} still exists after teardown")
    left = dep.leftover_cleanup(s)
    if left:
        raise Failed(f"cleanup objects still exist: {left}")
    p = dep.kube.kubectl(["get", "clusterrole,clusterrolebinding", "-l", f"ktl.lab/ticket={s.id}", "-o", "name"], check=False)
    if p.stdout.strip():
        raise Failed(f"player RBAC left behind: {p.stdout.split()}")
    return time.monotonic() - t_start


def k3s_version(dep: Deployer) -> str:
    p = dep.kube.kubectl(["version", "-o", "json"], check=False)
    try:
        return json.loads(p.stdout)["serverVersion"]["gitVersion"]
    except Exception:
        return "unknown"


def write_validation(s: Scenario, block: dict) -> None:
    path = s.dir / "scenario.yaml"
    text = path.read_text()
    text = re.sub(r"(?ms)^validation:\n(?:[ \t]+.*\n?|\n)*", "", text).rstrip() + "\n"
    text += "\n" + yaml.safe_dump({"validation": block}, sort_keys=False)
    path.write_text(text)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario", type=Path)
    ap.add_argument("--static-only", action="store_true")
    ap.add_argument("--keep", action="store_true", help="leave the solved scenario deployed")
    ap.add_argument("--solve-timeout", type=float, default=180)
    ap.add_argument("--shortcut-window", type=float, default=40,
                    help="seconds to keep re-checking after a shortcut (it must never pass)")
    args = ap.parse_args()

    try:
        s = load_scenario(args.scenario)
    except (yaml.YAMLError, ValueError, OSError) as e:
        say(f"✗ {args.scenario}: cannot load scenario.yaml: {e}", RED)
        return 1
    say(f"== {s.id}: {s.title}", "\033[1m")
    errs = static_validate(s)
    if errs:
        for e in errs:
            say(f"  ✗ {e}", RED)
        return 1
    say("static: ok", GREEN)
    if args.static_only:
        return 0

    cfg = load_config()
    dep = Deployer(cfg)
    try:
        secs = dynamic_validate(dep, s, args.solve_timeout, args.keep, args.shortcut_window)
    except Exception as e:
        say(f"✗ dynamic validation failed: {e}", RED)
        if not args.keep:
            try:
                dep.teardown(s, lambda m: None)
                sweep_shortcut_objects(dep, s)
            except Exception:
                pass
        if (s.data.get("validation") or {}).get("validated"):
            write_validation(s, {"validated": False, "validated_at": dt.date.today().isoformat(),
                                 "k3s_version": k3s_version(dep)})
        return 1
    write_validation(s, {
        "validated": True,
        "validated_at": dt.date.today().isoformat(),
        "k3s_version": k3s_version(dep),
        "seconds": round(secs, 1),
    })
    say(f"✓ validated in {secs:.0f}s", GREEN)
    return 0


if __name__ == "__main__":
    sys.exit(main())
