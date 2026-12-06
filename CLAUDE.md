# CLAUDE.md: scenario author and validator

In this repo Claude Code **writes and validates scenarios** for K8s Ticket Lab. Players never
talk to Claude; the running game reads only validated scenario files and calls no model.

## The job

Given a brief (type, difficulty, severity, curriculum domain, one-line situation), produce one
complete scenario directory under `scenarios/<id>-<slug>/` and report it done **only after**
`tools/validate_scenario.py` passes against the live cluster:

```bash
.venv/bin/python tools/validate_scenario.py scenarios/<dir> --static-only   # schema + lint
.venv/bin/python tools/validate_scenario.py scenarios/<dir>                 # live: deploy, fail, solve, shortcuts, teardown
bash tools/validate_all.sh 'trb-*'                                           # a batch
.venv/bin/python tools/catalog.py --update                                   # refresh the README table
```

The validator rewrites the trailing `validation:` block; never write it by hand.

## Rules

- **Original content only.** No exam questions, no text from Killercoda, killer.sh or any other lab.
  Curriculum domains and public docs are fine as *topics*.
- Every scenario has **three hint tiers** (nudge → direction → near-answer), a solution,
  **at least one guard check** and **at least one shortcut**.
- Every scenario has **`docs:`**: 1–4 `{title, url}` reference pages (most specific page or
  `#anchor` first), shown with the tier-2 hint and after the ticket closes. Allowed hosts are in
  the schema (kubernetes.io, helm.sh, kubectl.docs.kubernetes.io for Kustomize,
  gateway-api.sigs.k8s.io, docs.k3s.io, doc.traefik.io). Don't link a page whose title gives away
  a troubleshooting answer more than the tier-2 hint already does. Verify with
  `.venv/bin/python tools/check_links.py '<dir glob>'` (page loads, anchor exists, no redirect).
- **Checks verify outcomes, not the commands typed.** Prefer behaviour (a request succeeds, a pod
  is admitted, `kubectl auth can-i` says no) over spec fields where practical.
- Manifests and scripts contain **no real secrets** and touch only the ticket namespace and the
  listed `cleanup` objects (plus node labels undone by `teardown`).

## Layout of a scenario

```
scenarios/trb-0042-short-slug/
  scenario.yaml        # schema: schemas/scenario.schema.json
  setup/*.yaml|*.sh    # applied/run in order by setup.steps
  checks/*.sh          # optional: long check logic (run: bash checks/foo.sh)
  solution/*.yaml      # optional: solution.apply
  teardown/*.sh        # optional: teardown.steps, run after the namespace is deleted
  files/               # optional: copied to the player's working directory (charts, kustomizations)
```

IDs are `<prefix>-NNNN` with prefix `req|trb|sec|chg|rbac|inv` matching `type`; the
directory name starts with the id. Take the next free number for the type.

## How the engine runs a scenario (design for this)

- Namespace `t-<id>`. Manifests never set `metadata.namespace`; `${NS}` and `${TICKET_ID}`
  are substituted in setup/solution manifests and `player_access` rules.
- Setup manifests are applied **client-side** (`kubectl apply`), so objects carry a
  `last-applied-configuration` annotation and the player's own `kubectl apply -f fixed.yaml` can
  remove fields. If that annotation would leak something the ticket removes (e.g. a password),
  strip it in a setup `run` step (see sec-0003).
- Steps: `apply: path`, `wait: <kubectl wait args>` (namespace and timeout added), `run: script`
  (cwd = scenario dir; env `NS`, `TICKET_ID`, `SCENARIO_DIR`, `KUBECONFIG`=admin).
- **Checks run on the host** with the admin kubeconfig, under plain `bash -c` (**no pipefail**),
  env as above plus `ANSWER`. Exit 0 = pass. Host tools: `kubectl`, coreutils, `python3`
  (use `python3 -I`). **No `jq`**: use jsonpath or python.
- Player access: the built-in `admin` ClusterRole in the namespace, plus ResourceQuota,
  LimitRange and Gateway API write access, plus cluster-wide read of nodes, PVs, StorageClasses,
  IngressClasses, GatewayClasses, CRDs and metrics. Anything else cluster-scoped goes in
  `player_access.cluster` as ClusterRole rules, scoped with `resourceNames` where possible.
- The validator applies the **solution with the player's kubeconfig**, which proves the ticket is
  solvable with the player's permissions. Solution `commands` may hardcode `t-<id>`; checks must use `$NS`.
- **Working directory:** if the scenario has `files/`, a fresh copy goes to
  `<data_dir>/work/<id>/` on Start and on Reset (`${NS}`/`${TICKET_ID}` substituted). The player
  sees the path in the dashboard and as `$KTL_WORKDIR` (from `ktl env`). Checks get it as
  `$WORKDIR`, which is how a guard proves a chart or base was left alone:
  `diff -r "$SCENARIO_DIR/files/base" "$WORKDIR/base"`. Solution commands and shortcuts run with
  cwd = the working directory.
- **Host tools:** a scenario using `helm` must declare `requires: [helm]`. Scenarios whose tools
  are missing stay out of the pool, and the validator refuses them.
- Shortcuts run with the admin kubeconfig, whose current namespace is `default`: always pass
  `-n "$NS"` (also to `helm` and `kubectl apply -k`). Solution commands run as the player, whose
  kubeconfig already points at the ticket namespace.
- Teardown order: delete namespace (pods force-deleted) → `teardown.steps` → `cleanup` objects →
  player RBAC.

## Writing good checks and shortcuts

- Think about how a player could **pass without fixing**: delete the workload, replace it,
  loosen the policy, relabel pods, bind cluster-admin, remove the probe. Each of those should be
  a `shortcuts` entry, and a guard should catch it. The validator proves each shortcut fails.
- Shortcuts run with the **admin** kubeconfig. Cluster-scoped objects a shortcut creates must be
  named with the `$NS` prefix so the validator can sweep them.
- For **investigate** tickets, a shortcut's *stdout* is submitted as the answer (a plausible wrong
  guess). `solution.answer` is a snippet printing the right answer. Randomize the answer at
  setup when you can (`$RANDOM`, `/dev/urandom`) so it can't be memorised.
- Network tests: put a `client` busybox pod in setup and `kubectl exec client -- wget -qO- -T 3 …`
  or `nc -z -w 3 host port`. Retry briefly for things controllers converge on (Ingress, Gateway).
- `kubectl auth can-i` **exits 1 when the answer is no**; `… | grep -qx no` is the idiom.
- `kubectl auth can-i --as=system:serviceaccount:$NS:<sa>` is the RBAC test of record.

## Isolation between tickets

Up to two tickets run at once on the same cluster. Never drain, cordon or taint nodes. Node
labels must be ticket-specific (e.g. value `t-<id>`) and removed by a teardown script.
Hostnames and NodePorts must be unique per scenario (use `$NS` in hostnames).

## YAML gotchas seen while authoring

- Quote any hint or description line that contains `: ` (e.g. `"set `dnsPolicy: None`"`).
- Intentionally unpullable images go in `broken_images`, not `images`.
- busybox `sh` holds a big string in memory (`x=$(head -c 30000000 /dev/zero | tr '\0' x)`):
  ~30 MB is OOMKilled at a 24Mi limit and fits in 64Mi.
- `sleep` as PID 1 ignores SIGTERM; teardown force-deletes pods so this costs nothing.

## More lessons from authoring

- `wget` exits non-zero on HTTP errors (404 from Traefik's default route), so a "can't reach"
  guard built on `! wget …` passes even when the connection works. Test reachability with
  `nc -z -w 3 <ip> <port>`; test content with `wget`.
- A deny-all *ingress* policy already blocks traffic *to* a pod: to prove an *egress*
  restriction, target something with no ingress policy (Traefik's ClusterIP, the API server).
- Setup data the player must not be able to change (expected digests, original UIDs) goes in an
  annotation on the **namespace**. The player can read it but not edit it (sec-0008, chg-0007).
- `run:` steps take no arguments: write one script per purpose.
- The player's own RoleBindings (`ktl-player-*`, label `ktl.lab/managed=true`) live in the ticket
  namespace: exclude them with `-l '!ktl.lab/managed'` when counting RoleBindings.
- `kubectl create secret/configmap --from-literal` values have no trailing newline: compare files
  one at a time rather than `cat a b`.
- Topology spread with `DoNotSchedule` counts tainted nodes as empty domains unless
  `nodeTaintsPolicy: Honor`. On this cluster that's the control plane.
- Setup scripts that write YAML with an inner heredoc need a different outer delimiter
  (`<<'SCRIPT'`).
- The validator re-checks each shortcut for `--shortcut-window` seconds (default 40) and stops
  early once a guard fails. A shortcut must never pass, not merely fail at first.

## Cluster facts (k3s, 3 VMs)

`ktl-server` (control plane, tainted `CriticalAddonsOnly=true:NoExecute`), `ktl-agent1`,
`ktl-agent2`. Bundled: Traefik (IngressClass `traefik`, GatewayClass `traefik`; Gateway listeners
must use **port 8000**; in-cluster entry `http://traefik.kube-system`), CoreDNS (`10.43.0.10`),
metrics-server, local-path StorageClass (default, WaitForFirstConsumer), kube-router
NetworkPolicy enforcement, Pod Security Admission. Host tools: kubectl (with Kustomize),
`helm` 4 (Arch package), python3 with PyYAML.
