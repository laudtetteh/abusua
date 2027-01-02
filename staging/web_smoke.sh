#!/usr/bin/env bash
set -euo pipefail
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
source "$script_dir/synthetic_env.sh"

compose_project="abusua-web-smoke-$$-${RANDOM}"
next_port() {
  python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()'
}
export COMPOSE_PROJECT_NAME="$compose_project"
compose=(docker compose -p "$COMPOSE_PROJECT_NAME" -f docker-compose.yml)
cleanup() {
  "${compose[@]}" down -v --remove-orphans >/dev/null
}

start_stack() {
  local attempt api_port web_port startup_output

  for attempt in 1 2 3; do
    api_port="$(next_port)"
    web_port="$(next_port)"
    if [ "$api_port" = "$web_port" ]; then
      continue
    fi
    API_HOST_PORT="$api_port"
    WEB_HOST_PORT="$web_port"
    export API_HOST_PORT WEB_HOST_PORT

    if startup_output=$("${compose[@]}" up -d --build --wait db api web 2>&1); then
      return 0
    fi

    printf '%s\n' "$startup_output" >&2
    if ! grep -Eq 'ports are not available|address already in use|Bind for ' <<<"$startup_output"; then
      return 1
    fi
    "${compose[@]}" down -v --remove-orphans >/dev/null || true
  done

  printf 'Unable to reserve isolated API and web ports after %s attempts.\n' "$attempt" >&2
  return 1
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  trap cleanup EXIT
  start_stack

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
fi
