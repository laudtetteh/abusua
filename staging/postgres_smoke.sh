#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/synthetic_env.sh"

compose=(docker compose -f docker-compose.yml)
cleanup() {
  "${compose[@]}" down -v >/dev/null
}
trap cleanup EXIT

"${compose[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
"${compose[@]}" up -d --wait db >/dev/null
ready_count=0
for attempt in {1..30}; do
  if "${compose[@]}" exec -T db psql -U spike_admin -d community_ops_spike -c "SELECT 1" >/dev/null 2>&1; then
    ready_count=$((ready_count + 1))
    if [[ "$ready_count" == 3 ]]; then
      break
    fi
  else
    ready_count=0
  fi
  if [[ "$attempt" == 30 ]]; then
    echo "database did not become queryable after healthcheck" >&2
    exit 1
  fi
  sleep 1
done
"${compose[@]}" exec -T db psql -U spike_admin -d community_ops_spike -v ON_ERROR_STOP=1 -v context_secret="$APP_CONTEXT_SECRET" <<'SQL'
SET ROLE app_user;
SELECT set_app_context('t_methodist', 'a_m_admin', encode(hmac('t_methodist:a_m_admin'::bytea, :'context_secret'::bytea, 'sha256'), 'hex'));
DO $$
BEGIN
    IF (SELECT count(*) FROM people) <> 2 THEN
        RAISE EXCEPTION 'methodist isolation failed';
    END IF;
    IF (SELECT count(*) FROM tenants) <> 1 THEN
        RAISE EXCEPTION 'tenant metadata isolation failed';
    END IF;
    IF (SELECT count(*) FROM organization_nodes) <> 2 THEN
        RAISE EXCEPTION 'organization node metadata isolation failed';
    END IF;
    IF (SELECT count(*) FROM users) <> 1 THEN
        RAISE EXCEPTION 'user identity isolation failed';
    END IF;
    IF (SELECT count(*) FROM actors) <> 1 THEN
        RAISE EXCEPTION 'actor identity isolation failed';
    END IF;
    IF (SELECT count(*) FROM memberships) <> 1 THEN
        RAISE EXCEPTION 'membership isolation failed';
    END IF;
    IF NOT has_function_privilege(current_user, 'set_app_context(text, text, text)', 'EXECUTE')
       OR NOT has_function_privilege(current_user, 'clear_app_context()', 'EXECUTE') THEN
        RAISE EXCEPTION 'runtime context helper privileges are missing';
    END IF;
    IF (
        SELECT count(*) FROM pg_constraint
        WHERE conname IN (
            'organization_nodes_id_tenant_key',
            'organization_nodes_parent_tenant_fkey',
            'people_node_tenant_fkey',
            'actor_nodes_actor_tenant_fkey',
            'actor_nodes_node_tenant_fkey'
        )
    ) <> 5 THEN
        RAISE EXCEPTION 'canonical tenant constraints are missing or duplicated';
    END IF;
END $$;
SELECT set_app_context('t_pentecostal', 'a_p_branch_a', encode(hmac('t_pentecostal:a_p_branch_a'::bytea, :'context_secret'::bytea, 'sha256'), 'hex'));
DO $$
BEGIN
    IF (SELECT count(*) FROM people) <> 1 THEN
        RAISE EXCEPTION 'pentecostal branch scope failed';
    END IF;
    IF (SELECT count(*) FROM organization_nodes) <> 1
       OR NOT EXISTS (SELECT 1 FROM organization_nodes WHERE id = 'n_p_branch_a')
       OR EXISTS (SELECT 1 FROM organization_nodes WHERE id = 'n_p_branch_b')
       OR EXISTS (SELECT 1 FROM people WHERE id = 'p_p_efua') THEN
        RAISE EXCEPTION 'pentecostal organization node scope failed';
    END IF;
END $$;
RESET ROLE;
SELECT clear_app_context();
SQL

echo "PASS tenant, organization, and identity RLS isolation"
echo "PASS scoped people RLS isolation"

expect_proof_rejected() {
  local label="$1"
  shift
  local output
  if output=$("${compose[@]}" exec -T db psql "$@" 2>&1); then
    echo "FAIL ${label} accepted"
    return 1
  fi
  local error_line
  error_line=$(printf '%s\n' "$output" | sed -n 's/^ERROR:  *//p')
  if [[ "$error_line" != "invalid actor context proof" ]]; then
    echo "FAIL ${label}: unexpected database error" >&2
    echo "$output" >&2
    return 1
  fi
  echo "PASS ${label}"
}

expect_proof_rejected "mismatched application context denied" \
  -U spike_admin -d community_ops_spike -v ON_ERROR_STOP=1 <<'SQL'
SET ROLE app_user;
SELECT set_app_context('t_methodist', 'a_p_branch_a', 'invalid-proof');
SQL

expect_proof_rejected "NULL application context proof denied" \
  -U spike_admin -d community_ops_spike -v ON_ERROR_STOP=1 <<'SQL'
SET ROLE app_user;
SELECT set_app_context('t_methodist', 'a_m_admin', NULL);
SQL

expect_proof_rejected "runtime context requires server proof" \
  -U app_runtime -d community_ops_spike -v ON_ERROR_STOP=1 <<'SQL'
SELECT set_app_context('t_methodist', 'a_m_admin', 'invalid-proof');
SQL

"${compose[@]}" exec -T db psql -U spike_admin -d community_ops_spike -v ON_ERROR_STOP=1 -v context_secret="$APP_CONTEXT_SECRET" <<'SQL'
BEGIN;
SELECT set_app_context('t_pentecostal', 'a_p_branch_a', encode(hmac('t_pentecostal:a_p_branch_a'::bytea, :'context_secret'::bytea, 'sha256'), 'hex'));
UPDATE memberships SET active = false
WHERE actor_id = 'a_p_branch_a' AND tenant_id = 't_pentecostal';
SET ROLE app_user;
DO $$
BEGIN
    IF (SELECT count(*) FROM people) <> 0 THEN
        RAISE EXCEPTION 'inactive membership retained node access';
    END IF;
END $$;
RESET ROLE;
SELECT clear_app_context();
ROLLBACK;
SQL
echo "PASS inactive membership loses node access"

expect_rejected() {
  local label="$1"
  local expected_constraint="$2"
  local expected_error="$3"
  local output
  if output=$("${compose[@]}" exec -T db psql -U spike_admin -d community_ops_spike -v ON_ERROR_STOP=1 2>&1); then
    echo "FAIL ${label}"
    return 1
  fi
  local error_line
  error_line=$(printf '%s\n' "$output" | sed -n 's/^ERROR:  *//p')
  if [[ "$error_line" != "$expected_error" || "$error_line" != *"$expected_constraint"* ]]; then
    echo "FAIL ${label}: unexpected database error" >&2
    echo "$output" >&2
    return 1
  fi
  echo "PASS ${label}"
}

expect_rejected "people tenant/node mismatch rejected" people_node_tenant_fkey \
  'insert or update on table "people" violates foreign key constraint "people_node_tenant_fkey"' <<'SQL'
INSERT INTO people (id, tenant_id, node_id, name)
VALUES ('p_cross_tenant_smoke', 't_methodist', 'n_p_branch_a', 'Synthetic mismatch');
SQL

expect_rejected "organization parent tenant mismatch rejected" organization_nodes_parent_tenant_fkey \
  'insert or update on table "organization_nodes" violates foreign key constraint "organization_nodes_parent_tenant_fkey"' <<'SQL'
INSERT INTO organization_nodes (id, tenant_id, name, parent_id)
VALUES ('n_cross_tenant_smoke', 't_methodist', 'Synthetic mismatch', 'n_p_branch_a');
SQL

expect_rejected "actor/node tenant mismatch rejected" actor_nodes_node_tenant_fkey \
  'insert or update on table "actor_nodes" violates foreign key constraint "actor_nodes_node_tenant_fkey"' <<'SQL'
INSERT INTO actor_nodes (actor_id, tenant_id, node_id)
VALUES ('a_p_branch_a', 't_pentecostal', 'n_m_society');
SQL
