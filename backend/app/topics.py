"""Topics a player can pick when starting a shift or quick ticket.

A topic is `any`, an exam (`cka`, `ckad`, `cks`) or one curriculum domain (`cka:storage`).
"""
from __future__ import annotations

from typing import Any, Iterable

from .scenarios import Scenario

EXAMS = {"cka": "CKA", "ckad": "CKAD", "cks": "CKS"}

# Domain labels as the curricula phrase them; anything missing is derived from the key.
DOMAIN_LABELS = {
    "cluster-architecture": "Cluster architecture, installation & configuration",
    "workloads-scheduling": "Workloads & scheduling",
    "services-networking": "Services & networking",
    "storage": "Storage",
    "troubleshooting": "Troubleshooting",
    "application-design": "Application design & build",
    "deployment": "Application deployment",
    "observability": "Application observability & maintenance",
    "configuration": "Application environment, configuration & security",
    "security": "Security",
    "cluster-setup": "Cluster setup",
    "cluster-hardening": "Cluster hardening",
    "system-hardening": "System hardening",
    "microservice-vulnerabilities": "Minimize microservice vulnerabilities",
    "supply-chain-security": "Supply chain security",
    "monitoring-logging-runtime-security": "Monitoring, logging & runtime security",
}


def label(topic: str) -> str:
    if topic == "any":
        return "Random"
    exam, _, dom = topic.partition(":")
    if not dom:
        return f"Any {EXAMS.get(exam, exam.upper())}"
    return f"{EXAMS.get(exam, exam.upper())}: {DOMAIN_LABELS.get(dom, dom.replace('-', ' ').capitalize())}"


def matches(s: Scenario, topic: str) -> bool:
    if topic == "any":
        return True
    if ":" in topic:
        return topic in s.domains
    return any(d.split(":", 1)[0] == topic for d in s.domains)


def valid(topic: str, pool: Iterable[Scenario]) -> bool:
    return topic == "any" or any(matches(s, topic) for s in pool)


def options(pool: Iterable[Scenario]) -> list[dict[str, Any]]:
    """Every topic with at least one scenario: Random, then per exam the exam itself and its domains."""
    pool = list(pool)
    out = [{"key": "any", "label": label("any"), "group": "", "count": len(pool)}]
    domains = sorted({d for s in pool for d in s.domains})
    for exam in EXAMS:
        n = sum(1 for s in pool if matches(s, exam))
        if not n:
            continue
        out.append({"key": exam, "label": label(exam), "group": EXAMS[exam], "count": n})
        for d in domains:
            if d.split(":", 1)[0] == exam:
                out.append({"key": d, "label": label(d).split(": ", 1)[1], "group": EXAMS[exam],
                            "count": sum(1 for s in pool if matches(s, d))})
    return out
