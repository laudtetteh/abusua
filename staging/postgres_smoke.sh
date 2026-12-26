#!/usr/bin/env bash
set -euo pipefail

compose=(docker compose -f docker-compose.yml)
cleanup() {
  "${compose[@]}" down -v >/dev/null
}
trap cleanup EXIT

"${compose[@]}" up -d --wait db >/dev/null
"${compose[@]}" exec -T db psql -U spike_admin -d community_ops_spike -v ON_ERROR_STOP=1 <<'SQL'
SET ROLE app_user;
SET app.tenant_id = 't_methodist';
SELECT CASE WHEN count(*) = 2 THEN 'PASS methodist isolation' ELSE 'FAIL methodist isolation' END
FROM people;
SET app.tenant_id = 't_pentecostal';
SELECT CASE WHEN count(*) = 2 THEN 'PASS pentecostal isolation' ELSE 'FAIL pentecostal isolation' END
FROM people;
RESET ROLE;
SQL
