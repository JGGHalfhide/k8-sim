# K8s Ticket Lab

A single-player Kubernetes practice game. A web dashboard shows a queue of tickets: things are
broken, insecure, or requested. You resolve each one **in your own terminal with kubectl**
against a real k3s cluster. Checks verify the outcome, hints cost points, and quitting reveals
the solution.

Scenarios cover the **CKA, CKAD and CKS** curricula. Every scenario in the pool has been
validated against a live cluster: it is broken when deployed, the reference solution fixes it
*using only the player's permissions*, and known shortcuts (delete it, replace it, bind
cluster-admin…) don't pass.

![A shift in progress: the queue on the left, an open ticket with a failed check, two hints and its reference docs on the right](docs/img/dashboard.png)

```
Browser ──HTTP──▶ Backend (FastAPI + SQLite, admin kubeconfig) ──deploy/check──▶ k3s (1 server + 2 agents)
Terminal ── kubectl with a per-ticket, namespace-scoped kubeconfig ───────────────▶  one namespace per ticket
```

## Game modes

Press **New…** (or use `ktl shift` / `ktl quick`), pick a mode and a topic, then **Start**.
Starting a new queue replaces the current one.

![The New queue dialog: Shift or Quick Ticket, then Random or an exam or curriculum domain](docs/img/new.png)

| Mode | What you get | Good for |
|---|---|---|
| **Shift** | A queue of 5–10 tickets (default 7), worked in any order, at most two active at once. On **Random** a shift mixes types (at least one request, one troubleshoot and one security ticket), includes an easy one, holds at most two hard ones, and is sorted by severity. | A full practice session that feels like an on-call rotation |
| **Quick Ticket** | A queue of exactly one ticket. It never repeats any of your last 10 quick tickets. | A 5–15 minute session, or drilling a weak area |

**Topics** apply to both modes:

- **Random**: anything in the pool.
- **An exam** (Any CKA / Any CKAD / Any CKS): tickets tagged for that curriculum.
- **One curriculum domain** (e.g. *CKA: Storage*, *CKS: Cluster hardening*). The dialog shows
  how many tickets each topic has.

A shift on a narrow topic drops the mixed-type rule and shrinks to the topic's size if it has
fewer tickets than you asked for. Topics with fewer than 3 tickets are quick-only.

Stats are kept per mode (**All**, **Shifts**, **Quick tickets**).

## Getting started from scratch

### What you need

| | |
|---|---|
| **Host** | Linux with hardware virtualisation (KVM). x86_64; the VMs use the Ubuntu amd64 cloud image. |
| **Resources** | 6 vCPU and ~10 GB free RAM for the three VMs (2 vCPU / 3 GB each by default), ~25 GB disk in the libvirt `default` storage pool. |
| **Network** | Internet access for the VMs (Ubuntu image, k3s install, container images). |
| **Virtualisation** | libvirt with QEMU/KVM, `virsh`, `virt-install`, the libvirt `default` NAT network (192.168.122.0/24) and `default` storage pool. Your user in the `libvirt` group. No sudo is needed after that. |
| **Tools** | `kubectl` (includes Kustomize), Python ≥ 3.11 with `venv`, `genisoimage`, `curl`, `ssh`/`ssh-keygen`, `git`. |
| **Optional** | `helm` (tested with Helm 4): without it the Helm tickets stay out of the pool. |
| **Browser** | Any current browser, on the same machine (the backend listens on 127.0.0.1). |

Installing the packages:

```bash
# Arch
sudo pacman -S --needed libvirt qemu-base virt-install dnsmasq cdrtools kubectl helm python git openssh curl

# Debian / Ubuntu
sudo apt install libvirt-daemon-system qemu-system-x86 virtinst genisoimage python3-venv git openssh-client curl
#   kubectl and helm: install from the upstream repos (kubernetes.io/docs/tasks/tools/, helm.sh/docs/intro/install/)

# Fedora
sudo dnf install @virtualization virt-install genisoimage python3 git openssh-clients curl kubectl helm
```

### 1. Set up libvirt (once)

```bash
sudo systemctl enable --now libvirtd          # or the modular virtqemud.socket on newer distros
sudo usermod -aG libvirt "$USER"              # then log out and back in
virsh -c qemu:///system net-start default     # skip if already active
virsh -c qemu:///system net-autostart default
virsh -c qemu:///system pool-info default || {  # create the default storage pool if missing
  virsh -c qemu:///system pool-define-as default dir --target /var/lib/libvirt/images
  virsh -c qemu:///system pool-start default && virsh -c qemu:///system pool-autostart default; }
```

Check: `virsh -c qemu:///system list --all` runs without sudo.

### 2. Get the code and create the cluster

```bash
git clone https://github.com/JGGHalfhide/k8-sim.git && cd k8-sim
bash cluster/vm/provision.sh     # ≈3–5 min the first time (downloads the Ubuntu image)
```

This creates three VMs (`ktl-server`, `ktl-agent1`, `ktl-agent2`) at 192.168.122.201–203,
installs k3s, applies the add-ons (Gateway API, lab namespace) and writes the admin kubeconfig
to `~/.local/share/k8s-ticket-lab/admin.kubeconfig`. Only objects named `ktl-*` are created;
other VMs are left alone. Details and options: [`cluster/README.md`](cluster/README.md).

Check:

```bash
KUBECONFIG=~/.local/share/k8s-ticket-lab/admin.kubeconfig kubectl get nodes   # 3 nodes, Ready
```

### 3. Start the backend

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m uvicorn --app-dir backend app.main:app --host 127.0.0.1 --port 8080
```

Leave it running and open <http://127.0.0.1:8080>. All 100 scenarios should be in the pool
(fewer without `helm`).

### 4. Install the terminal companion (optional but handy)

```bash
mkdir -p ~/.local/bin && ln -s "$PWD/cli/ktl" ~/.local/bin/ktl    # ~/.local/bin must be on your PATH
ktl status
```

### 5. Play your first ticket

1. Press **New…**, choose **Quick Ticket** and **Random**, then **Start**.
2. Read the ticket and press **Start** on it. Setup takes a few seconds to a minute; the timer
   starts when the namespace is ready.
3. In a terminal, point kubectl at the ticket and work as usual:
   ```bash
   eval "$(ktl env <ticket-id>)"     # e.g. trb-0001; also shown on the ticket with a Copy button
   kubectl get pods
   ```
4. Press **Resolved** (or `ktl resolve <id>`). Failing checks are listed by name and reveal the
   next hint. Stuck? **Hint**, or **Quit** to see the solution.

### Day to day

The VMs don't autostart. After a host reboot:

```bash
for n in ktl-server ktl-agent1 ktl-agent2; do virsh -c qemu:///system start $n; done
.venv/bin/python -m uvicorn --app-dir backend app.main:app --host 127.0.0.1 --port 8080
```

Shut the VMs down with `virsh -c qemu:///system shutdown <name>`. Remove everything with
`bash cluster/vm/provision.sh --destroy` (your progress in `~/.local/share/k8s-ticket-lab/lab.db`
is kept).

**Already have a k3s/k8s cluster?** Put an admin kubeconfig at
`~/.local/share/k8s-ticket-lab/admin.kubeconfig` (or set `KTL_ADMIN_KUBECONFIG`), adjust
`cluster.nodes` / `cluster.prepull` in `config.yaml`, and run `cluster/addons.sh`. A few
scenarios assume k3s specifics (Traefik, local-path); see `CLAUDE.md`.

**Troubleshooting setup**

- *`virsh` asks for a password or says permission denied*: you're not in the `libvirt` group
  yet in this session (log out and in), or you're using `qemu:///session`; the lab uses
  `qemu:///system`.
- *A ticket stays in "Setting up" or fails*: check `kubectl get nodes` with the admin
  kubeconfig, then the ticket log in `~/.local/share/k8s-ticket-lab/logs/`.
- *Fewer scenarios than expected*: `helm` isn't on the backend's `PATH`.

## Playing

| Action | Dashboard | Terminal |
|---|---|---|
| New shift (5–10 tickets), optionally on one topic | **New…** → Shift | `ktl shift 7 [topic]` |
| One ticket on a topic (or random) | **New…** → Quick Ticket | `ktl quick [topic]` |
| List topics: `any`, an exam (`cka`), a domain (`cka:storage`) | the New dialog | `ktl topics` |
| Deploy a ticket; the timer starts when it's ready | **Start** | `ktl start trb-0001` |
| Get the ticket kubeconfig | Copy / Download | `eval "$(ktl env trb-0001)"` |
| Reveal next hint (−15% of the ticket's points each) | **Hint** | `ktl hint trb-0001` |
| Run checks. Failing reveals the next hint | **Resolved** / **Submit** | `ktl resolve trb-0001 [answer]` |
| Redeploy from scratch; timer and hints carry over | **Reset** | `ktl reset trb-0001` |
| Forfeit (0 points) and show the solution | **Quit** | `ktl quit trb-0001` |
| Delete a closed ticket's namespace once you're done exploring | **Tear down resources** | `ktl teardown trb-0001` |
| Stats per mode (All / Shifts / Quick): by type and domain, streaks, time vs par, recent queues | **Stats** | `ktl stats [shift\|quick]` |

**Ticket types:** *request* (build something new), *troubleshoot* (it's broken, find out why),
*security* (it works but it's unsafe), *change* (modify something running without an outage),
*rbac* (grant exactly the right access) and *investigate* (find a fact and submit it as the answer).

The **Docs** strip under the top bar links the Kubernetes docs, kubectl cheat sheet, API reference,
Helm, Kustomize, Gateway API, k3s and Traefik. Each ticket also has 1–3 hand-picked reference
pages: they unlock with the second hint (the "direction" hint) and are always shown once the ticket
is resolved or forfeited, on the dashboard and in `ktl show` / `ktl hint`.

![A forfeited ticket in the light theme, showing its hint, reference docs and the full solution](docs/img/dashboard-light.png)

Some tickets come with files (a Helm chart, a Kustomize base): they are copied to a fresh
working directory shown on the ticket and exported as `$KTL_WORKDIR` by `ktl env`.

A resolved or forfeited ticket keeps its namespace and your kubeconfig, so you can explore the
result or try the solution, until you tear it down. Starting a new queue tears down every kept
namespace, and kept namespaces share the active-ticket slots: starting a ticket when they are full
tears down the oldest kept one.

At most 2 tickets are active at once. Each runs in namespace `t-<id>`. Your kubeconfig has
`admin` in that namespace, read-only cluster info (nodes, PVs, StorageClasses, metrics…), and
whatever extra cluster access the ticket needs (e.g. creating a PV).

**Which tickets you get:** each shift is a random draw that never repeats a scenario from your
last 3 shifts, and favours ones you've finished fewer times (`prefer_unseen`, `seen_penalty`), so
you see the whole pool in about 17 shifts of 7 instead of ~70 with plain random draws. Scenarios
you last forfeited or needed hints on come back twice as often (`replay_struggled`). Tickets you
leave unstarted don't count as played. All in `config.yaml` under `queue`; **Stats** shows how
much of the pool you've seen.

**Scoring:** base points by difficulty (10/20/40) × severity (low 1.0 … critical 2.0),
+20% if resolved within par time, −15% per revealed hint (max −45%), and never below 25%.
Par times are set per scenario. All tunable in `config.yaml`. Every shift, ticket and Resolve
attempt is kept in SQLite (`~/.local/share/k8s-ticket-lab/lab.db`); **Stats** / `ktl stats` /
`GET /api/stats` summarise it.

![Stats: totals, streak, time vs par, pool coverage, and results by ticket type and curriculum domain](docs/img/stats.png)

## Authoring scenarios

Scenarios are YAML plus manifests and scripts under `scenarios/`, written and validated at build time
with Claude Code (see **`CLAUDE.md`** for the author role and conventions; schema in
`schemas/scenario.schema.json`).

```bash
.venv/bin/python tools/validate_scenario.py scenarios/trb-0001-checkout-crashloop           # live validation
.venv/bin/python tools/validate_scenario.py scenarios/trb-0001-checkout-crashloop --static-only
bash tools/validate_all.sh                 # everything (≈40 min); or a glob: bash tools/validate_all.sh 'sec-*'
.venv/bin/python tools/catalog.py --update # refresh the table below
.venv/bin/python tools/check_links.py      # every scenario docs link loads and its #anchor exists
.venv/bin/python -m pytest backend/tests   # engine unit tests (no cluster needed)
```

Only scenarios with `validation.validated: true` enter shifts (set
`queue.include_unvalidated: true` while developing).

## Scenario catalog

<!-- catalog:begin -->
100 scenarios: 14 change, 14 investigate, 11 rbac, 22 request, 16 security, 23 troubleshoot.

| ID | Title | Type | Sev | Diff | Domains | Validated |
|---|---|---|---|---|---|---|
| `chg-0001` | web-frontend release 2 is stuck | change | high | ● | ckad:deployment, cka:workloads-scheduling | ✓ |
| `chg-0002` | Canary release for checkout v2 | change | medium | ●● | ckad:deployment, cka:workloads-scheduling | ✓ |
| `chg-0003` | Right-size the search service | change | low | ● | ckad:configuration, cka:workloads-scheduling | ✓ |
| `chg-0004` | Cut storefront over to green | change | high | ● | ckad:deployment | ✓ |
| `chg-0005` | Pin session-cache to the cache node | change | medium | ●● | cka:workloads-scheduling, ckad:application-design | ✓ |
| `chg-0006` | pricing upgrade is stuck; roll it back | change | high | ●● | ckad:deployment, cka:cluster-architecture | ✓ |
| `chg-0007` | Ship three catalog changes as one rollout | change | medium | ●● | ckad:deployment, cka:workloads-scheduling | ✓ |
| `chg-0008` | Upgrade ledger-writer without two writers | change | high | ● | ckad:deployment, cka:workloads-scheduling | ✓ |
| `chg-0009` | Move api-gw settings into a ConfigMap | change | low | ● | ckad:configuration | ✓ |
| `chg-0010` | search-indexer gets killed while it warms up | change | medium | ●● | ckad:observability, cka:troubleshooting | ✓ |
| `chg-0011` | Send 20% of shop traffic to v2 | change | medium | ●● | cka:services-networking, ckad:deployment | ✓ |
| `chg-0012` | Turn on digest emails for notifier-api | change | low | ● | ckad:configuration, ckad:deployment | ✓ |
| `chg-0013` | Put legacy-report under a Deployment | change | medium | ● | ckad:deployment, cka:workloads-scheduling | ✓ |
| `chg-0014` | Upgrade catalog to chart 1.5.0 | change | medium | ●● | ckad:deployment, cka:cluster-architecture | ✓ |
| `inv-0001` | Which pod keeps restarting? | investigate | low | ● | cka:troubleshooting, ckad:observability | ✓ |
| `inv-0002` | Which build is pricing serving? | investigate | medium | ●● | ckad:services-networking, cka:services-networking | ✓ |
| `inv-0003` | Who is eating the memory? | investigate | high | ● | cka:troubleshooting | ✓ |
| `inv-0004` | Find the declined transaction | investigate | high | ● | ckad:observability, cka:troubleshooting | ✓ |
| `inv-0005` | What's the vendor API token? | investigate | low | ● | ckad:configuration, ckad:security | ✓ |
| `inv-0006` | Which billing revision ran 4 replicas? | investigate | low | ● | ckad:deployment, cka:cluster-architecture | ✓ |
| `inv-0007` | Which worker is on the other node? | investigate | low | ● | cka:workloads-scheduling, cka:troubleshooting | ✓ |
| `inv-0008` | Which gateway container keeps crashing? | investigate | medium | ● | ckad:observability, cka:troubleshooting | ✓ |
| `inv-0009` | Which Service routes nowhere? | investigate | medium | ● | cka:services-networking, cka:troubleshooting | ✓ |
| `inv-0010` | Which port does legacy-billing listen on? | investigate | low | ● | ckad:observability, cka:services-networking | ✓ |
| `inv-0011` | Which ServiceAccount can delete pods? | investigate | high | ●● | cka:cluster-architecture, cks:cluster-hardening | ✓ |
| `inv-0012` | What exit code did the import Job fail with? | investigate | medium | ● | ckad:observability, cka:troubleshooting | ✓ |
| `inv-0013` | Which revision enabled surge pricing? | investigate | low | ● | ckad:deployment, cka:workloads-scheduling | ✓ |
| `inv-0014` | Which render pod is burning CPU? | investigate | medium | ● | ckad:observability, cka:troubleshooting | ✓ |
| `rbac-0001` | ci-bot cannot list pods | rbac | medium | ●● | cka:cluster-architecture, cks:cluster-hardening | ✓ |
| `rbac-0002` | Give release-bot just enough access | rbac | medium | ● | cka:cluster-architecture, ckad:security | ✓ |
| `rbac-0003` | auditor gets Forbidden everywhere | rbac | low | ●● | cka:cluster-architecture, cks:cluster-hardening | ✓ |
| `rbac-0004` | config-watcher needs to read ConfigMaps from the API | rbac | medium | ●● | ckad:security, cka:cluster-architecture | ✓ |
| `rbac-0005` | deploy-bot's Role grants everything | rbac | high | ● | cks:cluster-hardening, cka:cluster-architecture | ✓ |
| `rbac-0006` | node-inspector needs to read nodes | rbac | medium | ●● | cka:cluster-architecture, cks:cluster-hardening | ✓ |
| `rbac-0007` | Read-only access for the QA team | rbac | low | ● | cka:cluster-architecture, ckad:security | ✓ |
| `rbac-0008` | metrics-agent is bound but still forbidden | rbac | medium | ● | cka:cluster-architecture, cka:troubleshooting | ✓ |
| `rbac-0009` | Issue a client certificate for jane | rbac | medium | ●●● | cka:cluster-architecture, cks:cluster-hardening | ✓ |
| `rbac-0010` | flag-reader may read one ConfigMap only | rbac | low | ●● | cks:cluster-hardening, ckad:security | ✓ |
| `rbac-0011` | inventory-sync never becomes ready | rbac | high | ● | cka:troubleshooting, ckad:security | ✓ |
| `req-0001` | Provision storage for the reports app | request | medium | ●● | cka:storage | ✓ |
| `req-0002` | Expose inventory inside and outside the cluster | request | medium | ● | ckad:services-networking, cka:services-networking | ✓ |
| `req-0003` | Route shop and blog hostnames through Ingress | request | medium | ●● | cka:services-networking, ckad:services-networking | ✓ |
| `req-0004` | Publish the API through the Gateway API | request | medium | ●●● | cka:services-networking | ✓ |
| `req-0005` | Schedule the nightly report | request | low | ● | ckad:application-design, cka:workloads-scheduling | ✓ |
| `req-0006` | Ship web access logs with a sidecar | request | medium | ●● | ckad:application-design, cka:troubleshooting | ✓ |
| `req-0007` | Autoscale the pricing API | request | medium | ●● | cka:workloads-scheduling, ckad:configuration | ✓ |
| `req-0008` | Retained storage for the archive | request | medium | ●● | cka:storage | ✓ |
| `req-0009` | Lock down database access | request | high | ●● | cka:services-networking, ckad:services-networking, cks:cluster-setup | ✓ |
| `req-0010` | Put the data team on a budget | request | low | ●● | ckad:configuration, cka:workloads-scheduling | ✓ |
| `req-0011` | Add a production overlay with Kustomize | request | medium | ●● | ckad:deployment, cka:cluster-architecture | ✓ |
| `req-0012` | Install the catalog chart with Helm | request | medium | ● | ckad:deployment, cka:cluster-architecture | ✓ |
| `req-0013` | Stateful cache with storage per replica | request | medium | ●● | cka:storage, cka:workloads-scheduling | ✓ |
| `req-0014` | Render thumbnails in parallel shards | request | low | ●● | ckad:application-design, cka:workloads-scheduling | ✓ |
| `req-0015` | Give api its keys as files and its settings as env | request | medium | ● | ckad:configuration, ckad:security | ✓ |
| `req-0016` | Protect checkout from node maintenance | request | medium | ● | cka:workloads-scheduling, ckad:application-design | ✓ |
| `req-0017` | Spread frontend evenly across nodes | request | high | ●●● | cka:workloads-scheduling, ckad:application-design | ✓ |
| `req-0018` | Run the log agent on every worker node | request | low | ● | cka:workloads-scheduling, ckad:application-design | ✓ |
| `req-0019` | Serve the portal over HTTPS | request | high | ●● | cka:services-networking, ckad:services-networking, cks:cluster-setup | ✓ |
| `req-0020` | Build the site at startup with an init container | request | low | ●● | ckad:application-design, ckad:configuration | ✓ |
| `req-0021` | Keep the old payments-db name working | request | medium | ● | ckad:services-networking, cka:services-networking | ✓ |
| `req-0022` | Make ledger-db the last pod to be evicted | request | medium | ● | ckad:configuration, cka:workloads-scheduling | ✓ |
| `sec-0001` | Audit finding on payments-worker | security | critical | ●● | cks:microservice-vulnerabilities, ckad:security | ✓ |
| `sec-0002` | Enforce the restricted Pod Security Standard | security | high | ●●● | cks:microservice-vulnerabilities, ckad:security | ✓ |
| `sec-0003` | Database password in plain sight | security | critical | ● | ckad:security, cks:microservice-vulnerabilities | ✓ |
| `sec-0004` | metrics-agent carries an API token it never uses | security | medium | ●● | cks:cluster-hardening, ckad:security | ✓ |
| `sec-0005` | Make thumbnailer's filesystem immutable | security | high | ●● | cks:monitoring-logging-runtime-security, ckad:security | ✓ |
| `sec-0006` | CI deployer is cluster-admin | security | critical | ●● | cks:cluster-hardening, cka:cluster-architecture | ✓ |
| `sec-0007` | Bring reporter up to the restricted Pod Security Standard | security | high | ●● | cks:microservice-vulnerabilities, ckad:security | ✓ |
| `sec-0008` | Pin payments-api to an immutable image | security | high | ● | cks:supply-chain-security, ckad:security | ✓ |
| `sec-0009` | Reject Deployments without a team label | security | medium | ●●● | cks:cluster-setup, cks:supply-chain-security, cka:cluster-architecture | ✓ |
| `sec-0010` | edge runs as root with SYS_ADMIN | security | critical | ● | cks:microservice-vulnerabilities, cks:system-hardening, ckad:security | ✓ |
| `sec-0011` | Other tenants can reach the internal api | security | high | ● | cks:cluster-setup, cka:services-networking | ✓ |
| `sec-0012` | Admin panel is reachable from outside the cluster | security | critical | ● | cks:cluster-setup, cka:services-networking | ✓ |
| `sec-0013` | Unknown container in storefront pods | security | critical | ● | cks:monitoring-logging-runtime-security, cks:supply-chain-security | ✓ |
| `sec-0014` | metrics shares the node's network and processes | security | high | ● | cks:microservice-vulnerabilities, cks:system-hardening | ✓ |
| `sec-0015` | Run the brochure site without root | security | medium | ●● | cks:microservice-vulnerabilities, ckad:security | ✓ |
| `sec-0016` | Replace ci's never-expiring token | security | high | ●●● | cks:cluster-hardening, ckad:security | ✓ |
| `trb-0001` | checkout-api is crash looping | troubleshoot | high | ● | cka:troubleshooting, ckad:configuration | ✓ |
| `trb-0002` | shop-api Service returns nothing | troubleshoot | high | ● | cka:services-networking, ckad:services-networking | ✓ |
| `trb-0003` | ledger pods stuck in Pending | troubleshoot | medium | ● | cka:workloads-scheduling, ckad:configuration | ✓ |
| `trb-0004` | uploader can't get its volume | troubleshoot | high | ●● | cka:storage, cka:troubleshooting | ✓ |
| `trb-0005` | catalog restarts every minute | troubleshoot | high | ● | ckad:observability, cka:troubleshooting | ✓ |
| `trb-0006` | notifier can't resolve mail-relay | troubleshoot | high | ●● | cka:services-networking, cka:troubleshooting | ✓ |
| `trb-0007` | frontend can't reach api after policy rollout | troubleshoot | critical | ●● | cka:services-networking, ckad:services-networking, cks:cluster-setup | ✓ |
| `trb-0008` | indexer keeps dying on startup | troubleshoot | medium | ●● | cka:troubleshooting, ckad:configuration | ✓ |
| `trb-0009` | orders stuck in Init | troubleshoot | high | ●● | ckad:application-design, cka:services-networking | ✓ |
| `trb-0010` | Staging deploy fails at kustomize build | troubleshoot | medium | ●● | ckad:deployment, cka:troubleshooting | ✓ |
| `trb-0011` | helm install shop fails on an existing ConfigMap | troubleshoot | medium | ●● | ckad:deployment, cka:troubleshooting | ✓ |
| `trb-0012` | orders Service has pods but no endpoints | troubleshoot | high | ● | cka:services-networking, ckad:services-networking | ✓ |
| `trb-0013` | Database migration Job keeps failing | troubleshoot | high | ● | ckad:application-design, cka:troubleshooting | ✓ |
| `trb-0014` | db-0.db-headless does not resolve | troubleshoot | high | ●● | cka:services-networking, ckad:application-design | ✓ |
| `trb-0015` | docs site behind Ingress returns 404 | troubleshoot | medium | ●● | cka:services-networking, ckad:services-networking | ✓ |
| `trb-0016` | report can't read its settings file | troubleshoot | medium | ● | ckad:configuration, cka:troubleshooting | ✓ |
| `trb-0017` | cleanup CronJob hasn't succeeded in weeks | troubleshoot | low | ● | ckad:application-design, cka:troubleshooting | ✓ |
| `trb-0018` | mailer can't reach relay after the lockdown | troubleshoot | critical | ●● | cka:services-networking, cks:cluster-setup | ✓ |
| `trb-0019` | pricing autoscaler shows <unknown> targets | troubleshoot | medium | ● | cka:workloads-scheduling, ckad:configuration | ✓ |
| `trb-0020` | ledger-api stuck in CreateContainerConfigError | troubleshoot | high | ● | ckad:configuration, cka:troubleshooting | ✓ |
| `trb-0021` | indexer-v2 is OOMKilled but sets no limit | troubleshoot | medium | ●● | cka:troubleshooting, ckad:configuration | ✓ |
| `trb-0022` | reports Deployment creates no pods | troubleshoot | high | ● | cka:troubleshooting, ckad:configuration | ✓ |
| `trb-0023` | session-cache pods stuck in Pending | troubleshoot | high | ● | cka:workloads-scheduling, cka:troubleshooting | ✓ |

**Coverage by curriculum domain** (a scenario can count toward several):

- **CKA**: cluster-architecture 17, services-networking 20, storage 4, troubleshooting 26, workloads-scheduling 21
- **CKAD**: application-design 12, configuration 17, deployment 16, observability 8, security 17, services-networking 10
- **CKS**: cluster-hardening 10, cluster-setup 7, microservice-vulnerabilities 7, monitoring-logging-runtime-security 2, supply-chain-security 3, system-hardening 2
<!-- catalog:end -->

## Changes from the design spec

The game follows `K8s Ticket Lab - Design Spec`, with these deliberate differences:

- **CLI is `ktl`, not `shift`.** `shift` is a bash builtin, so a `shift` executable would never run.
- **`player_access.cluster`**: per-ticket ClusterRole rules (e.g. create PVs, label one node).
  Without them a namespace-scoped player can't solve cluster-scoped tickets such as `req-0001`.
- **Player identity**: the per-ticket ServiceAccount lives in `ktl-system` (not the ticket
  namespace) so it doesn't show up in, or get deleted with, the player's resources. It survives
  Reset, so the kubeconfig stays valid.
- **Validator runs the solution as the player**, proving solvability with real permissions.
- New schema fields: `broken_images` (intentionally unpullable tags), `teardown.steps`
  (undo node labels, remove Retained PVs), `solution.answer` (investigate: prints the
  right answer). For investigate tickets a shortcut's stdout is a wrong guess to submit.
- **Ticket working directory** (`files/` → `$WORKDIR`) and `requires: [helm]`, for Helm and
  Kustomize tickets.
- Checks run with plain `bash -c` (no `pipefail`), matching the spec's `… | grep -qx no` idioms.

## Repo layout

```
backend/app/     FastAPI app, state machine, deploy/teardown, checker, queue, scoring
backend/tests/   unit tests (fake deployer)
web/             dashboard (vanilla HTML/JS/CSS, polls /api/state)
cli/ktl          terminal companion (stdlib Python)
scenarios/       one directory per scenario
schemas/         scenario JSON schema
tools/           validator, batch validation, catalog, docs link checker
docs/            backlog (NEXT.md) and README screenshots (img/)
cluster/         VM provisioning (libvirt + cloud-init + k3s) and add-ons
```

Runtime data (SQLite DB, kubeconfigs, ticket logs, VM ssh key) lives in
`~/.local/share/k8s-ticket-lab/`, outside the repo. Ticket setup and check output is logged to
`logs/ticket-<n>-<id>.log` there; the player only ever sees check names.

## License

MIT, see `LICENSE`. Scenarios are original; no exam questions or third-party lab text.
