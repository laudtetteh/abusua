# Community Ops Platform

An AI-native, multi-tenant community operations platform, beginning with a synthetic architecture spike.

The current spike deliberately starts with deterministic tenant context, configurable organization vocabulary, scoped authorization, and portable exports. It uses only the Python standard library so the architecture can be tested before a framework or database is selected.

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

AI retrieval, report planning, approvals, audit events, and staging deployment are subsequent spike slices. See [`docs/ARCHITECTURE_SPIKE.md`](docs/ARCHITECTURE_SPIKE.md).

## Working runtime baseline

The selected successor baseline is Python 3.12/FastAPI, Next.js, PostgreSQL, and SQLAlchemy/Alembic. The current repository still keeps the spike dependency-light; see [`docs/ARCHITECTURE_DECISIONS.md`](docs/ARCHITECTURE_DECISIONS.md).

```bash
make postgres-smoke
```

This starts a disposable PostgreSQL 16 container, verifies tenant row security with the non-admin application role, and removes the container/volume on exit.
AI-native, multi-tenant community operations platform spike
