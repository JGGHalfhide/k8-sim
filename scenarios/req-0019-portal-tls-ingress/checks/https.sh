#!/usr/bin/env bash
# HTTPS through Traefik on a node's port 443, with SNI for the portal host.
host="portal.$NS.lab"
ip=$(kubectl get node ktl-agent1 -o jsonpath='{.status.addresses[?(@.type=="InternalIP")].address}')
case "$1" in
  body)
    for i in 1 2 3 4 5 6; do
      curl -sk -m 5 --resolve "$host:443:$ip" "https://$host/" 2>/dev/null | grep -qx portal && exit 0
      sleep 2
    done; exit 1 ;;
  cert)
    for i in 1 2 3 4 5 6; do
      openssl s_client -connect "$ip:443" -servername "$host" </dev/null 2>/dev/null |
        openssl x509 -noout -ext subjectAltName 2>/dev/null | grep -q "DNS:$host" && exit 0
      sleep 2
    done; exit 1 ;;
esac
exit 2
