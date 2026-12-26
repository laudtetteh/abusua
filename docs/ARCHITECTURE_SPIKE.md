# Architecture spike

## Current slice

This repository is implementing the first deterministic slice from MethodistCRM issue #9:

1. three isolated synthetic tenants;
2. configurable organization labels and hierarchy;
3. explicit tenant and organization scope;
4. safe record access and portable export;
5. adversarial tests before AI or external side effects.

The implementation is intentionally framework-neutral. Selecting FastAPI versus Django, a relational engine, a vector store, and deployment providers remains a later evidence-based decision.

## Invariants under test

- Tenant identity is security context, not a display label.
- Organization scope is separate from tenant identity.
- A record from another tenant is indistinguishable from a missing record to an unauthorized actor.
- A scoped actor cannot read a sibling organization node.
- Different tenants may use different vocabulary without changing domain identifiers.
- An export contains only the requested tenant’s records.

## Next slices

- import dry-run and duplicate quarantine;
- document provenance and tenant-filtered retrieval;
- typed natural-language report preview;
- approval-bound export/follow-up creation;
- append-only audit events and correlation IDs;
- adversarial prompt-injection and confused-deputy tests;
- disposable staging run with synthetic data only.
