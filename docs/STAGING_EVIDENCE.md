# Disposable staging evidence

The architecture spike has no production environment and makes no external provider calls. Its current staging contract is intentionally disposable:

- synthetic fixtures only;
- outbound email, SMS, WhatsApp, payment, storage, and model providers disabled;
- no production credentials or personal data;
- deterministic unit tests and the synthetic evaluation corpus run on every pull request;
- evaluation output records pass/fail by case without storing prompts beyond the checked-in synthetic corpus;
- `make staging-smoke` exercises import, retrieval, report approval, audit, evaluation, and model-boundary validation in one provider-free process;
- `make postgres-smoke` starts a disposable PostgreSQL 16 container, verifies tenant row security with the non-admin application role, and removes the volume on exit;
- `make api-smoke` builds the minimal FastAPI service, connects through SQLAlchemy to PostgreSQL, sets tenant context transaction-locally, verifies both tenant responses, and removes the stack/volume on exit;
- The API smoke now resolves actor-plus-tenant context, proves a Pentecostal branch lead cannot read the sibling branch, and rejects an actor/tenant mismatch with HTTP 403.
- a future staging deployment must use an isolated database, real TLS, sandbox providers, health checks, and an explicit teardown path.

The repository is not ready for a public staging URL yet. The next infrastructure decision is gated on the report/action slice, evaluation harness, and a selected runtime/database.
