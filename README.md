# Abusua

An AI-native, multi-tenant community operations platform, beginning with a synthetic architecture spike.

The current spike covers deterministic tenant and actor context, configurable organization vocabulary, scoped authorization, safe imports and retrieval, approval-bound reporting, audit events, model-boundary validation, and a minimal FastAPI/PostgreSQL boundary. The domain core remains dependency-light so the security architecture can be tested independently from external model calls and production integrations.

## Run the spike

```bash
python3 -m unittest discover -s tests -v
```

## Scope

- Synthetic Methodist, Pentecostal, and community-association tenants
- Configurable organization labels and hierarchy
- Tenant and organization-scope authorization
- Cross-tenant denial tests
- Tenant-safe portable export
- Reviewable import preview and provenance-preserving retrieval
- Constrained report planning, approval-bound export, and audit events
- Deterministic model-adapter and safety-evaluation boundaries
- Minimal FastAPI/SQLAlchemy API boundary against PostgreSQL

The repository remains synthetic and provider-free; no production environment or external model calls are included. The detailed architecture and staging records are Rig-managed at `$RIG_DIR/docs/INDEX.md`.

## Working runtime baseline

The selected successor baseline is Python 3.12/FastAPI, Next.js, PostgreSQL, and SQLAlchemy/Alembic. The current repository still keeps the spike dependency-light; see `$RIG_DIR/docs/architecture/ARCHITECTURE_DECISIONS.md`.

```bash
make postgres-smoke
```

This starts a disposable PostgreSQL 16 container, verifies tenant row security with the non-admin application role, and removes the container/volume on exit.
AI-native, multi-tenant community operations platform spike

Abusua is a Ghana-first SaaS for churches and other community organizations.
The primary product domain is [abusua.net](https://abusua.net/).
