#!/usr/bin/env bash
# Installs Reviewarr from scratch with reviewarr/deploy/docker-compose.yml, once for each image given, and checks that
# it answers, that its data folder was filled, and that the same folder still works after the container is made again.
set -euo pipefail
compose="$(pwd)/reviewarr/deploy/docker-compose.yml"

answers() {
  for _ in $(seq 1 90); do
    if curl -fsS http://127.0.0.1:8099/api/version >/dev/null 2>&1; then return 0; fi
    sleep 2
  done
  docker logs reviewarr || true
  echo "::error::$1: no answer"
  return 1
}

for image in "$@"; do
  echo "== $image"
  dir="$(mktemp -d)"
  cd "$dir"
  sed "s#^    image: .*#    image: $image#" "$compose" > docker-compose.yml
  grep -q "image: $image" docker-compose.yml
  mkdir -p data && sudo chown 99:100 data && sudo chmod 700 data
  docker compose up -d --pull never
  answers "$image, first start"
  docker exec reviewarr uname -m
  curl -fsS http://127.0.0.1:8099/ | grep "<title>Reviewarr" >/dev/null
  docker logs reviewarr 2>&1 | grep -i "setup code" >/dev/null || echo "no setup code asked"
  # 40 connections that send one byte and stop: the app must go on answering
  python3 - <<'PY'
import socket, time, urllib.request
held = [socket.create_connection(("127.0.0.1", 8099), timeout=5) for _ in range(40)]
for s in held:
    s.sendall(b"G")
time.sleep(1)
assert urllib.request.urlopen("http://127.0.0.1:8099/api/version", timeout=5).status == 200
PY
  key="$(sudo cat data/master.key | sha256sum)"
  sudo test -s data/master.key
  [ "$(sudo stat -c '%u:%g %a' data/master.key)" = "99:100 600" ]
  sudo test -s data/reviews.db
  docker compose down
  docker compose up -d --pull never
  answers "$image, second start"
  [ "$(sudo cat data/master.key | sha256sum)" = "$key" ]
  docker compose down
  cd - >/dev/null
  sudo rm -rf "$dir"
done
echo "Every image installs from scratch"
