#!/usr/bin/env bash
# Provision the K8s Ticket Lab cluster: one k3s server + two agents as libvirt VMs.
#
#   bash cluster/vm/provision.sh            # create VMs, install k3s, write admin kubeconfig
#   bash cluster/vm/provision.sh --destroy  # remove the VMs and their volumes
#
# Everything is created through libvirt (qemu:///system) so no sudo is needed,
# only membership in the `libvirt` group. Names are prefixed `ktl-` and nothing
# else on the host is touched, except DHCP host reservations added to the
# `default` network for the three lab MACs.
set -euo pipefail

: "${LIBVIRT_URI:=qemu:///system}"
: "${POOL:=default}"
: "${NETWORK:=default}"
: "${BASE_IMAGE:=ubuntu-26.04-server-cloudimg-amd64.img}"   # volume in $POOL
: "${BASE_IMAGE_URL:=https://cloud-images.ubuntu.com/releases/26.04/release/ubuntu-26.04-server-cloudimg-amd64.img}"
: "${DISK_GB:=20}"
: "${VCPUS:=2}"
: "${MEMORY_MB:=3072}"
: "${K3S_CHANNEL:=stable}"
: "${DATA_DIR:=$HOME/.local/share/k8s-ticket-lab}"

# name  mac                ip
NODES=(
  "ktl-server 52:54:00:4b:74:01 192.168.122.201"
  "ktl-agent1 52:54:00:4b:74:02 192.168.122.202"
  "ktl-agent2 52:54:00:4b:74:03 192.168.122.203"
)
SERVER_IP=192.168.122.201

virsh() { command virsh -c "$LIBVIRT_URI" "$@"; }
log() { printf '\033[1;36m==>\033[0m %s\n' "$*"; }

SSH_KEY="$DATA_DIR/ssh/id_ed25519"
SSH_OPTS=(-i "$SSH_KEY" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o ConnectTimeout=5)
ssh_node() { local ip=$1; shift; ssh "${SSH_OPTS[@]}" "ktl@$ip" "$@"; }

destroy() {
  for n in "${NODES[@]}"; do
    read -r name mac ip <<<"$n"
    if virsh dominfo "$name" &>/dev/null; then
      log "destroying $name"
      virsh destroy "$name" &>/dev/null || true
      virsh undefine "$name" --nvram &>/dev/null || virsh undefine "$name" || true
    fi
    for v in "$name.qcow2" "$name-seed.iso"; do
      virsh vol-info --pool "$POOL" "$v" &>/dev/null && virsh vol-delete --pool "$POOL" "$v" >/dev/null && log "deleted volume $v"
    done
    virsh net-update "$NETWORK" delete ip-dhcp-host "<host mac='$mac' name='$name' ip='$ip'/>" --live --config &>/dev/null || true
  done
  rm -f "$DATA_DIR/admin.kubeconfig"
}

if [[ "${1:-}" == "--destroy" ]]; then destroy; exit 0; fi

mkdir -p "$DATA_DIR/ssh" "$DATA_DIR/seed"
chmod 700 "$DATA_DIR"
[[ -f "$SSH_KEY" ]] || ssh-keygen -q -t ed25519 -N '' -C ktl-lab -f "$SSH_KEY"
[[ -f "$DATA_DIR/k3s-token" ]] || head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n' >"$DATA_DIR/k3s-token"
chmod 600 "$DATA_DIR/k3s-token"
TOKEN=$(cat "$DATA_DIR/k3s-token")
PUBKEY=$(cat "$SSH_KEY.pub")

if ! virsh vol-info --pool "$POOL" "$BASE_IMAGE" &>/dev/null; then
  log "base image $BASE_IMAGE not in pool $POOL; downloading"
  tmp=$(mktemp -d)
  curl -fL -o "$tmp/base.img" "$BASE_IMAGE_URL"
  virsh vol-create-as "$POOL" "$BASE_IMAGE" "$(stat -c %s "$tmp/base.img")" --format qcow2
  virsh vol-upload --pool "$POOL" "$BASE_IMAGE" "$tmp/base.img"
  rm -rf "$tmp"
fi

for n in "${NODES[@]}"; do
  read -r name mac ip <<<"$n"
  if virsh dominfo "$name" &>/dev/null; then log "$name already exists, skipping create"; continue; fi

  log "reserving $ip for $name"
  virsh net-update "$NETWORK" add ip-dhcp-host "<host mac='$mac' name='$name' ip='$ip'/>" --live --config >/dev/null 2>&1 || true

  log "creating disk for $name"
  virsh vol-create-as "$POOL" "$name.qcow2" "${DISK_GB}G" --format qcow2 \
    --backing-vol "$BASE_IMAGE" --backing-vol-format qcow2 >/dev/null

  seed="$DATA_DIR/seed/$name"
  mkdir -p "$seed"
  cat >"$seed/meta-data" <<EOF
instance-id: $name
local-hostname: $name
EOF
  cat >"$seed/user-data" <<EOF
#cloud-config
hostname: $name
users:
  - name: ktl
    sudo: ALL=(ALL) NOPASSWD:ALL
    shell: /bin/bash
    ssh_authorized_keys:
      - $PUBKEY
package_update: false
runcmd:
  - [sh, -c, 'echo "br_netfilter" > /etc/modules-load.d/k3s.conf; modprobe br_netfilter || true']
EOF
  genisoimage -quiet -output "$seed/seed.iso" -volid cidata -joliet -rock "$seed/user-data" "$seed/meta-data"
  virsh vol-create-as "$POOL" "$name-seed.iso" "$(stat -c %s "$seed/seed.iso")" --format raw >/dev/null
  virsh vol-upload --pool "$POOL" "$name-seed.iso" "$seed/seed.iso"

  log "starting $name"
  virt-install --connect "$LIBVIRT_URI" --import --name "$name" \
    --memory "$MEMORY_MB" --vcpus "$VCPUS" \
    --disk "vol=$POOL/$name.qcow2,bus=virtio" \
    --disk "vol=$POOL/$name-seed.iso,device=cdrom" \
    --network "network=$NETWORK,mac=$mac,model=virtio" \
    --osinfo detect=on,require=off \
    --graphics none --noautoconsole >/dev/null
done

wait_ssh() {
  local ip=$1
  for _ in $(seq 1 90); do
    ssh_node "$ip" 'test -f /var/lib/cloud/instance/boot-finished' &>/dev/null && return 0
    sleep 5
  done
  echo "timed out waiting for ssh on $ip" >&2; return 1
}

for n in "${NODES[@]}"; do read -r name mac ip <<<"$n"; log "waiting for $name ($ip)"; wait_ssh "$ip"; done

log "installing k3s server"
ssh_node "$SERVER_IP" "command -v k3s >/dev/null || curl -sfL https://get.k3s.io | sudo INSTALL_K3S_CHANNEL=$K3S_CHANNEL K3S_TOKEN=$TOKEN sh -s - server \
  --write-kubeconfig-mode 600 --tls-san $SERVER_IP --node-ip $SERVER_IP \
  --node-taint CriticalAddonsOnly=true:NoExecute"

for n in "${NODES[@]:1}"; do
  read -r name mac ip <<<"$n"
  log "installing k3s agent on $name"
  ssh_node "$ip" "command -v k3s >/dev/null || curl -sfL https://get.k3s.io | sudo INSTALL_K3S_CHANNEL=$K3S_CHANNEL K3S_URL=https://$SERVER_IP:6443 K3S_TOKEN=$TOKEN sh -s - agent --node-ip $ip"
done

log "writing admin kubeconfig"
ssh_node "$SERVER_IP" 'sudo cat /etc/rancher/k3s/k3s.yaml' | sed "s/127.0.0.1/$SERVER_IP/; s/: default$/: ktl-admin/" >"$DATA_DIR/admin.kubeconfig"
chmod 600 "$DATA_DIR/admin.kubeconfig"

export KUBECONFIG="$DATA_DIR/admin.kubeconfig"
log "waiting for 3 Ready nodes"
for _ in $(seq 1 60); do
  [[ $(kubectl get nodes --no-headers 2>/dev/null | grep -c ' Ready') -eq 3 ]] && break
  sleep 5
done
kubectl get nodes -o wide

log "installing lab add-ons"
bash "$(dirname "$0")/../addons.sh"
log "done. admin kubeconfig: $DATA_DIR/admin.kubeconfig"
