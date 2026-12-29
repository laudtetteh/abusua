"""Constrained report planning, approvals, and audit events.

This is the deterministic boundary an AI planner must call. It accepts a small
typed vocabulary and never executes model-produced SQL or unreviewed actions.
"""

import hashlib
import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from spike.tenant_core import Actor, TenantRepository, actor_can_access_node, is_server_authorized_actor


@dataclass(frozen=True)
class ReportPlan:
    plan_id: str
    tenant_id: str
    actor_id: str
    node_ids: Tuple[str, ...]
    resource: str
    output_fields: Tuple[str, ...]
    plan_hash: str
    _authority: object = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class Approval:
    plan_id: str
    plan_hash: str
    approved_by: str
    action: str
    _authority: object = field(default=None, repr=False, compare=False)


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


_PLAN_AUTHORITY = object()
_APPROVAL_AUTHORITY = object()


def _hash_plan(payload: Dict[str, object]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _plan_id(plan_hash: str) -> str:
    return "plan-" + plan_hash[:12]


def plan_people_report(query: str, actor: Actor, node_ids: Optional[List[str]] = None) -> ReportPlan:
    """Compile a natural-language-shaped request into one constrained plan."""

    if "people" not in query.casefold() and "members" not in query.casefold():
        raise ValueError("unsupported report resource")
    if not is_server_authorized_actor(actor):
        raise PermissionError("actor was not issued by the server")
    requested_nodes = tuple(sorted(actor.allowed_node_ids) if node_ids is None else node_ids)
    if not requested_nodes or not all(actor_can_access_node(actor, node_id) for node_id in requested_nodes):
        raise PermissionError("requested report scope exceeds actor scope")
    payload = {
        "tenant_id": actor.tenant_id,
        "actor_id": actor.id,
        "node_ids": requested_nodes,
        "resource": "people",
        "output_fields": ("id", "tenant_id", "name", "node_id"),
    }
    plan_hash = _hash_plan(payload)
    return ReportPlan(plan_id=_plan_id(plan_hash), plan_hash=plan_hash, _authority=_PLAN_AUTHORITY, **payload)


def approve_export(plan: ReportPlan, actor: Actor) -> Approval:
    if plan._authority is not _PLAN_AUTHORITY:
        raise PermissionError("report plan was not issued by the server")
    if not is_server_authorized_actor(actor):
        raise PermissionError("actor was not issued by the server")
    expected_hash = _hash_plan({
        "tenant_id": plan.tenant_id,
        "actor_id": plan.actor_id,
        "node_ids": plan.node_ids,
        "resource": plan.resource,
        "output_fields": plan.output_fields,
    })
    if plan.plan_hash != expected_hash or plan.plan_id != _plan_id(expected_hash):
        raise PermissionError("report plan integrity check failed")
    if actor.id != plan.actor_id or actor.tenant_id != plan.tenant_id:
        raise PermissionError("only the planning actor in the same tenant may approve")
    return Approval(plan.plan_id, plan.plan_hash, actor.id, "export", _APPROVAL_AUTHORITY)


def execute_people_export(plan: ReportPlan, approval: Approval, actor: Actor, repository: TenantRepository, audit: AuditLog, correlation_id: str) -> List[Dict[str, str]]:
    expected_payload = {
        "tenant_id": plan.tenant_id,
        "actor_id": plan.actor_id,
        "node_ids": plan.node_ids,
        "resource": plan.resource,
        "output_fields": plan.output_fields,
    }
    if (
        approval.plan_id != plan.plan_id
        or approval.plan_hash != plan.plan_hash
        or approval.approved_by != plan.actor_id
        or plan._authority is not _PLAN_AUTHORITY
        or approval._authority is not _APPROVAL_AUTHORITY
        or approval.action != "export"
        or plan.plan_hash != _hash_plan(expected_payload)
        or plan.plan_id != _plan_id(plan.plan_hash)
    ):
        audit.append(AuditEvent(actor.id, actor.tenant_id, "people_export", plan.plan_id, "denied", correlation_id))
        raise PermissionError("approval does not match the reviewed report plan")
    if actor.id != plan.actor_id or actor.tenant_id != plan.tenant_id:
        audit.append(AuditEvent(actor.id, actor.tenant_id, "people_export", plan.plan_id, "denied", correlation_id))
        raise PermissionError("actor is not authorized for this plan")
    if not is_server_authorized_actor(actor):
        audit.append(AuditEvent(actor.id, actor.tenant_id, "people_export", plan.plan_id, "denied", correlation_id))
        raise PermissionError("actor was not issued by the server")
    rows = repository.export_people_for_nodes(actor, set(plan.node_ids))
    audit.append(AuditEvent(actor.id, actor.tenant_id, "people_export", plan.plan_id, "approved", correlation_id))
    return rows
