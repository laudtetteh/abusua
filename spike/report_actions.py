"""Constrained report planning, approvals, and audit events.

This is the deterministic boundary an AI planner must call. It accepts a small
typed vocabulary and never executes model-produced SQL or unreviewed actions.
"""

import hashlib
import json
from dataclasses import dataclass
from typing import Dict, List, Optional

from spike.tenant_core import Actor, TenantRepository


@dataclass(frozen=True)
class ReportPlan:
    plan_id: str
    tenant_id: str
    actor_id: str
    node_ids: List[str]
    resource: str
    output_fields: List[str]
    plan_hash: str


@dataclass(frozen=True)
class Approval:
    plan_id: str
    plan_hash: str
    approved_by: str
    action: str


@dataclass(frozen=True)
class AuditEvent:
    actor_id: str
    tenant_id: str
    action: str
    target_id: str
    outcome: str
    correlation_id: str


class AuditLog:
    def __init__(self):
        self._events: List[AuditEvent] = []

    def append(self, event: AuditEvent) -> None:
        self._events.append(event)

    @property
    def events(self) -> List[AuditEvent]:
        return list(self._events)


def _hash_plan(payload: Dict[str, object]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def plan_people_report(query: str, actor: Actor, node_ids: Optional[List[str]] = None) -> ReportPlan:
    """Compile a natural-language-shaped request into one constrained plan."""

    if "people" not in query.casefold() and "members" not in query.casefold():
        raise ValueError("unsupported report resource")
    requested_nodes = list(node_ids or sorted(actor.allowed_node_ids))
    if actor.role != "tenant_admin" and not set(requested_nodes).issubset(actor.allowed_node_ids):
        raise PermissionError("requested report scope exceeds actor scope")
    payload = {
        "tenant_id": actor.tenant_id,
        "actor_id": actor.id,
        "node_ids": requested_nodes,
        "resource": "people",
        "output_fields": ["id", "tenant_id", "name", "node_id"],
    }
    plan_id = "plan-" + _hash_plan(payload)[:12]
    return ReportPlan(plan_id=plan_id, plan_hash=_hash_plan(payload), **payload)


def approve_export(plan: ReportPlan, actor: Actor) -> Approval:
    if actor.id != plan.actor_id or actor.tenant_id != plan.tenant_id:
        raise PermissionError("only the planning actor in the same tenant may approve")
    return Approval(plan.plan_id, plan.plan_hash, actor.id, "export")


def execute_people_export(plan: ReportPlan, approval: Approval, actor: Actor, repository: TenantRepository, audit: AuditLog, correlation_id: str) -> List[Dict[str, str]]:
    if approval.plan_id != plan.plan_id or approval.plan_hash != plan.plan_hash or approval.action != "export":
        audit.append(AuditEvent(actor.id, actor.tenant_id, "people_export", plan.plan_id, "denied", correlation_id))
        raise PermissionError("approval does not match the reviewed report plan")
    if actor.id != plan.actor_id or actor.tenant_id != plan.tenant_id:
        audit.append(AuditEvent(actor.id, actor.tenant_id, "people_export", plan.plan_id, "denied", correlation_id))
        raise PermissionError("actor is not authorized for this plan")
    rows = repository.export_people_for_nodes(actor, set(plan.node_ids))
    audit.append(AuditEvent(actor.id, actor.tenant_id, "people_export", plan.plan_id, "approved", correlation_id))
    return rows
