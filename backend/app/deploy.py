"""Deploy and tear down a ticket: namespace, image pre-pull, setup steps,
player ServiceAccount + RBAC + kubeconfig, cleanup."""
from __future__ import annotations

import json
import logging
import shlex
import subprocess
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

import yaml

from .config import Config
from .kube import Kube, KubeError, substitute
from .scenarios import Scenario

log = logging.getLogger("ktl.deploy")

LABEL_MANAGED = "ktl.lab/managed"
LABEL_TICKET = "ktl.lab/ticket"

# Cluster-wide read access every player gets, so `kubectl get nodes`, `kubectl top`,
# `kubectl get sc,pv,ingressclass` and API discovery work from a ticket kubeconfig.
BASE_CLUSTER_ROLE = """
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRole
metadata:
  name: ktl-player-base
  labels: {ktl.lab/managed: "true"}
rules:
- apiGroups: [""]
  resources: [nodes, persistentvolumes, namespaces, componentstatuses]
  verbs: [get, list, watch]
- apiGroups: [storage.k8s.io]
  resources: [storageclasses, csidrivers, csinodes, volumeattachments]
  verbs: [get, list, watch]
- apiGroups: [networking.k8s.io]
  resources: [ingressclasses]
  verbs: [get, list, watch]
- apiGroups: [gateway.networking.k8s.io]
  resources: [gatewayclasses]
  verbs: [get, list, watch]
- apiGroups: [apiextensions.k8s.io]
  resources: [customresourcedefinitions]
  verbs: [get, list, watch]
- apiGroups: [scheduling.k8s.io]
  resources: [priorityclasses]
  verbs: [get, list, watch]
- apiGroups: [node.k8s.io]
  resources: [runtimeclasses]
  verbs: [get, list, watch]
- apiGroups: [rbac.authorization.k8s.io]
  resources: [clusterroles, clusterrolebindings]
  verbs: [get, list, watch]
- apiGroups: [admissionregistration.k8s.io]
  resources: [validatingadmissionpolicies, validatingadmissionpolicybindings]
  verbs: [get, list, watch]
- apiGroups: [metrics.k8s.io]
  resources: [nodes, pods]
  verbs: [get, list]
- apiGroups: [authorization.k8s.io]
  resources: [selfsubjectaccessreviews, selfsubjectrulesreviews]
  verbs: [create]
- nonResourceURLs: ["*"]
  verbs: [get]
"""

# Namespaced extras on top of the built-in `admin` ClusterRole, which cannot write
# ResourceQuotas or LimitRanges and doesn't cover Gateway API resources.
NS_EXTRAS_CLUSTER_ROLE = """
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRole
metadata:
  name: ktl-player-ns-extras
  labels: {ktl.lab/managed: "true"}
rules:
- apiGroups: [""]
  resources: [resourcequotas, limitranges]
  verbs: [get, list, watch, create, update, patch, delete]
- apiGroups: [gateway.networking.k8s.io]
  resources: [gateways, httproutes, grpcroutes, referencegrants]
  verbs: [get, list, watch, create, update, patch, delete]
"""

Logger = Callable[[str], None]


class DeployError(RuntimeError):
    pass


class Deployer:
    def __init__(self, cfg: Config, kube: Kube | None = None):
        self.cfg = cfg
        self.kube = kube or Kube(cfg.admin_kubeconfig)
        c = cfg.cluster
        self.sys_ns = c.get("system_namespace", "ktl-system")
        self.step_timeout = float(c.get("step_timeout_seconds", 180))
        self.setup_timeout = float(c.get("setup_timeout_seconds", 300))

    # ------------------------------------------------------------------ names
    def ns(self, s: Scenario) -> str:
        return self.cfg.ns_for(s.id)

    def sa_name(self, s: Scenario) -> str:
        return f"player-{s.id}"

    def kubeconfig_path(self, s: Scenario) -> Path:
        return self.cfg.kubeconfig_dir / f"{s.id}.kubeconfig"

    def workdir(self, s: Scenario) -> Path:
        return self.cfg.data_dir / "work" / s.id

    def script_env(self, s: Scenario, extra: dict[str, str] | None = None) -> dict[str, str]:
        env = {"NS": self.ns(s), "TICKET_ID": s.id, "SCENARIO_DIR": str(s.dir), "WORKDIR": str(self.workdir(s)),
               "ANSWER": ""}
        if extra:
            env.update(extra)
        return env

    # ------------------------------------------------------------------ base
    def ensure_base(self) -> None:
        self.kube.apply(
            f"apiVersion: v1\nkind: Namespace\nmetadata:\n  name: {self.sys_ns}\n  labels: {{{LABEL_MANAGED}: 'true'}}\n",
            None,
        )
        self.kube.apply(BASE_CLUSTER_ROLE, None)
        self.kube.apply(NS_EXTRAS_CLUSTER_ROLE, None)

    # ------------------------------------------------------------------ deploy
    def deploy(self, s: Scenario, logf: Logger = log.info, *, keep_player: bool = False) -> Path:
        """Create everything for a ticket. On failure tears down and raises DeployError.
        Returns the player kubeconfig path."""
        ns = self.ns(s)
        t0 = time.monotonic()
        try:
            self.ensure_base()
            if self.kube.exists("namespace", ns):
                logf(f"namespace {ns} already exists; tearing down leftovers first")
                self.teardown(s, logf, keep_player=keep_player)
            logf(f"creating namespace {ns}")
            self.kube.apply(
                yaml.safe_dump({
                    "apiVersion": "v1", "kind": "Namespace",
                    "metadata": {"name": ns, "labels": {LABEL_MANAGED: "true", LABEL_TICKET: s.id}},
                }),
                ns,
            )
            # The default ServiceAccount is created asynchronously; pods can't be admitted without it.
            for _ in range(30):
                if self.kube.exists("serviceaccount", "default", "-n", ns):
                    break
                time.sleep(0.5)
            self.prepull(s.images, logf)
            for i, step in enumerate(s.setup_steps):
                remaining = self.setup_timeout - (time.monotonic() - t0)
                if remaining <= 0:
                    raise DeployError(f"setup exceeded {self.setup_timeout:.0f}s")
                self.run_step(s, step, logf, timeout=min(self.step_timeout, remaining), label=f"setup step {i + 1}")
            self.write_workdir(s, logf)
            self.grant_player(s, logf)
            path = self.write_kubeconfig(s, logf)
            logf(f"ready in {time.monotonic() - t0:.1f}s")
            return path
        except Exception as e:
            logf(f"setup failed: {e}")
            try:
                self.teardown(s, logf, keep_player=keep_player)
            except Exception as te:  # pragma: no cover - best effort
                logf(f"teardown after failed setup also failed: {te}")
            raise DeployError(str(e)) from e

    def run_step(self, s: Scenario, step: dict[str, Any], logf: Logger, *, timeout: float, label: str = "step") -> None:
        ns = self.ns(s)
        if "apply" in step:
            path = s.dir / step["apply"]
            logf(f"{label}: apply {step['apply']}")
            # Client-side apply on purpose: the last-applied annotation lets the player's own
            # `kubectl apply -f fixed.yaml` remove fields (a 3-way merge needs it).
            self.kube.apply(substitute(path.read_text(), ns, s.id), ns, timeout=timeout)
        elif "wait" in step:
            logf(f"{label}: wait {step['wait']}")
            args = shlex.split(step["wait"])
            if not any(a.startswith("--timeout") for a in args):
                args.append(f"--timeout={int(timeout)}s")
            self.kube.kubectl(["wait", "-n", ns, *args], timeout=timeout + 10)
        elif "run" in step:
            logf(f"{label}: run {step['run']}")
            p = self.kube.shell(
                f"bash {shlex.quote(str(s.dir / step['run']))}", cwd=s.dir, env=self.script_env(s), timeout=timeout
            )
            for line in (p.stdout + p.stderr).strip().splitlines()[-20:]:
                logf(f"  | {line}")
            if p.returncode != 0:
                raise DeployError(f"{label} ({step['run']}) exited {p.returncode}")
        else:
            raise DeployError(f"{label}: unknown step {step!r}")

    # ------------------------------------------------------------------ images
    def prepull(self, images: list[str], logf: Logger) -> None:
        mode = self.cfg.cluster.get("prepull", "ssh")
        if not images or mode == "none":
            return
        nodes = self.cfg.cluster.get("nodes") or []
        user = self.cfg.cluster.get("ssh_user", "ktl")
        key = str(self.cfg.ssh_key)
        logf(f"pre-pulling {', '.join(images)} on {len(nodes)} nodes")
        script = " && ".join(
            f"(sudo k3s crictl inspecti -q {shlex.quote(i)} >/dev/null 2>&1 || sudo k3s crictl pull {shlex.quote(i)} >/dev/null)"
            for i in images
        )

        def pull(node: str) -> tuple[str, int, str]:
            try:
                p = subprocess.run(
                    ["ssh", "-i", key, "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
                     "-o", "LogLevel=ERROR", "-o", "ConnectTimeout=5", "-o", "BatchMode=yes", f"{user}@{node}", script],
                    capture_output=True, text=True, timeout=self.step_timeout,
                )
                return node, p.returncode, p.stderr.strip()
            except subprocess.TimeoutExpired:
                return node, 124, "timed out"

        with ThreadPoolExecutor(max_workers=max(1, len(nodes))) as ex:
            for node, rc, err in ex.map(pull, nodes):
                if rc != 0:
                    # Not fatal: the kubelet will pull on demand. Logged so slow setups are explainable.
                    logf(f"pre-pull on {node} failed ({rc}): {err[:200]}")

    # ------------------------------------------------------------------ player access
    def grant_player(self, s: Scenario, logf: Logger) -> None:
        ns, sa, sys_ns = self.ns(s), self.sa_name(s), self.sys_ns
        logf(f"granting player access ({sys_ns}/{sa})")
        subject = [{"kind": "ServiceAccount", "name": sa, "namespace": sys_ns}]
        meta = lambda name, **kw: {"name": name, "labels": {LABEL_MANAGED: "true", LABEL_TICKET: s.id}, **kw}  # noqa: E731
        docs: list[dict[str, Any]] = [
            {"apiVersion": "v1", "kind": "ServiceAccount", "metadata": meta(sa, namespace=sys_ns)},
            {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding",
             "metadata": meta("ktl-player-admin", namespace=ns),
             "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": "admin"},
             "subjects": subject},
            {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding",
             "metadata": meta("ktl-player-extras", namespace=ns),
             "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": "ktl-player-ns-extras"},
             "subjects": subject},
            {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRoleBinding",
             "metadata": meta(f"ktl-player-{s.id}-base"),
             "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": "ktl-player-base"},
             "subjects": subject},
        ]
        cluster_rules = (s.player_access or {}).get("cluster") or []
        if cluster_rules:
            rules = json.loads(substitute(json.dumps(cluster_rules), ns, s.id))
            docs += [
                {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRole",
                 "metadata": meta(f"ktl-player-{s.id}"), "rules": rules},
                {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRoleBinding",
                 "metadata": meta(f"ktl-player-{s.id}"),
                 "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": f"ktl-player-{s.id}"},
                 "subjects": subject},
            ]
        self.kube.apply(yaml.safe_dump_all(docs), None)

    def write_kubeconfig(self, s: Scenario, logf: Logger) -> Path:
        admin = yaml.safe_load(self.cfg.admin_kubeconfig.read_text())
        ctx_name = admin.get("current-context")
        ctx = next(c["context"] for c in admin["contexts"] if c["name"] == ctx_name)
        cluster = next(c["cluster"] for c in admin["clusters"] if c["name"] == ctx["cluster"])
        hours = int(self.cfg.cluster.get("player_token_hours", 24))
        token = self.kube.kubectl(
            ["create", "token", self.sa_name(s), "-n", self.sys_ns, f"--duration={hours}h"]
        ).stdout.strip()
        name = f"ktl-{s.id}"
        kc = {
            "apiVersion": "v1", "kind": "Config", "current-context": name,
            "clusters": [{"name": "ktl", "cluster": {
                k: v for k, v in cluster.items() if k in ("server", "certificate-authority-data", "certificate-authority")
            }}],
            "users": [{"name": name, "user": {"token": token}}],
            "contexts": [{"name": name, "context": {"cluster": "ktl", "user": name, "namespace": self.ns(s)}}],
        }
        path = self.kubeconfig_path(s)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(kc, sort_keys=False))
        path.chmod(0o600)
        logf(f"wrote player kubeconfig {path}")
        return path

    # ------------------------------------------------------------------ teardown
    def write_workdir(self, s: Scenario, logf: Logger) -> None:
        """Fresh copy of the scenario's files/ (on Start and on Reset), ${NS}/${TICKET_ID} substituted."""
        wd = self.workdir(s)
        shutil.rmtree(wd, ignore_errors=True)
        if not s.files_dir:
            return
        shutil.copytree(s.files_dir, wd)
        for f in wd.rglob("*"):
            if f.is_file():
                try:
                    text = f.read_text()
                except UnicodeDecodeError:
                    continue
                if "${" in text:
                    f.write_text(substitute(text, self.ns(s), s.id))
        logf(f"wrote working directory {wd}")

    def teardown(self, s: Scenario, logf: Logger = log.info, *, keep_player: bool = False) -> None:
        ns = self.ns(s)
        # Namespace first: PVs, for example, can't go while a PVC in the namespace still holds them.
        if self.kube.exists("namespace", ns):
            logf(f"deleting namespace {ns}")
            self.kube.kubectl(["delete", "namespace", ns, "--wait=false"], check=False)
            # Scenario workloads are throwaway; don't wait out 30s grace periods on `sleep` containers.
            self.kube.kubectl(["delete", "pods", "--all", "-n", ns, "--force", "--grace-period=0", "--wait=false"],
                              check=False, timeout=60)
            self.kube.kubectl(["wait", "--for=delete", f"namespace/{ns}", "--timeout=180s"], check=False, timeout=190)
        # Scenario teardown steps run once the namespace is gone (e.g. remove node labels,
        # delete Retained PVs that dynamic provisioning left behind).
        for i, step in enumerate(s.teardown_steps):
            try:
                self.run_step(s, step, logf, timeout=self.step_timeout, label=f"teardown step {i + 1}")
            except (DeployError, KubeError) as e:
                logf(f"teardown step {i + 1} failed (continuing): {e}")
        for obj in s.cleanup:
            obj = substitute(obj, ns, s.id)
            logf(f"deleting {obj}")
            self.kube.kubectl(["delete", obj, "--ignore-not-found", "--wait=true", "--timeout=90s"], check=False, timeout=100)
        # Ticket-labelled cluster objects (player ClusterRoles/Bindings), except when only resetting.
        if not keep_player:
            for kind in ("clusterrolebinding", "clusterrole"):
                self.kube.kubectl(["delete", kind, "-l", f"{LABEL_TICKET}={s.id}", "--ignore-not-found"], check=False)
            self.kube.kubectl(
                ["delete", "serviceaccount", self.sa_name(s), "-n", self.sys_ns, "--ignore-not-found"], check=False
            )
            self.kubeconfig_path(s).unlink(missing_ok=True)
            shutil.rmtree(self.workdir(s), ignore_errors=True)

    def namespace_gone(self, s: Scenario) -> bool:
        return not self.kube.exists("namespace", self.ns(s))

    def leftover_cleanup(self, s: Scenario) -> list[str]:
        ns = self.ns(s)
        return [o for o in (substitute(c, ns, s.id) for c in s.cleanup) if self.kube.exists(o)]

