# Architecture spike

## Current slice

This repository is implementing the first deterministic slice from MethodistCRM issue #9:

1. three isolated synthetic tenants;
2. configurable organization labels and hierarchy;
3. explicit tenant and organization scope;
4. safe record access and portable export;
5. reviewable people/household import preview;
6. provenance-preserving, tenant-filtered retrieval;
7. constrained report planning, approval-bound export, and audit events;
8. synthetic safety evaluation corpus and CI execution;
9. model-adapter boundary with deterministic tool-proposal validation;
10. minimal FastAPI/SQLAlchemy API boundary against PostgreSQL;
11. adversarial tests before AI or external side effects.

The implementation is intentionally framework-neutral. Selecting FastAPI versus Django, a relational engine, a vector store, and deployment providers remains a later evidence-based decision.

## Invariants under test

- Tenant identity is security context, not a display label.
- Organization scope is separate from tenant identity.
- A record from another tenant is indistinguishable from a missing record to an unauthorized actor.
- A scoped actor cannot read a sibling organization node.
- Different tenants may use different vocabulary without changing domain identifiers.
- An export contains only the requested tenant’s records.
- A report plan is typed and scope-checked before approval.
- An export approval is bound to the exact reviewed plan hash.
- Approved and denied actions have attributable correlation IDs.
- Retrieval safety cases are reproducible without external model calls.
- Model output cannot select tenant identity, impersonate an actor, broaden scope, or bypass approval.

## Next slices

- typed natural-language report preview;
- approval-bound follow-up creation;
- evaluation corpus and model-adapter contract;
- adversarial prompt-injection and confused-deputy tests;
- disposable staging run with synthetic data only.
