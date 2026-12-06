"""Load config.yaml and resolve paths."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass
class Config:
    raw: dict[str, Any]
    path: Path

    def _sect(self, name: str) -> dict[str, Any]:
        return self.raw.get(name) or {}

    @property
    def data_dir(self) -> Path:
        return Path(os.path.expanduser(os.environ.get("KTL_DATA_DIR", self.raw["data_dir"])))

    @property
    def scenarios_dir(self) -> Path:
        p = Path(os.environ.get("KTL_SCENARIOS_DIR", self.raw.get("scenarios_dir", "scenarios")))
        return p if p.is_absolute() else (self.path.parent / p)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "lab.db"

    @property
    def cluster(self) -> dict[str, Any]:
        return self._sect("cluster")

    @property
    def admin_kubeconfig(self) -> Path:
        env = os.environ.get("KTL_ADMIN_KUBECONFIG")
        if env:
            return Path(env)
        p = Path(os.path.expanduser(self.cluster.get("admin_kubeconfig", "admin.kubeconfig")))
        return p if p.is_absolute() else self.data_dir / p

    @property
    def ssh_key(self) -> Path:
        p = Path(os.path.expanduser(self.cluster.get("ssh_key", "ssh/id_ed25519")))
        return p if p.is_absolute() else self.data_dir / p

    @property
    def kubeconfig_dir(self) -> Path:
        return self.data_dir / "kubeconfigs"

    @property
    def scoring(self) -> dict[str, Any]:
        return self._sect("scoring")

    @property
    def queue(self) -> dict[str, Any]:
        return self._sect("queue")

    @property
    def server(self) -> dict[str, Any]:
        return self._sect("server")

    def ns_for(self, scenario_id: str) -> str:
        return f"{self.cluster.get('namespace_prefix', 't-')}{scenario_id}"


def load_config(path: str | Path | None = None) -> Config:
    path = Path(path or os.environ.get("KTL_CONFIG", REPO_ROOT / "config.yaml"))
    with open(path) as f:
        raw = yaml.safe_load(f) or {}
    raw.setdefault("data_dir", "~/.local/share/k8s-ticket-lab")
    return Config(raw=raw, path=path.resolve())
