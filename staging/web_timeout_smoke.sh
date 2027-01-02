#!/usr/bin/env bash
set -euo pipefail
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
source "$script_dir/synthetic_env.sh"

compose_project="abusua-web-timeout-smoke-$$-${RANDOM}"
next_port() {
  python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()'
}
export COMPOSE_PROJECT_NAME="$compose_project"
WEB_HOST_PORT="$(next_port)"
export WEB_HOST_PORT
compose=(docker compose -p "$COMPOSE_PROJECT_NAME" -f docker-compose.yml)
hang_name="${COMPOSE_PROJECT_NAME}-hang-api"
web_name="${COMPOSE_PROJECT_NAME}-web-timeout"
network_name="${COMPOSE_PROJECT_NAME}_default"
api_image="${COMPOSE_PROJECT_NAME}-api"
web_image="${COMPOSE_PROJECT_NAME}-web"
cleanup() {
  docker rm -f "$web_name" "$hang_name" >/dev/null 2>&1 || true
  "${compose[@]}" down -v --remove-orphans >/dev/null
  if [[ -n "$api_image" && -n "$web_image" ]]; then
    docker image rm "$api_image" "$web_image" >/dev/null 2>&1 || true
  fi
  docker network rm "$network_name" >/dev/null 2>&1 || true
}
trap cleanup EXIT

"${compose[@]}" build api web >/dev/null
docker network create "$network_name" >/dev/null
docker run -d --name "$hang_name" --network "$network_name" \
  --entrypoint python "$api_image" -c \
  'import socket; s=socket.socket(); s.bind(("0.0.0.0", 8000)); s.listen(1); s.accept()' >/dev/null
docker run -d --name "$web_name" --network "$network_name" \
  -p "127.0.0.1:${WEB_HOST_PORT}:3000" \
  -e API_BASE_URL="http://${hang_name}:8000" \
  -e SYNTHETIC_SESSION_TOKEN=synthetic-session-methodist \
  "$web_image" >/dev/null

response=""
for _ in {1..40}; do
  if response=$(curl --max-time 5 -fsS "http://127.0.0.1:${WEB_HOST_PORT}/" 2>/dev/null); then
    break
  fi
  sleep 0.25
done
grep -Fq 'API unavailable' <<<"$response"
grep -Fq 'The API session boundary is unavailable' <<<"$response"
printf '%s\n' 'PASS web hung API timeout fallback'
