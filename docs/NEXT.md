# Status and next steps

_Last updated 2026-12-06._

## Where things stand

- Engine, dashboard (dark by default, Stats dialog, Docs strip, New dialog with Shift / Quick Ticket
  modes and topic filter), `ktl` CLI, validator and **100 scenarios**.
  Every scenario passes live validation on k3s v1.37.3. Unit tests:
  `.venv/bin/python -m pytest -q backend/tests`.
- Pool: 23 troubleshoot, 22 request, 16 security, 14 change, 11 RBAC, 14 investigate. Six of them
  need Helm (`requires: [helm]`; Helm 4 is installed from the Arch repos). Three use Kustomize
  via `kubectl -k`.
- Cluster: libvirt VMs `ktl-server`, `ktl-agent1` and `ktl-agent2` (192.168.122.201–203).
  `cluster/vm/provision.sh` builds them and `--destroy` removes them. Admin kubeconfig, ssh key,
  DB, logs and ticket working directories are in `~/.local/share/k8s-ticket-lab/`.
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

Scenario-authoring lessons are in `CLAUDE.md` ("More lessons from authoring"). Others:

- Setup manifests are applied **client-side** on purpose: the player's own `kubectl apply` needs
  the last-applied annotation to remove fields. sec-0003 strips that annotation in a setup step
  because it would leak the password.
- Never `pkill -f <pattern>` from a shell whose own command line contains the pattern: the shell
  kills itself. Look up the PID with `pgrep` first, then `kill` it.
- Docs links rot: run `tools/check_links.py` now and then (kubernetes.io moves pages; it
  reports redirects too).
- A full sequential `tools/validate_all.sh` now takes about 2 hours. Run 3 globs in parallel (each
  ticket has its own namespace) or validate by glob while iterating.

## Ideas / backlog

- **Content gaps:**
  - CKS system hardening (AppArmor profiles on nodes, kubelet config, audit logging): needs a new
    step kind that runs commands on a node over ssh.
  - CKS image scanning (needs a scanner on the host, e.g. trivy).
  - Cluster lifecycle (upgrade, etcd backup/restore): doesn't fit the namespace model; it would
    need a throwaway VM per ticket.
  - CRDs and operators; `kubectl debug` with ephemeral containers; Kustomize components.
- **Engine ideas:**
  - End-of-shift summary when the last ticket closes (career stats exist: **Stats** / `ktl stats`).
  - `ktl watch` that streams check results.
  - Optional time-attack mode.
  - More modes on the same `shifts.mode` column (e.g. exam simulation: 2 hours, no hints, docs only).
  - Rebalance thin topics: CKS system hardening and monitoring/runtime (2 each), supply chain (3),
    storage (4) are quick-only or tiny shifts.
