"""Run a scenario's check scripts and collect named pass/fail results.
Only names and results leave this module; script output goes to the backend log."""
from __future__ import annotations

import logging
from dataclasses import asdict, dataclass

from .deploy import Deployer
from .scenarios import Scenario

log = logging.getLogger("ktl.checker")


@dataclass
class CheckResult:
    name: str
    kind: str
    passed: bool

    def dict(self) -> dict:
        return asdict(self)


def run_checks(dep: Deployer, s: Scenario, answer: str = "", logf=log.info) -> list[CheckResult]:
    default_timeout = float(dep.cfg.cluster.get("check_timeout_seconds", 60))
    env = dep.script_env(s, {"ANSWER": (answer or "").strip()})
    results: list[CheckResult] = []
    for c in s.checks:
        timeout = float(c.get("timeout_seconds", default_timeout))
        p = dep.kube.shell(c["run"], cwd=s.dir, env=env, timeout=timeout)
        ok = p.returncode == 0
        kind = c.get("kind", "requirement")
        logf(f"check [{kind}] {'PASS' if ok else 'FAIL'}: {c['name']}")
        if not ok:
            for line in (p.stdout + p.stderr).strip().splitlines()[-10:]:
                logf(f"  | {line}")
        results.append(CheckResult(name=c["name"], kind=kind, passed=ok))
    return results


def all_passed(results: list[CheckResult]) -> bool:
    return bool(results) and all(r.passed for r in results)
