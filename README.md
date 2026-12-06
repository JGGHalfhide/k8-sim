# K8s Ticket Lab

A single-player Kubernetes practice game. A web dashboard shows a queue of tickets: things are
broken, insecure, or requested. You resolve each one **in your own terminal with kubectl**
against a real k3s cluster. Checks verify the outcome, hints cost points, and quitting reveals
the solution.

Scenarios cover the **CKA, CKAD and CKS** curricula. Every scenario in the pool has been
validated against a live cluster: it is broken when deployed, the reference solution fixes it
*using only the player's permissions*, and known shortcuts (delete it, replace it, bind
cluster-admin…) don't pass.

```
Browser ──HTTP──▶ Backend (FastAPI + SQLite, admin kubeconfig) ──deploy/check──▶ k3s (1 server + 2 agents)
Terminal ── kubectl with a per-ticket, namespace-scoped kubeconfig ───────────────▶  one namespace per ticket
```

## Quick start

Requirements: Linux host with libvirt (you in the `libvirt` group), `kubectl`, Python ≥ 3.11,
`genisoimage`, ~10 GB RAM free for the VMs. Optional: `helm` for the Helm tickets (they stay out
of the pool without it).

```bash
# 1. Cluster: three Ubuntu VMs with k3s + add-ons (≈3 min). Writes ~/.local/share/k8s-ticket-lab/admin.kubeconfig
bash cluster/vm/provision.sh

# 2. Backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m uvicorn --app-dir backend app.main:app --host 127.0.0.1 --port 8080

# 3. Play: open http://127.0.0.1:8080, press "New shift", then Start a ticket
ln -s "$PWD/cli/ktl" ~/.local/bin/ktl          # optional terminal companion
eval "$(ktl env trb-0001)"                      # point kubectl at the ticket's kubeconfig
kubectl get pods
```

Already have a k3s/k8s cluster? Put an admin kubeconfig at
`~/.local/share/k8s-ticket-lab/admin.kubeconfig` (or set `KTL_ADMIN_KUBECONFIG`), adjust
`cluster.nodes` / `cluster.prepull` in `config.yaml`, and run `cluster/addons.sh`. A few
scenarios assume k3s specifics (Traefik, local-path); see `CLAUDE.md`.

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
| Stats per mode (All / Shifts / Quick): by type and domain, streaks, time vs par, recent queues | **Stats** | `ktl stats [shift\|quick]` |

The **Docs** strip under the top bar links the Kubernetes docs, kubectl cheat sheet, API reference,
Helm, Kustomize, Gateway API, k3s and Traefik. Each ticket also has 1–3 hand-picked reference
pages: they unlock with the second hint (the "direction" hint) and are always shown once the ticket
is resolved or forfeited, on the dashboard and in `ktl show` / `ktl hint`.

Some tickets come with files (a Helm chart, a Kustomize base): they are copied to a fresh
working directory shown on the ticket and exported as `$KTL_WORKDIR` by `ktl env`.

At most 2 tickets are active at once. Each runs in namespace `t-<id>`. Your kubeconfig has
`admin` in that namespace, read-only cluster info (nodes, PVs, StorageClasses, metrics…), and
whatever extra cluster access the ticket needs (e.g. creating a PV).

**Modes:** a **shift** is a queue of 5–10 mixed tickets; a **Quick Ticket** is a queue of one.
Either replaces the current queue. Pick **Random** or narrow to an exam or curriculum domain. A
narrowed shift drops the mixed-type rule and shrinks to the topic's size (topics with fewer than
3 tickets are quick-only). Quick tickets don't repeat any of your last 10 quick tickets.

**Which tickets you get:** each shift is a random draw that never repeats a scenario from your
last 3 shifts, and favours ones you've finished fewer times (`prefer_unseen`, `seen_penalty`), so
you see the whole pool in about 17 shifts of 7 instead of ~70 with plain random draws. Scenarios
you last forfeited or needed hints on come back twice as often (`replay_struggled`). Tickets you
leave unstarted don't count as played. All in `config.yaml` under `queue`; **Stats** shows how
much of the pool you've seen.

**Scoring:** base points by difficulty (10/20/40) × severity (low 1.0 … critical 2.0),
+20% if resolved within par time, −15% per revealed hint (max −45%), and never below 25%.
All tunable in `config.yaml`. Every shift, ticket and Resolve attempt is kept in SQLite
(`~/.local/share/k8s-ticket-lab/lab.db`); **Stats** / `ktl stats` / `GET /api/stats` summarise it.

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
tools/           validator, batch validation, catalog
cluster/         VM provisioning (libvirt + cloud-init + k3s) and add-ons
```

Runtime data (SQLite DB, kubeconfigs, ticket logs, VM ssh key) lives in
`~/.local/share/k8s-ticket-lab/`, outside the repo. Ticket setup and check output is logged to
`logs/ticket-<n>-<id>.log` there; the player only ever sees check names.

## License

MIT, see `LICENSE`. Scenarios are original; no exam questions or third-party lab text.
