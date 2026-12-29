#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/synthetic_env.sh"

compose=(docker compose -f docker-compose.yml)
cleanup() {
  "${compose[@]}" down -v --remove-orphans >/dev/null
}
trap cleanup EXIT

"${compose[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
"${compose[@]}" build api >/dev/null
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

run_migration_with_secret() {
  local context_secret="$1"
  shift
  "${compose[@]}" run --rm \
    -e APP_CONTEXT_SECRET="$context_secret" \
    migration alembic "$@"
}

run_migration() {
  run_migration_with_secret "$APP_CONTEXT_SECRET" "$@"
}

expect_missing_context_secret_refused() {
  local output
  if output=$("${compose[@]}" run --rm \
    -e APP_CONTEXT_SECRET= \
    migration alembic upgrade head 2>&1); then
    echo "FAIL migration unexpectedly accepted a missing context secret" >&2
    return 1
  fi
  if ! printf '%s\n' "$output" | grep -F "RuntimeError: APP_CONTEXT_SECRET is required for online migrations" >/dev/null; then
    echo "FAIL migration rejected missing context secret with an unexpected error" >&2
    echo "$output" >&2
    return 1
  fi
  echo "PASS migration refused missing context secret"
}

expect_missing_context_secret_refused

expect_whitespace_context_secret_refused() {
  local output
  if output=$("${compose[@]}" run --rm \
    -e APP_CONTEXT_SECRET='   ' \
    migration alembic upgrade head 2>&1); then
    echo "FAIL migration unexpectedly accepted a whitespace-only context secret" >&2
    return 1
  fi
  if ! printf '%s\n' "$output" | grep -F "RuntimeError: APP_CONTEXT_SECRET is required for online migrations" >/dev/null; then
    echo "FAIL migration rejected whitespace-only context secret with an unexpected error" >&2
    echo "$output" >&2
    return 1
  fi
  echo "PASS migration refused whitespace-only context secret"
}

expect_whitespace_context_secret_refused

run_migration upgrade head >/dev/null
"${compose[@]}" exec -T db psql -U spike_admin -d community_ops_spike -v ON_ERROR_STOP=1 <<'SQL'
DO $$
BEGIN
    IF (SELECT version_num FROM alembic_version) <> '002_tenant_scope_integrity' THEN
        RAISE EXCEPTION 'Alembic upgrade did not commit the head revision';
    END IF;
END $$;
SQL
echo "PASS Alembic head revision committed"

run_migration stamp 001_identity_session_contract >/dev/null
"${compose[@]}" exec -T db psql -U spike_admin -d community_ops_spike -v ON_ERROR_STOP=1 <<'SQL'
REVOKE app_user FROM app_runtime;
DROP ROLE app_runtime;
SQL
run_migration upgrade head >/dev/null
"${compose[@]}" exec -T db psql -U spike_admin -d community_ops_spike -v ON_ERROR_STOP=1 <<'SQL'
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_runtime') THEN
        RAISE EXCEPTION 'Alembic did not recreate app_runtime on a pre-initializer database';
    END IF;
END $$;
SQL
echo "PASS Alembic recreated app_runtime without the runtime initializer"

expect_downgrade_refused() {
  local target="$1"
  local output
  if output=$(run_migration downgrade "$target" 2>&1); then
    echo "FAIL migration downgrade unexpectedly succeeded: ${target}" >&2
    return 1
  fi
  local expected_line="RuntimeError: 002_tenant_scope_integrity cannot be downgraded safely because the checked-in synthetic baseline owns the tenant-scope security contract; recreate the disposable database instead"
  if ! printf '%s\n' "$output" | grep -F -x "$expected_line" >/dev/null; then
    echo "FAIL migration downgrade had an unexpected error: ${target}" >&2
    echo "$output" >&2
    return 1
  fi
  echo "PASS migration downgrade refused: ${target}"
}

expect_downgrade_refused -1

"${compose[@]}" exec -T db psql -U spike_admin -d community_ops_spike -v ON_ERROR_STOP=1 <<'SQL'
DO $$
BEGIN
    IF (SELECT version_num FROM alembic_version) <> '002_tenant_scope_integrity' THEN
        RAISE EXCEPTION 'refused downgrade changed the recorded head revision';
    END IF;
END $$;
SQL
echo "PASS refused downgrade preserved head revision"

"${compose[@]}" run --rm \
  migration python - <<'PY'
import os

from sqlalchemy import create_engine, inspect
from app.models import Base

engine = create_engine(os.environ["MIGRATION_DATABASE_URL"])
inspector = inspect(engine)
for table_name in ("organization_nodes", "people", "membership_nodes", "actor_nodes"):
    expected = {
        (
            tuple(element.parent.name for element in constraint.elements),
            constraint.elements[0].column.table.name,
            tuple(element.column.name for element in constraint.elements),
        )
        for constraint in Base.metadata.tables[table_name].foreign_key_constraints
    }
    actual = {
        (
            tuple(constraint["constrained_columns"]),
            constraint["referred_table"],
            tuple(constraint["referred_columns"]),
        )
        for constraint in inspector.get_foreign_keys(table_name)
    }
    if expected != actual:
        raise SystemExit(
            f"{table_name} ORM/live FK parity failed; missing={sorted(expected - actual)} "
            f"extra={sorted(actual - expected)}"
        )
print("PASS SQLAlchemy/live FK parity")
PY

"${compose[@]}" exec -T db psql -U spike_admin -d community_ops_spike -v ON_ERROR_STOP=1 -v context_secret="$APP_CONTEXT_SECRET" <<'SQL'
BEGIN;
DO $$
BEGIN
    IF (
        SELECT count(*) FROM pg_constraint
        WHERE conname IN (
            'organization_nodes_id_tenant_key',
            'organization_nodes_parent_tenant_fkey',
            'people_node_tenant_fkey',
            'membership_nodes_node_tenant_fkey',
            'actor_nodes_actor_tenant_fkey',
            'actor_nodes_node_tenant_fkey'
        )
    ) <> 6 THEN
        RAISE EXCEPTION 'downgrade weakened canonical graph constraints';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'actor_nodes' AND column_name = 'tenant_id'
    ) THEN
        RAISE EXCEPTION 'downgrade removed actor tenant binding';
    END IF;
    IF (
        SELECT count(*) FROM pg_policies
        WHERE policyname IN (
            'users_tenant_isolation', 'actors_tenant_isolation',
            'memberships_tenant_isolation', 'membership_nodes_tenant_isolation',
            'actor_nodes_tenant_isolation', 'sessions_tenant_isolation'
        )
    ) <> 6 THEN
        RAISE EXCEPTION 'downgrade removed identity RLS policies';
    END IF;
END $$;
SET ROLE app_user;
DO $$
BEGIN
    IF (SELECT count(*) FROM users) <> 0
       OR (SELECT count(*) FROM actors) <> 0
       OR (SELECT count(*) FROM memberships) <> 0
       OR (SELECT count(*) FROM membership_nodes) <> 0
       OR (SELECT count(*) FROM actor_nodes) <> 0
       OR (SELECT count(*) FROM sessions) <> 0 THEN
        RAISE EXCEPTION 'downgrade leaked identity rows without request context';
    END IF;
END $$;
RESET ROLE;

INSERT INTO sessions (id, user_id, actor_id, tenant_id, token_hash, expires_at)
VALUES ('s_migration_smoke', 'u_pentecostal_lead', 'a_p_branch_a', 't_pentecostal', 'hash-migration-smoke', now());
SELECT set_app_context('t_pentecostal', 'a_p_branch_a', encode(hmac('t_pentecostal:a_p_branch_a'::bytea, :'context_secret'::bytea, 'sha256'), 'hex'));
UPDATE memberships
SET active = false
WHERE actor_id = 'a_p_branch_a' AND tenant_id = 't_pentecostal';
SET ROLE app_user;
DO $$
BEGIN
    IF (SELECT count(*) FROM users) <> 0
       OR (SELECT count(*) FROM actors) <> 0
       OR (SELECT count(*) FROM memberships) <> 0
       OR (SELECT count(*) FROM membership_nodes) <> 0
       OR (SELECT count(*) FROM actor_nodes) <> 0
       OR (SELECT count(*) FROM sessions) <> 0 THEN
        RAISE EXCEPTION 'downgrade policy retained inactive identity access';
    END IF;
END $$;
RESET ROLE;
SELECT clear_app_context();
ROLLBACK;
SQL

run_migration stamp 001_identity_session_contract >/dev/null
expect_context_secret_mismatch_refused() {
  local output
  if output=$(run_migration_with_secret "${APP_CONTEXT_SECRET}-mismatch" upgrade head 2>&1); then
    echo "FAIL migration unexpectedly accepted a mismatched context secret" >&2
    return 1
  fi
  if ! printf '%s\n' "$output" | grep -F "APP_CONTEXT_SECRET does not match the existing database context secret; rotate explicitly" >/dev/null; then
    echo "FAIL migration rejected mismatched context secret with an unexpected error" >&2
    echo "$output" >&2
    return 1
  fi
  echo "PASS migration refused mismatched context secret"
}

expect_context_secret_mismatch_refused

expect_runtime_init_secret_mismatch_refused() {
  local output
  if output=$("${compose[@]}" exec -T \
    -e APP_RUNTIME_CREDENTIAL="$APP_RUNTIME_CREDENTIAL" \
    -e APP_CONTEXT_SECRET="${APP_CONTEXT_SECRET}-mismatch" \
    db /docker-entrypoint-initdb.d/999_runtime_secrets.sh 2>&1); then
    echo "FAIL runtime secret initializer unexpectedly rotated the context secret" >&2
    return 1
  fi
  if ! printf '%s\n' "$output" | grep -F "APP_CONTEXT_SECRET does not match the existing database context secret; rotate explicitly" >/dev/null; then
    echo "FAIL runtime secret initializer rejected mismatch with an unexpected error" >&2
    echo "$output" >&2
    return 1
  fi
  echo "PASS runtime initializer refused mismatched context secret"
}

expect_runtime_init_secret_mismatch_refused
"${compose[@]}" exec -T db psql -U spike_admin -d community_ops_spike -v ON_ERROR_STOP=1 -v expected_secret="$APP_CONTEXT_SECRET" <<'SQL'
SELECT set_config('abusua.expected_context_secret', :'expected_secret', false) AS _expected \gset
DO $$
BEGIN
    IF (SELECT secret FROM app_context_secret WHERE id) <> current_setting('abusua.expected_context_secret') THEN
        RAISE EXCEPTION 'runtime initializer changed the existing context secret';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_runtime') THEN
        RAISE EXCEPTION 'runtime initializer removed the app_runtime role';
    END IF;
END $$;
SQL
echo "PASS runtime initializer mismatch preserved secret and role state"
run_migration stamp base >/dev/null
run_migration upgrade head >/dev/null
echo "PASS Alembic upgrade/refused-downgrade/re-upgrade and identity RLS migration smoke"
