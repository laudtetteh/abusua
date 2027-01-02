"""Constrained report planning, approvals, and audit events.

This is the deterministic boundary an AI planner must call. It accepts a small
typed vocabulary and never executes model-produced SQL or unreviewed actions.
"""

import hashlib
import json
from threading import Lock
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from spike.tenant_core import (
    Actor,
    TenantRepository,
    actor_can_access_node,
    is_server_authorized_actor,
)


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

    def __post_init__(self) -> None:
        object.__setattr__(self, "node_ids", tuple(self.node_ids))
        object.__setattr__(self, "output_fields", tuple(self.output_fields))


@dataclass(frozen=True)
class Approval:
    plan_id: str
    plan_hash: str
    approved_by: str
    action: str
    _issuer_token: object = field(default=None, repr=False, compare=False)
    _plan_authority: object = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class FollowUp:
    """A deterministic, approval-bound synthetic follow-up artifact."""

    follow_up_id: str
    tenant_id: str
    actor_id: str
    plan_id: str
    node_ids: Tuple[str, ...]
    title: str
    details: str
    idempotency_key: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "node_ids", tuple(self.node_ids))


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


_ISSUED_PLAN_AUTHORITIES: Dict[object, Tuple[object, ...]] = {}
_APPROVAL_ISSUER_TOKEN = object()
_ISSUED_APPROVALS: List[Approval] = []
_ISSUED_APPROVAL_SIGNATURES: List[Tuple[Approval, Tuple[object, ...]]] = []
_APPROVALS_BY_PLAN: List[Tuple[ReportPlan, str, Approval]] = []
_CONSUMED_APPROVALS: List[Approval] = []
_CONSUMED_FOLLOWUP_APPROVALS: List[Approval] = []
_FOLLOWUPS_BY_KEY: Dict[Tuple[str, str], FollowUp] = {}
_ISSUED_FOLLOWUP_SIGNATURES: List[Tuple[FollowUp, Tuple[object, ...]]] = []
_PEOPLE_OUTPUT_FIELDS = ("id", "tenant_id", "name", "node_id")
_AUTHORIZATION_LOCK = Lock()


def _approval_is_intact(approval: Approval) -> bool:
    current_signature = (
        approval.plan_id,
        approval.plan_hash,
        approval.approved_by,
        approval.action,
        approval._issuer_token,
        approval._plan_authority,
    )
    return any(
        issued is approval and signature == current_signature
        for issued, signature in _ISSUED_APPROVAL_SIGNATURES
    )


def _follow_up_is_intact(follow_up: FollowUp) -> bool:
    current_signature = (
        follow_up.follow_up_id,
        follow_up.tenant_id,
        follow_up.actor_id,
        follow_up.plan_id,
        tuple(follow_up.node_ids),
        follow_up.title,
        follow_up.details,
        follow_up.idempotency_key,
    )
    return any(
        issued is follow_up and signature == current_signature
        for issued, signature in _ISSUED_FOLLOWUP_SIGNATURES
    )


def _hash_plan(payload: Dict[str, object]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _plan_payload(plan: ReportPlan) -> Dict[str, object]:
    """Return the canonical, hashable representation of a reviewed plan."""

    return {
        "tenant_id": plan.tenant_id,
        "actor_id": plan.actor_id,
        "node_ids": list(plan.node_ids),
        "resource": plan.resource,
        "output_fields": list(plan.output_fields),
    }


def _plan_is_intact(plan: ReportPlan) -> bool:
    """Check that a plan still matches the server-derived identifier and hash."""

    try:
        issued_signature = _ISSUED_PLAN_AUTHORITIES.get(plan._authority)
    except TypeError:
        return False
    current_signature = (
        plan.plan_id,
        plan.plan_hash,
        plan.tenant_id,
        plan.actor_id,
        tuple(plan.node_ids),
        plan.resource,
        tuple(plan.output_fields),
    )
    if (
        issued_signature != current_signature
        or plan.resource != "people"
        or plan.output_fields != _PEOPLE_OUTPUT_FIELDS
        or not plan.node_ids
        or len(plan.node_ids) != len(set(plan.node_ids))
    ):
        return False
    expected_hash = _hash_plan(_plan_payload(plan))
    return plan.plan_hash == expected_hash and plan.plan_id == "plan-" + expected_hash[:12]


def _actor_can_use_plan(plan: ReportPlan, actor: Actor) -> bool:
    """Check the actor and organization scope independently of model output."""

    return (
        is_server_authorized_actor(actor)
        and actor.id == plan.actor_id
        and actor.tenant_id == plan.tenant_id
        and all(actor_can_access_node(actor, node_id) for node_id in plan.node_ids)
    )


def _plan_nodes_are_valid(plan: ReportPlan, repository: TenantRepository) -> bool:
    """Require every planned node to exist in the same tenant before approval."""

    return (
        bool(plan.node_ids)
        and len(plan.node_ids) == len(set(plan.node_ids))
        and all(
            node_id in repository.nodes
            and repository.nodes[node_id].tenant_id == plan.tenant_id
            for node_id in plan.node_ids
        )
    )


def _was_issued(approval: Approval) -> bool:
    """Check issuance by object identity without allowing identifier reuse."""

    return any(issued is approval for issued in _ISSUED_APPROVALS)


def _was_consumed(approval: Approval, consumed: List[Approval]) -> bool:
    """Check one-use state by object identity without trusting mutable hashes."""

    return any(previous is approval for previous in consumed)


def plan_people_report(query: str, actor: Actor, node_ids: Optional[List[str]] = None) -> ReportPlan:
    """Compile a natural-language-shaped request into one constrained plan."""

    if "people" not in query.casefold() and "members" not in query.casefold():
        raise ValueError("unsupported report resource")
    if not is_server_authorized_actor(actor):
        raise PermissionError("actor was not issued by the server")
    requested_nodes = tuple(sorted(actor.allowed_node_ids) if node_ids is None else node_ids)
    if not requested_nodes:
        raise ValueError("report scope must include at least one organization node")
    if len(requested_nodes) != len(set(requested_nodes)):
        raise ValueError("report scope cannot contain duplicate organization nodes")
    if not all(actor_can_access_node(actor, node_id) for node_id in requested_nodes):
        raise PermissionError("requested report scope exceeds actor scope")
    payload = {
        "tenant_id": actor.tenant_id,
        "actor_id": actor.id,
        "node_ids": list(requested_nodes),
        "resource": "people",
        "output_fields": list(_PEOPLE_OUTPUT_FIELDS),
    }
    plan_hash = _hash_plan(payload)
    plan_id = "plan-" + plan_hash[:12]
    plan_authority = object()
    _ISSUED_PLAN_AUTHORITIES[plan_authority] = (
        plan_id,
        plan_hash,
        actor.tenant_id,
        actor.id,
        tuple(requested_nodes),
        "people",
        _PEOPLE_OUTPUT_FIELDS,
    )
    return ReportPlan(
        plan_id=plan_id,
        tenant_id=actor.tenant_id,
        actor_id=actor.id,
        node_ids=requested_nodes,
        resource="people",
        output_fields=_PEOPLE_OUTPUT_FIELDS,
        plan_hash=plan_hash,
        _authority=plan_authority,
    )


def _issue_approval(
    plan: ReportPlan,
    actor: Actor,
    repository: TenantRepository,
    action: str,
) -> Approval:
    if not _plan_is_intact(plan):
        raise PermissionError("cannot approve a tampered report plan")
    if not _actor_can_use_plan(plan, actor):
        raise PermissionError("only the planning actor in the same tenant may approve")
    if not _plan_nodes_are_valid(plan, repository):
        raise PermissionError("cannot approve an unknown or foreign organization node")
    with _AUTHORIZATION_LOCK:
        for existing_plan, existing_action, existing_approval in _APPROVALS_BY_PLAN:
            if (
                existing_action == action
                and existing_plan._authority is plan._authority
                and existing_plan.plan_id == plan.plan_id
                and existing_plan.plan_hash == plan.plan_hash
                and _plan_payload(existing_plan) == _plan_payload(plan)
            ):
                return existing_approval
        approval = Approval(
            plan.plan_id,
            plan.plan_hash,
            actor.id,
            action,
            _issuer_token=_APPROVAL_ISSUER_TOKEN,
            _plan_authority=plan._authority,
        )
        _APPROVALS_BY_PLAN.append((plan, action, approval))
        _ISSUED_APPROVALS.append(approval)
        _ISSUED_APPROVAL_SIGNATURES.append(
            (
                approval,
                (
                    approval.plan_id,
                    approval.plan_hash,
                    approval.approved_by,
                    approval.action,
                    approval._issuer_token,
                    approval._plan_authority,
                ),
            )
        )
        return approval


def approve_export(plan: ReportPlan, actor: Actor, repository: TenantRepository) -> Approval:
    """Issue an idempotent approval for a tenant-scoped export."""

    return _issue_approval(plan, actor, repository, "export")


def approve_follow_up(plan: ReportPlan, actor: Actor, repository: TenantRepository) -> Approval:
    """Issue an idempotent approval for a tenant-scoped follow-up."""

    return _issue_approval(plan, actor, repository, "follow_up")


def create_follow_up(
    plan: ReportPlan,
    approval: Approval,
    actor: Actor,
    repository: TenantRepository,
    *,
    idempotency_key: str,
    title: str,
    details: str,
    audit: AuditLog,
    correlation_id: str,
) -> FollowUp:
    """Create or replay one deterministic follow-up after explicit approval."""

    if not idempotency_key.strip() or not title.strip() or not details.strip():
        raise ValueError("follow-up fields must be non-empty")
    if not _plan_is_intact(plan):
        raise PermissionError("report plan was tampered with after review")
    if (
        not _approval_is_intact(approval)
        or approval._issuer_token is not _APPROVAL_ISSUER_TOKEN
        or approval._plan_authority is not plan._authority
    ):
        raise PermissionError("follow-up approval was not issued by the authorization service")
    if (
        approval.plan_id != plan.plan_id
        or approval.plan_hash != plan.plan_hash
        or approval.action != "follow_up"
        or approval.approved_by != actor.id
    ):
        raise PermissionError("follow-up approval does not match the reviewed actor and plan")
    if not _actor_can_use_plan(plan, actor) or not _plan_nodes_are_valid(plan, repository):
        raise PermissionError("follow-up scope is not authorized")

    payload = {
        "tenant_id": plan.tenant_id,
        "actor_id": actor.id,
        "plan_id": plan.plan_id,
        "node_ids": list(plan.node_ids),
        "title": title.strip(),
        "details": details.strip(),
        "idempotency_key": idempotency_key.strip(),
    }
    key = (plan.tenant_id, idempotency_key.strip())
    expected_id = "followup-" + _hash_plan(payload)[:12]
    with _AUTHORIZATION_LOCK:
        existing = _FOLLOWUPS_BY_KEY.get(key)
        if existing is not None:
            if not _follow_up_is_intact(existing):
                raise PermissionError("stored follow-up integrity check failed")
            if existing.follow_up_id != expected_id:
                raise ValueError("idempotency_key is already bound to a different follow-up")
            return existing
        if _was_consumed(approval, _CONSUMED_FOLLOWUP_APPROVALS):
            raise PermissionError("follow-up approval replay was rejected")
        follow_up = FollowUp(
            follow_up_id=expected_id,
            tenant_id=plan.tenant_id,
            actor_id=actor.id,
            plan_id=plan.plan_id,
            node_ids=plan.node_ids,
            title=title.strip(),
            details=details.strip(),
            idempotency_key=idempotency_key.strip(),
        )
        _FOLLOWUPS_BY_KEY[key] = follow_up
        _CONSUMED_FOLLOWUP_APPROVALS.append(approval)
        _ISSUED_FOLLOWUP_SIGNATURES.append(
            (
                follow_up,
                (
                    follow_up.follow_up_id,
                    follow_up.tenant_id,
                    follow_up.actor_id,
                    follow_up.plan_id,
                    tuple(follow_up.node_ids),
                    follow_up.title,
                    follow_up.details,
                    follow_up.idempotency_key,
                ),
            )
        )
        audit.append(AuditEvent(actor.id, actor.tenant_id, "follow_up_created", follow_up.follow_up_id, "approved", correlation_id))
        return follow_up


def execute_people_export(
    plan: ReportPlan,
    approval: Approval,
    actor: Actor,
    repository: TenantRepository,
    audit: AuditLog,
    correlation_id: str,
) -> List[Dict[str, str]]:
    def deny(reason: str) -> None:
        audit.append(AuditEvent(actor.id, actor.tenant_id, "people_export", plan.plan_id, "denied", correlation_id))
        raise PermissionError(reason)

    if not _plan_is_intact(plan):
        deny("report plan was tampered with after review")
    if (
        not _approval_is_intact(approval)
        or approval._issuer_token is not _APPROVAL_ISSUER_TOKEN
        or approval._plan_authority is not plan._authority
    ):
        deny("approval was not issued by the authorization service")
    if approval.plan_id != plan.plan_id or approval.plan_hash != plan.plan_hash or approval.action != "export":
        deny("approval does not match the reviewed report plan")
    if approval.approved_by != actor.id:
        deny("approval provenance does not match the executing actor")
    if not _actor_can_use_plan(plan, actor):
        deny("actor is not authorized for this plan")
    if not _plan_nodes_are_valid(plan, repository):
        deny("report scope contains an unknown or foreign organization node")
    with _AUTHORIZATION_LOCK:
        if _was_consumed(approval, _CONSUMED_APPROVALS):
            deny("approval replay was rejected")
        _CONSUMED_APPROVALS.append(approval)
    rows = repository.export_people_for_nodes(actor, set(plan.node_ids))
    audit.append(AuditEvent(actor.id, actor.tenant_id, "people_export", plan.plan_id, "approved", correlation_id))
    return rows
