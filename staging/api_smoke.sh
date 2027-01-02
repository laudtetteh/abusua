#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/synthetic_env.sh"

compose=(docker compose -f docker-compose.yml)
cleanup() {
  "${compose[@]}" down -v >/dev/null
}
trap cleanup EXIT

"${compose[@]}" up -d --build --wait db api >/dev/null
health=""
for _attempt in $(seq 1 10); do
  if health=$(curl -fsS http://127.0.0.1:58000/health 2>/dev/null); then
    break
  fi
  sleep 1
done
[ "$health" = '{"status":"ok"}' ]
printf '%s\n' "$health"

methodist_token=synthetic-session-methodist
branch_token=synthetic-session-branch-a
methodist_count=$(curl -fsS -H "Authorization: Bearer $methodist_token" http://127.0.0.1:58000/spike/people | grep -o '"tenant_id":"t_methodist"' | wc -l | tr -d ' ')
pentecostal_count=$(curl -fsS -H "Authorization: Bearer $branch_token" http://127.0.0.1:58000/spike/people | grep -o '"tenant_id":"t_pentecostal"' | wc -l | tr -d ' ')

[ "$methodist_count" = "2" ]
[ "$pentecostal_count" = "1" ]
branch_response=$(curl -fsS -H "Authorization: Bearer $branch_token" http://127.0.0.1:58000/spike/people)
if grep -q 'p_p_efua' <<<"$branch_response"; then
  echo "FAIL API exposed sibling tenant record"
  exit 1
fi
cross_tenant_status=$(curl -sS -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $branch_token" http://127.0.0.1:58000/spike/people/p_m_ama)
[ "$cross_tenant_status" = "404" ]
invalid_status=$(curl -sS -o /dev/null -w '%{http_code}' http://127.0.0.1:58000/spike/people)
[ "$invalid_status" = "401" ]
printf '%s\n' 'PASS API tenant isolation'
