"""Scenario loading. A scenario is one directory under scenarios/ holding scenario.yaml."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

TYPES = ("request", "troubleshoot", "security", "change", "rbac", "investigate")
SEVERITIES = ("critical", "high", "medium", "low")
SEVERITY_RANK = {s: i for i, s in enumerate(SEVERITIES)}  # 0 = most severe


@dataclass
class Scenario:
    dir: Path
    data: dict[str, Any] = field(repr=False)

    # Convenience accessors -------------------------------------------------
    @property
    def id(self) -> str:
        return self.data["id"]

    @property
    def title(self) -> str:
        return self.data["title"]

    @property
    def type(self) -> str:
        return self.data["type"]

    @property
    def severity(self) -> str:
        return self.data["severity"]

    @property
    def difficulty(self) -> int:
        return int(self.data["difficulty"])

    @property
    def par_seconds(self) -> int:
        return int(self.data["par_seconds"])

    @property
    def images(self) -> list[str]:
        return list(self.data.get("images") or [])

    @property
    def domains(self) -> list[str]:
        return list(self.data.get("domains") or [])

    @property
    def description(self) -> str:
        return self.data.get("description", "")

    @property
    def setup_steps(self) -> list[dict[str, Any]]:
        return list((self.data.get("setup") or {}).get("steps") or [])

    @property
    def teardown_steps(self) -> list[dict[str, Any]]:
        return list((self.data.get("teardown") or {}).get("steps") or [])

    @property
    def checks(self) -> list[dict[str, Any]]:
        return list(self.data.get("checks") or [])

    @property
    def hints(self) -> list[dict[str, Any]]:
        return sorted(self.data.get("hints") or [], key=lambda h: h["tier"])

    @property
    def solution(self) -> dict[str, Any]:
        return self.data.get("solution") or {}

    @property
    def shortcuts(self) -> list[str]:
        return list(self.data.get("shortcuts") or [])

    @property
    def cleanup(self) -> list[str]:
        return list(self.data.get("cleanup") or [])

    @property
    def answer(self) -> dict[str, Any] | None:
        return self.data.get("answer")

    @property
    def files_dir(self) -> Path | None:
        """`files/`: copied to the ticket's working directory (charts, kustomizations, …)."""
        d = self.dir / "files"
        return d if d.is_dir() else None

    @property
    def docs(self) -> list[dict[str, str]]:
        """Reference pages: shown with the tier-2 hint and once the ticket is closed."""
        return list(self.data.get("docs") or [])

    @property
    def requires(self) -> list[str]:
        """Host tools beyond kubectl that the player and checks need (e.g. helm)."""
        return list(self.data.get("requires") or [])

    def missing_tools(self) -> list[str]:
        import shutil
        return [t for t in self.requires if not shutil.which(t)]

    @property
    def player_access(self) -> dict[str, Any]:
        return self.data.get("player_access") or {}

    @property
    def validated(self) -> bool:
        return bool((self.data.get("validation") or {}).get("validated"))

    def public(self) -> dict[str, Any]:
        """Fields safe to show the player before they quit."""
        return {
            "id": self.id,
            "title": self.title,
            "type": self.type,
            "severity": self.severity,
            "difficulty": self.difficulty,
            "domains": self.domains,
            "par_seconds": self.par_seconds,
            "description": self.description,
            "hint_count": len(self.hints),
            "answer_prompt": (self.answer or {}).get("prompt"),
            "requires": self.requires,
            "has_files": self.files_dir is not None,
        }


def load_scenario(path: Path) -> Scenario:
    path = Path(path)
    if path.is_file():
        path = path.parent
    with open(path / "scenario.yaml") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict) or "id" not in data:
        raise ValueError(f"{path}: scenario.yaml has no id")
    return Scenario(dir=path.resolve(), data=data)


def load_all(scenarios_dir: Path) -> dict[str, Scenario]:
    out: dict[str, Scenario] = {}
    if not scenarios_dir.exists():
        return out
    for d in sorted(scenarios_dir.iterdir()):
        if (d / "scenario.yaml").is_file():
            s = load_scenario(d)
            if s.id in out:
                raise ValueError(f"duplicate scenario id {s.id} in {d} and {out[s.id].dir}")
            out[s.id] = s
    return out
