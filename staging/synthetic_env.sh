#!/usr/bin/env bash
set -euo pipefail

export SPIKE_ADMIN_CREDENTIAL="${SPIKE_ADMIN_CREDENTIAL:-$(openssl rand -hex 24)}"
export APP_RUNTIME_CREDENTIAL="${APP_RUNTIME_CREDENTIAL:-$(openssl rand -hex 24)}"
export APP_CONTEXT_SECRET="${APP_CONTEXT_SECRET:-$(openssl rand -hex 32)}"
if [[ -z "${APP_CONTEXT_SECRET//[[:space:]]/}" ]]; then
  echo "APP_CONTEXT_SECRET must contain non-whitespace characters" >&2
  exit 1
fi
export APP_CONTEXT_SECRET
