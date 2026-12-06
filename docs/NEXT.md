# Status and next steps

_Last updated 2026-12-06._

## Where things stand

- Engine, dashboard, `ktl` CLI, validator and 38 scenarios are done. All 38 pass live validation
  on k3s v1.37.3. 17 unit tests pass (`.venv/bin/python -m pytest -q backend/tests`).
- Cluster: libvirt VMs `ktl-server`, `ktl-agent1` and `ktl-agent2` (192.168.122.201–203).
  `cluster/vm/provision.sh` builds them and `--destroy` removes them. Admin kubeconfig, ssh key,
  DB and logs are in `~/.local/share/k8s-ticket-lab/`.
- Other VMs on the dev host (`airgap-rehearsal`, `build-node-01`, `laboratory`) are unrelated.
  Never touch them.

## Resume

```bash
virsh -c qemu:///system list --all | grep ktl     # start VMs if they are shut off: virsh start ktl-server ...
KUBECONFIG=~/.local/share/k8s-ticket-lab/admin.kubeconfig kubectl get nodes
.venv/bin/python -m uvicorn --app-dir backend app.main:app --host 127.0.0.1 --port 8080
```

The DB still holds test shift #1. Press **New shift** to start fresh, or delete
`~/.local/share/k8s-ticket-lab/lab.db` for a clean history.

## Recent gotchas worth remembering

- Setup manifests are applied **client-side** on purpose: the player's own `kubectl apply` needs
  the last-applied annotation to remove fields. sec-0003 strips that annotation in a setup step
  because it would leak the password.
- Don't `pkill -f` the uvicorn command line from a shell whose command line contains the same
  text: the shell kills itself.
- Full `tools/validate_all.sh` takes about 40 minutes. Validate batches by glob while iterating.

## Ideas / backlog

- **Content gaps:**
  - CKS supply chain (image digests, admission policy, scanning).
  - CKS system hardening: needs a new step kind that runs commands on a node over ssh.
  - Helm: install `helm` on the host first.
  - Kustomize (`kubectl -k` works now).
  - CRDs and operators.
  - Audit logging and AppArmor/seccomp profiles on nodes.
- **Domains with thin coverage:**
  - CKS monitoring/runtime (1 scenario) and cluster-setup (2).
  - CKAD observability and deployment (3 each).
- **Engine ideas:**
  - End-of-shift summary when the last ticket closes (career stats exist: **Stats** / `ktl stats`).
  - `ktl watch` that streams check results.
  - Optional time-attack mode.
- **Cluster-lifecycle tickets** (upgrade, etcd backup) don't fit the namespace model. They would
  need a dedicated throwaway VM per ticket.
