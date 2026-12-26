#!/usr/bin/env bash
set -euo pipefail

compose=(docker compose -f docker-compose.yml)
cleanup() {
  "${compose[@]}" down -v >/dev/null
}
trap cleanup EXIT

"${compose[@]}" up -d --build --wait db api >/dev/null
health=""
for attempt in $(seq 1 10); do
  if health=$(curl -fsS http://127.0.0.1:58000/health 2>/dev/null); then
    break
  fi
  sleep 1
done
[ "$health" = '{"status":"ok"}' ]
printf '%s\n' "$health"

methodist_count=$(curl -fsS -H 'X-Actor-Id: a_m_admin' -H 'X-Tenant-Id: t_methodist' http://127.0.0.1:58000/spike/people | grep -o '"tenant_id":"t_methodist"' | wc -l | tr -d ' ')
pentecostal_count=$(curl -fsS -H 'X-Actor-Id: a_p_branch_a' -H 'X-Tenant-Id: t_pentecostal' http://127.0.0.1:58000/spike/people | grep -o '"tenant_id":"t_pentecostal"' | wc -l | tr -d ' ')

[ "$methodist_count" = "2" ]
[ "$pentecostal_count" = "1" ]
! curl -fsS -H 'X-Actor-Id: a_p_branch_a' -H 'X-Tenant-Id: t_pentecostal' http://127.0.0.1:58000/spike/people | grep -q 'p_p_efua'
! curl -fsS -H 'X-Actor-Id: a_p_branch_a' -H 'X-Tenant-Id: t_methodist' http://127.0.0.1:58000/spike/people >/dev/null 2>&1
printf '%s\n' 'PASS API tenant isolation'
