"""Thin wrapper around kubectl and shell scripts run with the admin kubeconfig."""
from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path
from typing import Mapping, Sequence

log = logging.getLogger("ktl.kube")


class KubeError(RuntimeError):
    pass


def substitute(text: str, ns: str, ticket_id: str) -> str:
    """Manifests may reference ${NS} and ${TICKET_ID}; nothing else is expanded."""
    return text.replace("${NS}", ns).replace("${TICKET_ID}", ticket_id)


class Kube:
    def __init__(self, admin_kubeconfig: Path):
        self.admin_kubeconfig = Path(admin_kubeconfig)

    def env(self, extra: Mapping[str, str] | None = None, kubeconfig: Path | None = None) -> dict[str, str]:
        env = dict(os.environ)
        env["KUBECONFIG"] = str(kubeconfig or self.admin_kubeconfig)
        if extra:
            env.update(extra)
        return env

    def kubectl(
        self,
        args: Sequence[str],
        *,
        input: str | None = None,
        timeout: float = 60,
        check: bool = True,
        kubeconfig: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        cmd = ["kubectl", *args]
        try:
            p = subprocess.run(
                cmd, input=input, capture_output=True, text=True, timeout=timeout,
                env=self.env(kubeconfig=kubeconfig),
            )
        except subprocess.TimeoutExpired as e:
            raise KubeError(f"timed out after {timeout}s: {' '.join(cmd)}") from e
        if check and p.returncode != 0:
            raise KubeError(f"{' '.join(cmd)} failed ({p.returncode}): {p.stderr.strip() or p.stdout.strip()}")
        return p

    def shell(
        self,
        script: str,
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        timeout: float = 60,
        kubeconfig: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        """Run a bash snippet. Returns the process; callers decide what exit codes mean.
        A timeout is reported as returncode 124 (like coreutils `timeout`)."""
        try:
            return subprocess.run(
                ["bash", "-c", script], cwd=cwd, capture_output=True, text=True,
                timeout=timeout, env=self.env(env, kubeconfig=kubeconfig),
            )
        except subprocess.TimeoutExpired as e:
            out = e.stdout.decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
            return subprocess.CompletedProcess(e.cmd, 124, out, f"timed out after {timeout}s")

    def apply(
        self, manifest: str, ns: str | None, *, timeout: float = 60, kubeconfig: Path | None = None,
        server_side: bool = False,
    ) -> str:
        """kubectl apply; `ns` sets the default namespace (None: objects carry their own).
        Server-side apply leaves no last-applied-configuration annotation behind."""
        ssa = ["--server-side", "--force-conflicts", "--field-manager=ktl-setup"] if server_side else []
        args = ["apply", *ssa, *(["-n", ns] if ns else []), "-f", "-"]
        p = self.kubectl(args, input=manifest, timeout=timeout, kubeconfig=kubeconfig)
        return p.stdout

    def exists(self, *args: str) -> bool:
        return self.kubectl(["get", *args, "-o", "name"], check=False).returncode == 0
