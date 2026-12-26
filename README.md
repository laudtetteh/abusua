# Abusua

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

AI retrieval, report planning, approvals, audit events, and staging deployment are subsequent spike slices. Durable product and architecture documentation is maintained in the project Rig docs, beginning with `$RIG_DIR/docs/INDEX.md` and `$RIG_DIR/docs/architecture/ARCHITECTURE_SPIKE.md`.

Abusua is a Ghana-first SaaS for churches and other community organizations.
The primary product domain is [abusua.net](https://abusua.net/).
