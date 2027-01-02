#!/usr/bin/env bash
set -euo pipefail

: "${APP_RUNTIME_CREDENTIAL:?APP_RUNTIME_CREDENTIAL is required}"
: "${APP_CONTEXT_SECRET:?APP_CONTEXT_SECRET is required}"
if [[ -z "${APP_CONTEXT_SECRET//[[:space:]]/}" ]]; then
  echo "APP_CONTEXT_SECRET must contain non-whitespace characters" >&2
  exit 1
fi

psql -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" \
  --set=runtime_password="$APP_RUNTIME_CREDENTIAL" \
  --set=context_secret="$APP_CONTEXT_SECRET" <<'SQL'
BEGIN;
SELECT set_config('abusua.bootstrap_context_secret', :'context_secret', false);
DO $$
DECLARE
  configured_secret text := current_setting('abusua.bootstrap_context_secret', true);
  stored_secret text;
BEGIN
  SELECT secret INTO stored_secret FROM app_context_secret WHERE id;
  IF stored_secret IS NOT NULL AND stored_secret <> configured_secret THEN
    RAISE EXCEPTION 'APP_CONTEXT_SECRET does not match the existing database context secret; rotate explicitly';
  END IF;
  INSERT INTO app_context_secret (secret)
  VALUES (configured_secret)
  ON CONFLICT (id) DO NOTHING;
END $$;
SELECT format('CREATE ROLE app_runtime LOGIN PASSWORD %L', :'runtime_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_runtime')\gexec
GRANT app_user TO app_runtime;
COMMIT;
SQL
