#!/usr/bin/env bash
# Usage: jane.sh csr|creds. Exit 0 = pass.
csr="$NS-jane"
case "$1" in
  csr)
    [ "$(kubectl get csr "$csr" -o jsonpath='{.spec.signerName} {.status.conditions[?(@.type=="Approved")].status}')" = "kubernetes.io/kube-apiserver-client True" ] || exit 1
    exp=$(kubectl get csr "$csr" -o jsonpath='{.spec.expirationSeconds}')
    [ -n "$exp" ] && [ "$exp" -le 86400 ] || exit 1
    subj=$(kubectl get csr "$csr" -o jsonpath='{.status.certificate}' | base64 -d | openssl x509 -noout -subject -nameopt RFC2253 2>/dev/null)
    [ "$subj" = "subject=CN=jane" ] ;;
  creds)
    [ -s "$WORKDIR/jane.crt" ] && [ -s "$WORKDIR/jane.key" ] || exit 1
    [ "$(openssl x509 -in "$WORKDIR/jane.crt" -noout -pubkey 2>/dev/null)" = "$(openssl pkey -in "$WORKDIR/jane.key" -pubout 2>/dev/null)" ] || exit 1
    server=$(kubectl config view --raw --minify -o jsonpath='{.clusters[0].cluster.server}')
    ca=$(mktemp); trap 'rm -f "$ca"' EXIT
    kubectl config view --raw --minify -o jsonpath='{.clusters[0].cluster.certificate-authority-data}' | base64 -d > "$ca"
    k() { kubectl --kubeconfig=/dev/null --server="$server" --certificate-authority="$ca" \
            --client-certificate="$WORKDIR/jane.crt" --client-key="$WORKDIR/jane.key" "$@"; }
    [ "$(k auth whoami -o jsonpath='{.status.userInfo.username}')" = jane ] &&
    k -n "$NS" get pods >/dev/null &&
    ! k -n kube-system get pods >/dev/null 2>&1 ;;
esac
