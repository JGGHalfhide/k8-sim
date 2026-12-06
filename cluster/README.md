# Cluster

The game needs one k3s cluster: a server (control plane) and two agents (workloads), as
VMs on the same host as the backend.

## Provision with libvirt (default)

```bash
bash cluster/vm/provision.sh            # create ktl-server, ktl-agent1, ktl-agent2 and install k3s
bash cluster/vm/provision.sh --destroy  # remove them (and their volumes / DHCP reservations)
```

What it does, using only libvirt (`qemu:///system`, no sudo; your user needs the `libvirt` group):

1. Generates an ssh key and k3s token in `~/.local/share/k8s-ticket-lab/` (mode 600).
2. Creates three qcow2 disks backed by the Ubuntu 26.04 cloud image in the `default` pool
   (downloads it if missing), plus a cloud-init seed ISO each (user `ktl`, your lab key).
3. Reserves `192.168.122.201-203` in the `default` network's DHCP and boots the VMs
   (2 vCPU / 3 GB / 20 GB each; override with `VCPUS`, `MEMORY_MB`, `DISK_GB`).
4. Installs k3s (`K3S_CHANNEL`, default `stable`) over ssh. The server gets
   `--node-taint CriticalAddonsOnly=true:NoExecute` so ticket workloads land on the agents.
5. Writes `admin.kubeconfig` and runs `addons.sh`.

Only objects named `ktl-*` are created; existing VMs are not touched.

## Add-ons (`addons.sh`)

- Traefik's **Gateway API provider** (via a `HelmChartConfig`), which installs the Gateway API
  CRDs and GatewayClass `traefik`. Gateway listeners must use port 8000 (Traefik's `web` entrypoint).
- Namespace `ktl-system`, which holds per-ticket player ServiceAccounts.

k3s already bundles CoreDNS, metrics-server, the local-path provisioner (default
StorageClass), Traefik (IngressClass `traefik`) and NetworkPolicy enforcement.

## Using another cluster

Any conformant cluster works for most scenarios. Point the backend at its admin kubeconfig
(`KTL_ADMIN_KUBECONFIG` or `cluster.admin_kubeconfig`), set `cluster.prepull: none` unless the
nodes are k3s and reachable over ssh, and re-run the validator. Scenarios that rely on Traefik,
local-path or the `ktl-agent2` node name fail validation elsewhere and drop out of the pool.
