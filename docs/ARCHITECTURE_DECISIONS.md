# Architecture decisions

## Working successor baseline — 2026-12-25

**Decision:** Use Python 3.12 + FastAPI for the API, Next.js for the web application, PostgreSQL for the relational core, and SQLAlchemy/Alembic for persistence and migrations. Start with one monorepo and separate web/API/worker boundaries. Defer Redis until measured job, cache, or rate-limit needs justify it.

**Why:** The product needs typed API contracts, explicit authorization, a pooled relational tenant model, durable migrations, and a portfolio-friendly AI boundary. FastAPI is built around standard Python type hints and OpenAPI/JSON Schema generation; Next.js App Router supplies the planned web application boundary; SQLAlchemy provides the ORM/Core and async persistence boundary; PostgreSQL supplies row-level security as defense in depth. Sources: [FastAPI type-hint documentation](https://fastapi.tiangolo.com/python-types/), [Next.js App Router](https://nextjs.org/docs/app), [SQLAlchemy 2.0 asyncio documentation](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html), and [PostgreSQL row security policies](https://www.postgresql.org/docs/current/ddl-rowsecurity.html).

**Security qualification:** PostgreSQL RLS is not a substitute for application authorization. PostgreSQL superusers and roles with `BYPASSRLS` can bypass row security, and policies must be tested with the actual application role. The API must resolve tenant/scope context, enforce policy, and set a transaction-local database context before queries.

The spike now validates actor-plus-tenant context in the API and applies actor node scope in PostgreSQL RLS. The current headers are synthetic test stand-ins, not production authentication.

**Database qualification:** PostgreSQL is the successor baseline, not a claim that the legacy Laravel database should be converted immediately. MethodistCRM remains a separate behavioral reference; production migration and coexistence require profiling, ownership contracts, and rehearsed data migration.

**Rejected for now:** MySQL compatibility as the successor default, because the successor is greenfield and needs a tested defense-in-depth tenant model; SQLite as a staging/production database, because it does not represent the concurrent pooled relational deployment; Redis as a day-one dependency, because the spike has not demonstrated a job/cache/rate-limit requirement.

## Revisit conditions

- Revisit PostgreSQL if sanitized workload profiling shows a material operational or compatibility disadvantage.
- Revisit FastAPI if the admin surface, authorization model, migrations, or operator experience demonstrably favors Django/DRF.
- Add Redis only with a named workload, ownership, idempotency, retry, and observability contract.
