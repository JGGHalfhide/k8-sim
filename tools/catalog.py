#!/usr/bin/env python3
"""Print the scenario catalog as a Markdown table (used in README.md) and a domain coverage summary.

    python tools/catalog.py            # table + coverage
    python tools/catalog.py --update   # rewrite the catalog section of README.md in place
"""
from __future__ import annotations

import collections
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))
from app.scenarios import SEVERITY_RANK, load_all  # noqa: E402

BEGIN, END = "<!-- catalog:begin -->", "<!-- catalog:end -->"


def render() -> str:
    scen = sorted(load_all(REPO / "scenarios").values(), key=lambda s: (s.type, s.id))
    rows = ["| ID | Title | Type | Sev | Diff | Domains | Validated |", "|---|---|---|---|---|---|---|"]
    for s in scen:
        rows.append(
            f"| `{s.id}` | {s.title} | {s.type} | {s.severity} | {'●' * s.difficulty} | "
            f"{', '.join(s.domains)} | {'✓' if s.validated else '✗'} |"
        )
    by_exam: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for s in scen:
        for d in s.domains:
            exam, dom = d.split(":", 1)
            by_exam[exam][dom] += 1
    cov = ["", "**Coverage by curriculum domain** (a scenario can count toward several):", ""]
    for exam in ("cka", "ckad", "cks"):
        parts = ", ".join(f"{d} {n}" for d, n in sorted(by_exam[exam].items()))
        cov.append(f"- **{exam.upper()}**: {parts}")
    types = collections.Counter(s.type for s in scen)
    head = f"{len(scen)} scenarios: " + ", ".join(f"{n} {t}" for t, n in sorted(types.items())) + "."
    return "\n".join([head, "", *rows, *cov])


def main() -> None:
    text = render()
    if "--update" in sys.argv:
        readme = REPO / "README.md"
        body = readme.read_text()
        new = re.sub(re.escape(BEGIN) + r".*?" + re.escape(END), f"{BEGIN}\n{text}\n{END}", body, flags=re.S)
        readme.write_text(new)
        print("README.md catalog updated")
    else:
        print(text)


if __name__ == "__main__":
    main()
