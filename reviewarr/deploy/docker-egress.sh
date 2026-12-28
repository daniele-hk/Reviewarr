#!/bin/bash
# Reviewarr: OPTIONAL outgoing-traffic filter for the container (Linux host with Docker and iptables, e.g. Unraid).
#
# Reviewarr already refuses to fetch private addresses for the sites users can type in (feeds, articles, images).
# This filter is a second fence at the network level: the container can reach the internet, plus the local
# addresses you list (Plex, Tautulli, Radarr, Sonarr, your DNS server), and nothing else on your LAN or Docker
# networks. If something inside the app ever got past its own checks, it still could not reach your router,
# NAS admin pages or other containers.
#
# Needs: the container on a USER-DEFINED Docker network with a known subnet, e.g.
#   docker network create --subnet 172.30.0.0/24 reviewarr-net
#   (Unraid: Settings > Docker > enable "Preserve user defined networks", then set Network Type = reviewarr-net)
# On the default "bridge" network the container shares the subnet with other containers: do not use it there.
#
# Usage (as root on the host):
#   ./docker-egress.sh --subnet 172.30.0.0/24 --allow 192.168.1.20 --allow 192.168.1.21:7878 --dns 192.168.1.1
#   ./docker-egress.sh --subnet 172.30.0.0/24 --subnet6 fd00:30::/64 ...    (when the network also has IPv6)
#   ./docker-egress.sh --print ...    shows the rules without applying them
#   ./docker-egress.sh --remove       removes everything this script added (rollback)
#
#   --allow IP[:PORT]   a local address Reviewarr must reach (an integration). Repeat as needed. Without a port,
#                       every port of that address. Use fixed addresses (give integration containers a fixed IP).
#   --dns IP            your DNS server, when it is a local address (router, Pi-hole). Port 53 only.
#
# The rules sit in the DOCKER-USER chain, which Docker leaves alone, so they survive Docker restarts but not a
# reboot: on Unraid run this script at array start (User Scripts plugin), after Docker is up.
# Not covered: addresses of the host itself (its LAN IP, the network gateway): those are not forwarded traffic. On
# Unraid that includes its admin page. IPv6 is filtered only with --subnet6; devices at home that have a public IPv6
# address are not refused even then.
set -euo pipefail

CHAIN=REVIEWARR-EGRESS
SUBNET=""
SUBNET6=""
ALLOW=()
DNS=()
PRINT=0
REMOVE=0

V4_PRIVATE="0.0.0.0/8 10.0.0.0/8 100.64.0.0/10 127.0.0.0/8 169.254.0.0/16 172.16.0.0/12 192.0.0.0/24 192.168.0.0/16 198.18.0.0/15 224.0.0.0/4 240.0.0.0/4"
V6_PRIVATE="::1/128 ::/128 ::ffff:0:0/96 64:ff9b::/96 100::/64 fc00::/7 fe80::/10 ff00::/8"

die() { echo "docker-egress: $*" >&2; exit 1; }
is_v4() { [[ $1 =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; }
is_v4net() { [[ $1 =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}/[0-9]{1,2}$ ]]; }
is_v6net() { [[ $1 =~ ^[0-9a-fA-F:]+/[0-9]{1,3}$ ]]; }
is_port() { [[ $1 =~ ^[0-9]{1,5}$ ]] && [ "$1" -ge 1 ] && [ "$1" -le 65535 ]; }

while [ $# -gt 0 ]; do
  case "$1" in
    --subnet)  [ $# -ge 2 ] || die "--subnet needs a value"; SUBNET=$2; shift 2 ;;
    --subnet6) [ $# -ge 2 ] || die "--subnet6 needs a value"; SUBNET6=$2; shift 2 ;;
    --allow)   [ $# -ge 2 ] || die "--allow needs a value"; ALLOW+=("$2"); shift 2 ;;
    --dns)     [ $# -ge 2 ] || die "--dns needs a value"; DNS+=("$2"); shift 2 ;;
    --print)   PRINT=1; shift ;;
    --remove)  REMOVE=1; shift ;;
    -h|--help) sed -n '2,31p' "$0"; exit 0 ;;
    *) die "unknown option: $1 (see --help)" ;;
  esac
done

run() {   # run, or only show with --print
  if [ "$PRINT" = 1 ]; then echo "$*"; else "$@"; fi
}

remove_from() {   # $1 = iptables or ip6tables
  local t=$1
  command -v "$t" >/dev/null 2>&1 || return 0
  # every jump from DOCKER-USER to our chain, then the chain itself
  while "$t" -w -S DOCKER-USER 2>/dev/null | grep -q -- "-j $CHAIN"; do
    local rule
    rule=$("$t" -w -S DOCKER-USER | grep -- "-j $CHAIN" | head -n1 | sed 's/^-A /-D /')
    # shellcheck disable=SC2086
    run "$t" -w $rule
    [ "$PRINT" = 1 ] && break
  done
  if "$t" -w -L "$CHAIN" -n >/dev/null 2>&1; then
    run "$t" -w -F "$CHAIN"
    run "$t" -w -X "$CHAIN"
  fi
}

if [ "$REMOVE" = 1 ]; then
  [ "$PRINT" = 1 ] || [ "$(id -u)" = 0 ] || die "run as root (nothing was removed)"
  remove_from iptables
  remove_from ip6tables
  echo "docker-egress: rules removed"
  exit 0
fi

[ -n "$SUBNET" ] || die "--subnet is required (the subnet of Reviewarr's user-defined Docker network)"
is_v4net "$SUBNET" || die "--subnet must look like 172.30.0.0/24"
[ -z "$SUBNET6" ] || is_v6net "$SUBNET6" || die "--subnet6 must look like fd00:30::/64"
for a in "${ALLOW[@]+"${ALLOW[@]}"}"; do
  ip=${a%%:*}; port=${a#*:}; [ "$port" = "$a" ] && port=""
  is_v4 "$ip" || die "--allow $a: an IPv4 address, optionally with :PORT (IPv6 integrations: add rules by hand)"
  [ -z "$port" ] || is_port "$port" || die "--allow $a: bad port"
done
for d in "${DNS[@]+"${DNS[@]}"}"; do is_v4 "$d" || die "--dns $d: an IPv4 address"; done
[ "$PRINT" = 1 ] || [ "$(id -u)" = 0 ] || die "run as root"
[ "$PRINT" = 1 ] || iptables -w -L DOCKER-USER -n >/dev/null 2>&1 || die "no DOCKER-USER chain: is Docker running with iptables?"

if [ -z "$SUBNET6" ] && command -v docker >/dev/null 2>&1; then   # IPv6 left open without a word would be a hole
  for n in $(docker network ls -q 2>/dev/null); do
    if docker network inspect "$n" --format '{{.EnableIPv6}} {{range .IPAM.Config}}{{.Subnet}} {{end}}' 2>/dev/null | grep -q "^true .*$SUBNET "; then
      echo "docker-egress: WARNING: this network has IPv6 too and it is NOT filtered: add --subnet6" >&2
    fi
  done
fi

# start clean: applying twice gives the same rules, never duplicates
remove_from iptables
[ -z "$SUBNET6" ] || remove_from ip6tables

# ---- IPv4 ----
run iptables -w -N "$CHAIN"
run iptables -w -A "$CHAIN" -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN   # answers (e.g. to your browser)
for d in "${DNS[@]+"${DNS[@]}"}"; do
  run iptables -w -A "$CHAIN" -d "$d" -p udp --dport 53 -j RETURN
  run iptables -w -A "$CHAIN" -d "$d" -p tcp --dport 53 -j RETURN
done
for a in "${ALLOW[@]+"${ALLOW[@]}"}"; do
  ip=${a%%:*}; port=${a#*:}; [ "$port" = "$a" ] && port=""
  if [ -n "$port" ]; then
    run iptables -w -A "$CHAIN" -d "$ip" -p tcp --dport "$port" -j RETURN
  else
    run iptables -w -A "$CHAIN" -d "$ip" -j RETURN
  fi
done
for net in $V4_PRIVATE; do
  # reject (not drop): the app gets an immediate error instead of waiting for a timeout
  run iptables -w -A "$CHAIN" -d "$net" -p tcp -j REJECT --reject-with tcp-reset
  run iptables -w -A "$CHAIN" -d "$net" -j REJECT --reject-with icmp-admin-prohibited
done
run iptables -w -A "$CHAIN" -j RETURN                                               # the internet
run iptables -w -I DOCKER-USER 1 -s "$SUBNET" -j "$CHAIN"

# ---- IPv6 (only when the network has an IPv6 subnet) ----
if [ -n "$SUBNET6" ]; then
  run ip6tables -w -N "$CHAIN"
  run ip6tables -w -A "$CHAIN" -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN
  for net in $V6_PRIVATE; do
    run ip6tables -w -A "$CHAIN" -d "$net" -p tcp -j REJECT --reject-with tcp-reset
    run ip6tables -w -A "$CHAIN" -d "$net" -j REJECT --reject-with icmp6-adm-prohibited
  done
  run ip6tables -w -A "$CHAIN" -j RETURN
  run ip6tables -w -I DOCKER-USER 1 -s "$SUBNET6" -j "$CHAIN"
fi

[ "$PRINT" = 1 ] || echo "docker-egress: applied for $SUBNET${SUBNET6:+ and $SUBNET6}. Check: iptables -S $CHAIN   Undo: $0 --remove"
