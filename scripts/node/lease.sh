#!/bin/sh
set -eu
case "$1" in
    deconfig)
        ip -4 addr flush dev "$interface"
        ;;
    bound|renew)
        ip address replace "$ip/24" dev "$interface"
        ip route replace default via "$router" dev "$interface"
        printf 'nameserver %s\n' "$dns" > /etc/resolv.conf
        printf '%s %s %s\n' "$ip" "$router" "$dns" > /run/lease
        ;;
esac
