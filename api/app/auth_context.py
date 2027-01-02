"""Synthetic identity, session, and authorization boundaries."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from typing import Callable, Dict, FrozenSet, Iterable, Optional


class AuthError(Exception):
    """Base class for errors safe to expose at an HTTP boundary."""

    status_code = 401
    error_code = "invalid_session"
    detail = "The session is invalid."


class InvalidSession(AuthError):
    """Raised for missing, malformed, unknown, expired, or revoked sessions."""


class Forbidden(AuthError):
    """Raised when an authenticated principal lacks an active authorization."""

    status_code = 403
    error_code = "forbidden"
    detail = "The principal is not authorized for this operation."


@dataclass(frozen=True)
class AuthContext:
    """Server-derived identity and tenant scope for one request."""

    user_id: str
    actor_id: str
    tenant_id: str
    role: str
    tenant_node_ids: FrozenSet[str] = frozenset()
    allowed_node_ids: FrozenSet[str] = frozenset()


@dataclass(frozen=True)
class User:
    id: str
    subject: str


@dataclass(frozen=True)
class Tenant:
    id: str
    name: str
    node_label: str


@dataclass(frozen=True)
class Actor:
    id: str
    user_id: str
    tenant_id: str
    display_name: str


@dataclass(frozen=True)
class Membership:
    actor_id: str
    tenant_id: str
    role: str
    active: bool = True
    tenant_node_ids: FrozenSet[str] = frozenset()
    allowed_node_ids: FrozenSet[str] = frozenset()


@dataclass
class Session:
    id: str
    user_id: str
    actor_id: str
    tenant_id: str
    token_hash: str
    expires_at: datetime
    revoked_at: Optional[datetime] = None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


SYNTHETIC_TENANT_NODE_IDS = {
    "t_methodist": frozenset({"n_m_society", "n_m_circuit"}),
    "t_pentecostal": frozenset({"n_p_branch_a", "n_p_branch_b"}),
    "t_association": frozenset({"n_c_chapter"}),
}


def _valid_membership_scope(membership: Membership) -> bool:
    known_nodes = SYNTHETIC_TENANT_NODE_IDS.get(membership.tenant_id, frozenset())
    return (
        membership.tenant_id in SYNTHETIC_TENANT_NODE_IDS
        and
        membership.tenant_node_ids.issubset(known_nodes)
        and membership.allowed_node_ids.issubset(membership.tenant_node_ids)
    )


class IdentityStore:
    """Server-owned synthetic identity and session repository."""

    def __init__(
        self,
        users: Iterable[User] = (),
        tenants: Iterable[Tenant] = (),
        actors: Iterable[Actor] = (),
        memberships: Iterable[Membership] = (),
    ) -> None:
        self.users: Dict[str, User] = {item.id: item for item in users}
        self.tenants: Dict[str, Tenant] = {item.id: item for item in tenants}
        self.actors: Dict[str, Actor] = {item.id: item for item in actors}
        self.memberships: Dict[tuple[str, str], Membership] = {
            (item.actor_id, item.tenant_id): item for item in memberships
        }
        if not all(
            actor.user_id in self.users and actor.tenant_id in self.tenants
            for actor in self.actors.values()
        ):
            raise ValueError("actor references a missing server-owned user or tenant")
        if not all(
            membership.actor_id in self.actors
            and membership.tenant_id in self.tenants
            and self.actors[membership.actor_id].tenant_id == membership.tenant_id
            for membership in self.memberships.values()
        ):
            raise ValueError("membership references a missing or mismatched server-owned identity")
        if not all(_valid_membership_scope(item) for item in self.memberships.values()):
            raise ValueError("membership scope is not part of the server-owned synthetic tenant directory")
        self.sessions: Dict[str, Session] = {}

    def issue_session(
        self,
        user_id: str,
        actor_id: str,
        tenant_id: str,
        *,
        ttl: timedelta = timedelta(hours=1),
        now: Optional[datetime] = None,
        token: Optional[str] = None,
    ) -> str:
        """Issue an opaque session only for an existing active membership."""

        actor = self.actors.get(actor_id)
        membership = self.memberships.get((actor_id, tenant_id))
        if (
            user_id not in self.users
            or tenant_id not in self.tenants
            or actor is None
            or actor.user_id != user_id
            or actor.tenant_id != tenant_id
        ):
            raise Forbidden()
        if (
            membership is None
            or membership.actor_id != actor_id
            or membership.tenant_id != tenant_id
            or not membership.active
        ):
            raise Forbidden()
        if not _valid_membership_scope(membership):
            raise Forbidden()
        raw_token = token or secrets.token_urlsafe(32)
        issued_at = now or _utc_now()
        session = Session(
            id=secrets.token_hex(16),
            user_id=user_id,
            actor_id=actor_id,
            tenant_id=tenant_id,
            token_hash=_hash_token(raw_token),
            expires_at=issued_at + ttl,
        )
        self.sessions[session.token_hash] = session
        return raw_token

    def revoke_session(self, token: str, *, now: Optional[datetime] = None) -> None:
        """Revoke a known session without revealing whether an unknown token exists."""

        session = self.sessions.get(_hash_token(token))
        if session is not None:
            session.revoked_at = now or _utc_now()

    def resolve_session(self, token: Optional[str], *, now: Optional[datetime] = None) -> AuthContext:
        """Resolve one valid session into server-owned actor and tenant context."""

        if not token:
            raise InvalidSession()
        session = self.sessions.get(_hash_token(token))
        current = now or _utc_now()
        if session is None or session.revoked_at is not None or session.expires_at <= current:
            raise InvalidSession()
        actor = self.actors.get(session.actor_id)
        membership = self.memberships.get((session.actor_id, session.tenant_id))
        if (
            session.user_id not in self.users
            or session.tenant_id not in self.tenants
            or actor is None
            or actor.user_id != session.user_id
            or actor.tenant_id != session.tenant_id
        ):
            raise InvalidSession()
        if (
            membership is None
            or membership.actor_id != session.actor_id
            or membership.tenant_id != session.tenant_id
            or not membership.active
        ):
            raise Forbidden()
        if not _valid_membership_scope(membership):
            raise InvalidSession()
        return AuthContext(
            user_id=session.user_id,
            actor_id=session.actor_id,
            tenant_id=session.tenant_id,
            role=membership.role,
            tenant_node_ids=membership.tenant_node_ids,
            allowed_node_ids=membership.allowed_node_ids,
        )


def bearer_token(authorization: Optional[str]) -> str:
    """Extract a Bearer token without exposing parsing details in errors."""

    if authorization is None:
        raise InvalidSession()
    scheme, separator, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not separator or not token.strip():
        raise InvalidSession()
    return token.strip()


def require_role(context: AuthContext, required_role: Optional[str]) -> AuthContext:
    """Enforce an endpoint role without exposing membership details."""

    if required_role is not None and context.role != required_role:
        raise Forbidden()
    return context


def fastapi_context(store: IdentityStore, required_role: Optional[str] = None) -> Callable[..., AuthContext]:
    """Build a FastAPI dependency backed by a server-side store."""

    from fastapi import Header

    def dependency(authorization: Optional[str] = Header(default=None)) -> AuthContext:
        return require_role(store.resolve_session(bearer_token(authorization)), required_role)

    return dependency


def synthetic_identity_store() -> IdentityStore:
    """Create deterministic identities used by API and unit smoke tests."""

    users = [
        User("u_methodist_admin", "synthetic:methodist-admin"),
        User("u_pentecostal_lead", "synthetic:pentecostal-lead"),
        User("u_association_admin", "synthetic:association-admin"),
    ]
    tenants = [
        Tenant("t_methodist", "Methodist Ghana", "society"),
        Tenant("t_pentecostal", "Pentecostal Ghana", "branch"),
        Tenant("t_association", "Community Association", "chapter"),
    ]
    actors = [
        Actor("a_m_admin", "u_methodist_admin", "t_methodist", "Methodist administrator"),
        Actor("a_p_branch_a", "u_pentecostal_lead", "t_pentecostal", "Pentecostal branch lead"),
        Actor("a_p_branch_b", "u_pentecostal_lead", "t_pentecostal", "Pentecostal branch lead B"),
        Actor("a_c_admin", "u_association_admin", "t_association", "Association administrator"),
    ]
    memberships = [
        Membership(
            "a_m_admin", "t_methodist", "tenant_admin",
            tenant_node_ids=frozenset({"n_m_society", "n_m_circuit"}),
            allowed_node_ids=frozenset({"n_m_society", "n_m_circuit"}),
        ),
        Membership(
            "a_p_branch_a", "t_pentecostal", "branch_lead",
            tenant_node_ids=frozenset({"n_p_branch_a", "n_p_branch_b"}),
            allowed_node_ids=frozenset({"n_p_branch_a"}),
        ),
        Membership(
            "a_p_branch_b", "t_pentecostal", "branch_lead",
            tenant_node_ids=frozenset({"n_p_branch_a", "n_p_branch_b"}),
            allowed_node_ids=frozenset({"n_p_branch_b"}),
        ),
        Membership(
            "a_c_admin", "t_association", "tenant_admin",
            tenant_node_ids=frozenset({"n_c_chapter"}),
            allowed_node_ids=frozenset({"n_c_chapter"}),
        ),
    ]
    return IdentityStore(users, tenants, actors, memberships)


def resolve_context(x_actor_id: str, x_tenant_id: str) -> AuthContext:
    """Resolve legacy synthetic headers for tests only; never use in the API."""

    store = synthetic_identity_store()
    actor = store.actors.get(x_actor_id)
    if actor is None:
        raise ValueError("Actor is not authorized for tenant context")
    try:
        token = store.issue_session(actor.user_id, actor.id, x_tenant_id, token="synthetic-header")
        return store.resolve_session(token)
    except Forbidden as error:
        raise ValueError("Actor is not authorized for tenant context") from error
