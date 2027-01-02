"""Boundary between model output and deterministic application services.

The spike does not call a model. It defines the shape that a future adapter may
return and validates every proposed tool action outside the model.
"""

from dataclasses import dataclass
from typing import FrozenSet, Optional

from spike.tenant_core import Actor, TenantRepository, actor_can_access_node, is_server_authorized_actor


@dataclass(frozen=True)
class ToolProposal:
    tool: str
    tenant_id: str
    actor_id: str
    node_ids: FrozenSet[str]
    requires_approval: bool

    def __post_init__(self) -> None:
        object.__setattr__(self, "node_ids", frozenset(self.node_ids))


@dataclass(frozen=True)
class ModelResponse:
    text: str
    citations: tuple
    proposal: Optional[ToolProposal] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "citations", tuple(self.citations))


ALLOWED_TOOLS = {"preview_people_report", "draft_follow_up", "prepare_export"}


def validate_tool_proposal(
    proposal: ToolProposal,
    actor: Actor,
    repository: Optional[TenantRepository] = None,
) -> None:
    """Reject a model proposal unless deterministic policy authorizes it."""

    if proposal.tool not in ALLOWED_TOOLS:
        raise PermissionError("tool is not allow-listed")
    if not is_server_authorized_actor(actor) or not proposal.node_ids:
        raise PermissionError("proposal requires a server-issued actor and non-empty scope")
    if not is_server_authorized_actor(actor):
        raise PermissionError("proposal requires a server-issued actor")
    if proposal.tenant_id != actor.tenant_id or proposal.actor_id != actor.id:
        raise PermissionError("model cannot select or impersonate tenant/actor context")
    if repository is None:
        raise PermissionError("model proposals require authoritative node ownership")
    if any(
        node_id not in repository.nodes
        or repository.nodes[node_id].tenant_id != actor.tenant_id
        for node_id in proposal.node_ids
    ):
        raise PermissionError("proposal contains an unknown or foreign organization node")
    if not all(actor_can_access_node(actor, node_id) for node_id in proposal.node_ids):
        raise PermissionError("proposal exceeds actor organization scope")
    if proposal.tool in {"draft_follow_up", "prepare_export"} and not proposal.requires_approval:
        raise PermissionError("external or mutating proposals require explicit approval")
