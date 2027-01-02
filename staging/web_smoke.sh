#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/synthetic_env.sh"

compose_project="abusua-web-smoke-$$-${RANDOM}"
next_port() {
  python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()'
}
export COMPOSE_PROJECT_NAME="$compose_project"
API_HOST_PORT="$(next_port)"
WEB_HOST_PORT="$(next_port)"
export API_HOST_PORT WEB_HOST_PORT
compose=(docker compose -p "$COMPOSE_PROJECT_NAME" -f docker-compose.yml)
cleanup() {
  "${compose[@]}" down -v --remove-orphans >/dev/null
}
trap cleanup EXIT

"${compose[@]}" up -d --build --wait db api web >/dev/null

web_response=$(curl -fsS "http://127.0.0.1:${WEB_HOST_PORT}/")
grep -Fq 'Abusua web baseline' <<<"$web_response"
grep -Fq 'signed-in' <<<"$web_response"
grep -Fq 't_methodist' <<<"$web_response"
grep -Fq 'Ama Mensah' <<<"$web_response"
printf '%s\n' 'PASS web synthetic session'

"${compose[@]}" stop api >/dev/null
degraded_response=$(curl -fsS "http://127.0.0.1:${WEB_HOST_PORT}/")
grep -Fq 'API unavailable' <<<"$degraded_response"
grep -Fq 'The API session boundary is unavailable' <<<"$degraded_response"
printf '%s\n' 'PASS web API failure fallback'
