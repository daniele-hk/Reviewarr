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

CHAIN=REVIEWARR-EGRESS       # the rules are written in the one of the two chains that is not in use, then switched
CHAIN2=REVIEWARR-EGRESS-2
SUBNET=""
SUBNET6=""
ALLOW=()
DNS=()
PRINT=0
REMOVE=0

V4_PRIVATE="0.0.0.0/8 10.0.0.0/8 100.64.0.0/10 127.0.0.0/8 169.254.0.0/16 172.16.0.0/12 192.0.0.0/24 192.168.0.0/16 198.18.0.0/15 224.0.0.0/4 240.0.0.0/4"
V6_PRIVATE="::1/128 ::/128 ::ffff:0:0/96 64:ff9b::/96 100::/64 fc00::/7 fe80::/10 ff00::/8"

die() { echo "docker-egress: $*" >&2; exit 1; }
is_v4() {   # four numbers from 0 to 255, without zeros in front
  local n='(0|[1-9][0-9]?|1[0-9][0-9]|2[0-4][0-9]|25[0-5])'
  [[ $1 =~ ^$n\.$n\.$n\.$n$ ]]
}
is_v4net() { [[ $1 =~ ^[0-9.]+/([1-9]|[12][0-9]|3[0-2])$ ]] && is_v4 "${1%%/*}"; }
is_v6net() { [[ $1 =~ ^[0-9a-fA-F:]*::?[0-9a-fA-F:]*/([1-9]|[1-9][0-9]|1[01][0-9]|12[0-8])$ ]] && [[ $1 != *:::* ]] && [[ ! $1 =~ [0-9a-fA-F]{5} ]]; }
is_port() { [[ $1 =~ ^[1-9][0-9]{0,4}$ ]] && [ "$1" -le 65535 ]; }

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

jumps() { "$1" -w -S DOCKER-USER 2>/dev/null | grep -E -- "-j $2\$" || true; }   # $2 = the exact name of a chain

remove_chain() {   # $1 = iptables or ip6tables, $2 = chain
  local t=$1 chain=$2 rule
  command -v "$t" >/dev/null 2>&1 || return 0
  # every jump from DOCKER-USER to the chain, then the chain itself
  while [ -n "$(jumps "$t" "$chain")" ]; do
    rule=$(jumps "$t" "$chain" | head -n1 | sed 's/^-A /-D /')
    # shellcheck disable=SC2086
    run "$t" -w $rule
    [ "$PRINT" = 1 ] && break
  done
  if "$t" -w -L "$chain" -n >/dev/null 2>&1; then
    run "$t" -w -F "$chain"
    run "$t" -w -X "$chain"
  fi
}

remove_from() { remove_chain "$1" "$CHAIN"; remove_chain "$1" "$CHAIN2"; }

free_chain() {   # the name that no rule uses now
  if command -v "$1" >/dev/null 2>&1 && [ -n "$(jumps "$1" "$CHAIN")" ]; then echo "$CHAIN2"; else echo "$CHAIN"; fi
}
other() { if [ "$1" = "$CHAIN" ]; then echo "$CHAIN2"; else echo "$CHAIN"; fi; }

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

# The new rules are written whole in a chain nobody uses, and only then take the place of the old ones: applying twice
# gives the same rules, and a rule that is refused leaves the filter as it was.
C4=$(free_chain iptables)
C6=$C4
[ -z "$SUBNET6" ] || C6=$(free_chain ip6tables)
STEP=writing
stopped() {
  local code=$?
  [ "$code" = 0 ] || [ "$PRINT" = 1 ] && return
  if [ "$STEP" = writing ]; then
    remove_chain iptables "$C4" || true
    [ -z "$SUBNET6" ] || remove_chain ip6tables "$C6" || true
    if [ -n "$(jumps iptables "$(other "$C4")")" ]; then echo "docker-egress: FAILED: nothing was changed, the rules of before are still in use" >&2
    else echo "docker-egress: FAILED: the filter is NOT active" >&2; fi
  else
    echo "docker-egress: FAILED while switching to the new rules. Check: iptables -S DOCKER-USER, then run this again" >&2
  fi
}
trap stopped EXIT
remove_chain iptables "$C4"   # what a stopped run may have left
[ -z "$SUBNET6" ] || remove_chain ip6tables "$C6"

# ---- IPv4 ----
run iptables -w -N "$C4"
run iptables -w -A "$C4" -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN   # answers (e.g. to your browser)
for d in "${DNS[@]+"${DNS[@]}"}"; do
  run iptables -w -A "$C4" -d "$d" -p udp --dport 53 -j RETURN
  run iptables -w -A "$C4" -d "$d" -p tcp --dport 53 -j RETURN
done
for a in "${ALLOW[@]+"${ALLOW[@]}"}"; do
  ip=${a%%:*}; port=${a#*:}; [ "$port" = "$a" ] && port=""
  if [ -n "$port" ]; then
    run iptables -w -A "$C4" -d "$ip" -p tcp --dport "$port" -j RETURN
  else
    run iptables -w -A "$C4" -d "$ip" -j RETURN
  fi
done
for net in $V4_PRIVATE; do
  # reject (not drop): the app gets an immediate error instead of waiting for a timeout
  run iptables -w -A "$C4" -d "$net" -p tcp -j REJECT --reject-with tcp-reset
  run iptables -w -A "$C4" -d "$net" -j REJECT --reject-with icmp-admin-prohibited
done
run iptables -w -A "$C4" -j RETURN                                               # the internet

# ---- IPv6 (only when the network has an IPv6 subnet) ----
if [ -n "$SUBNET6" ]; then
  run ip6tables -w -N "$C6"
  run ip6tables -w -A "$C6" -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN
  for net in $V6_PRIVATE; do
    run ip6tables -w -A "$C6" -d "$net" -p tcp -j REJECT --reject-with tcp-reset
    run ip6tables -w -A "$C6" -d "$net" -j REJECT --reject-with icmp6-adm-prohibited
  done
  run ip6tables -w -A "$C6" -j RETURN
fi

# ---- the switch: the new rules first, then the old ones go (never a moment without) ----
STEP=switching
run iptables -w -I DOCKER-USER 1 -s "$SUBNET" -j "$C4"
[ -z "$SUBNET6" ] || run ip6tables -w -I DOCKER-USER 1 -s "$SUBNET6" -j "$C6"
remove_chain iptables "$(other "$C4")"
[ -z "$SUBNET6" ] || remove_chain ip6tables "$(other "$C6")"

[ "$PRINT" = 1 ] || echo "docker-egress: applied for $SUBNET${SUBNET6:+ and $SUBNET6}. Check: iptables -S $C4   Undo: $0 --remove"
