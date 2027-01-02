"""Provider-neutral account, invitation, and recovery boundaries.

This module deliberately keeps credentials, tokens, and lifecycle state in an
in-process adapter.  It models the server-owned contract without selecting an
identity provider, sending messages, or adding persistence to the synthetic
spike.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import wraps
import hashlib
import hmac
import secrets
from threading import RLock
from typing import Callable, Dict, FrozenSet, Mapping, Optional

from .auth_context import (
    Actor,
    AuthError,
    AuthContext,
    Forbidden,
    IdentityStore,
    InvalidSession,
    Membership,
    User,
    synthetic_identity_store,
)


TokenFactory = Callable[[], str]
RecoveryDelivery = Callable[[str, str], None]
Clock = Callable[[], datetime]


class AccountAuthError(AuthError):
    """Base class for provider-neutral account boundary failures."""

    status_code = 400
    error_code = "account_auth_error"
    detail = "The account operation could not be completed."


class InvalidCredentials(AccountAuthError):
    """Raised for every authentication failure, including unknown accounts."""

    status_code = 401
    error_code = "invalid_credentials"
    detail = "The account credentials are invalid."


class InvalidInvitation(AccountAuthError):
    """Raised for unknown, expired, revoked, replayed, or mis-scoped invites."""

    error_code = "invalid_invitation"
    detail = "The invitation is invalid."


class InvalidRecovery(AccountAuthError):
    """Raised for unknown, expired, revoked, replayed, or malformed recovery."""

    error_code = "invalid_recovery"
    detail = "The recovery request is invalid."


@dataclass(frozen=True)
class AuditEvent:
    """A redacted lifecycle event that never stores credentials or raw tokens."""

    action: str
    outcome: str
    user_id: Optional[str] = None
    actor_id: Optional[str] = None
    tenant_id: Optional[str] = None


@dataclass
class Invitation:
    """Server-side invitation state keyed by a hash of the opaque token."""

    token_hash: str
    user_id: str
    actor_id: str
    tenant_id: str
    role: str
    allowed_node_ids: FrozenSet[str]
    expires_at: datetime
    invited_by_actor_id: str
    accepted_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None


@dataclass
class RecoveryRequest:
    """One-time server-side recovery state keyed by a token hash."""

    token_hash: str
    user_id: str
    expires_at: datetime
    used_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _hash_value(value: str) -> str:
    """Hash opaque tokens deterministically before retaining them."""

    if not isinstance(value, str) or not value:
        raise ValueError("opaque values must be non-empty strings")

    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _maybe_hash_value(value: object) -> Optional[str]:
    """Hash an opaque token or return no match for malformed input."""

    if not isinstance(value, str) or not value:
        return None
    return _hash_value(value)


def _hash_secret(secret: str) -> str:
    """Hash a credential with a per-value salt for the synthetic adapter."""

    if not isinstance(secret, str) or not secret:
        raise ValueError("credentials must be non-empty strings")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), salt, 120_000)
    return f"{salt.hex()}${digest.hex()}"


_DUMMY_SECRET_HASH = _hash_secret("synthetic-invalid-account-secret")


def _synchronized(method):
    """Serialize lifecycle mutations in the in-process synthetic adapter."""

    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)

    return wrapped


def _secret_matches(stored: str, candidate: str) -> bool:
    """Compare a candidate credential without exposing malformed input errors."""

    if not isinstance(candidate, str) or "$" not in stored:
        return False
    salt_hex, digest_hex = stored.split("$", 1)
    try:
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except ValueError:
        return False
    actual = hashlib.pbkdf2_hmac("sha256", candidate.encode("utf-8"), salt, 120_000)
    return hmac.compare_digest(actual, expected)


def _default_token_factory() -> str:
    return secrets.token_urlsafe(32)


def _valid_ttl(ttl: object, now: object = None) -> bool:
    """Accept only positive finite lifecycle windows."""

    if not isinstance(ttl, timedelta) or ttl <= timedelta(0) or not _valid_now(now):
        return False
    try:
        (now or _utc_now()) + ttl
    except OverflowError:
        return False
    return True


MAX_SESSION_TTL = timedelta(days=1)
MAX_INVITATION_TTL = timedelta(days=7)
MAX_RECOVERY_TTL = timedelta(hours=1)
RECOVERY_REQUEST_COOLDOWN = timedelta(minutes=1)


def _valid_now(now: object) -> bool:
    """Accept only timezone-aware timestamps at public lifecycle boundaries."""

    return now is None or (
        isinstance(now, datetime)
        and now.tzinfo is not None
        and now.utcoffset() is not None
    )


class AccountAuthAdapter:
    """In-process account lifecycle adapter over the server-owned identity store."""

    def __init__(
        self,
        identity_store: IdentityStore,
        credentials: Optional[Mapping[str, str]] = None,
        *,
        token_factory: Optional[TokenFactory] = None,
        node_tenant_ids: Optional[Mapping[str, str]] = None,
        recovery_delivery: Optional[RecoveryDelivery] = None,
        clock: Optional[Clock] = None,
    ) -> None:
        self.identity_store = identity_store
        self._lock = RLock()
        credential_values = credentials or {}
        self._credentials: Dict[str, str] = {
            user_id: _hash_secret(secret) for user_id, secret in credential_values.items()
        }
        self._token_factory = token_factory or _default_token_factory
        self._node_tenant_ids = dict(node_tenant_ids or {})
        self._recovery_delivery = recovery_delivery
        self._clock = clock or _utc_now
        self._recovery_last_requested_at: Dict[str, datetime] = {}
        self.invitations: Dict[str, Invitation] = {}
        self.recovery_requests: Dict[str, RecoveryRequest] = {}
        self.audit_log: list[AuditEvent] = []

    def _audit(
        self,
        action: str,
        outcome: str,
        *,
        user_id: Optional[str] = None,
        actor_id: Optional[str] = None,
        tenant_id: Optional[str] = None,
    ) -> None:
        self.audit_log.append(AuditEvent(action, outcome, user_id, actor_id, tenant_id))

    def _audit_safely(self, action: str, outcome: str, **kwargs) -> None:
        """Keep failure reporting from masking the original safe error path."""

        try:
            self._audit(action, outcome, **kwargs)
        except Exception:
            return

    def _new_token(self) -> str:
        """Return a unique opaque token without retaining its raw value."""

        for _ in range(10):
            token = self._token_factory()
            token_hash = _hash_value(token)
            if (
                token
                and token_hash not in self.identity_store.sessions
                and token_hash not in self.invitations
                and token_hash not in self.recovery_requests
            ):
                return token
        raise RuntimeError("synthetic token factory did not produce a unique token")

    def _user_for_subject(self, subject: str) -> Optional[User]:
        return next((user for user in self.identity_store.users.values() if user.subject == subject), None)

    @_synchronized
    def authenticate(
        self,
        subject: str,
        secret: str,
        actor_id: str,
        tenant_id: str,
        *,
        ttl: timedelta = timedelta(hours=1),
        now: Optional[datetime] = None,
    ) -> str:
        """Authenticate synthetic credentials and issue a server-owned session."""

        if not _valid_now(now):
            self._audit_safely("authenticate", "denied")
            raise InvalidCredentials()
        current = self._clock()
        if not _valid_ttl(ttl, current) or ttl > MAX_SESSION_TTL:
            self._audit_safely("authenticate", "denied")
            raise InvalidCredentials()
        if not all(isinstance(value, str) for value in (subject, secret, actor_id, tenant_id)):
            self._secret_matches_dummy(secret)
            self._audit_safely("authenticate", "denied")
            raise InvalidCredentials()
        user = self._user_for_subject(subject)
        stored_hash = self._credentials.get(user.id, _DUMMY_SECRET_HASH) if user is not None else _DUMMY_SECRET_HASH
        secret_matches = _secret_matches(stored_hash, secret)
        actor = self.identity_store.actors.get(actor_id)
        scoped_actor = actor is not None and actor.user_id == (user.id if user else None)
        scoped_actor = scoped_actor and actor.tenant_id == tenant_id
        if not secret_matches or not scoped_actor:
            self._audit_safely("authenticate", "denied")
            raise InvalidCredentials()

        previous_sessions = dict(self.identity_store.sessions)
        previous_session_revocations = {
            session.id: session.revoked_at for session in previous_sessions.values()
        }
        try:
            token = self.identity_store.issue_session(
                user.id,
                actor_id,
                tenant_id,
                ttl=ttl,
                now=current,
                token=self._new_token(),
            )
            self._audit("authenticate", "approved", user_id=user.id, actor_id=actor_id, tenant_id=tenant_id)
        except Exception as error:
            self.identity_store.sessions.clear()
            self.identity_store.sessions.update(previous_sessions)
            for session in previous_sessions.values():
                session.revoked_at = previous_session_revocations[session.id]
            self._audit_safely("authenticate", "denied")
            raise InvalidCredentials() from error
        return token

    @staticmethod
    def _secret_matches_dummy(secret: object) -> bool:
        """Perform the same expensive comparison for malformed or unknown subjects."""

        candidate = secret if isinstance(secret, str) else "synthetic-invalid-input"
        return _secret_matches(_DUMMY_SECRET_HASH, candidate)

    def _resolve_inviter(
        self,
        inviter_session_token: str,
        *,
        now: Optional[datetime] = None,
    ) -> AuthContext:
        """Resolve inviter scope from a live server-owned session."""

        if not isinstance(inviter_session_token, str) or not inviter_session_token:
            raise InvalidSession()
        return self.identity_store.resolve_session(inviter_session_token, now=now)

    def _inviter_is_authorized(
        self,
        inviter: AuthContext,
        tenant_id: str,
        role: str,
        allowed_node_ids: FrozenSet[str],
    ) -> bool:
        actor = self.identity_store.actors.get(inviter.actor_id)
        membership = self.identity_store.memberships.get((inviter.actor_id, inviter.tenant_id))
        if (
            actor is None
            or membership is None
            or not membership.active
            or actor.tenant_id != inviter.tenant_id
            or inviter.tenant_id != tenant_id
            or actor.user_id != inviter.user_id
            or membership.role != inviter.role
            or membership.allowed_node_ids != inviter.allowed_node_ids
        ):
            return False
        if not self._nodes_belong_to_tenant(allowed_node_ids, tenant_id):
            return False
        if not allowed_node_ids.issubset(inviter.allowed_node_ids):
            return False
        if inviter.role == "tenant_admin":
            return role != "" and tenant_id == inviter.tenant_id
        return role != "tenant_admin" and allowed_node_ids.issubset(inviter.allowed_node_ids)

    def _nodes_belong_to_tenant(self, node_ids: FrozenSet[str], tenant_id: str) -> bool:
        """Require every requested node to resolve in the server-owned registry."""

        return bool(node_ids) and all(self._node_tenant_ids.get(node_id) == tenant_id for node_id in node_ids)

    @_synchronized
    def create_invitation(
        self,
        inviter_session_token: str,
        user_id: str,
        actor_id: str,
        tenant_id: str,
        role: str,
        allowed_node_ids: FrozenSet[str],
        *,
        ttl: timedelta = timedelta(hours=24),
        now: Optional[datetime] = None,
    ) -> str:
        """Create an invitation only within the inviter's authorized tenant scope."""

        if not _valid_now(now):
            self._audit_safely("invitation_created", "denied")
            raise Forbidden()
        current = self._clock()
        if not all(isinstance(value, str) for value in (user_id, actor_id, tenant_id, role)):
            self._audit_safely("invitation_created", "denied")
            raise Forbidden()
        if not isinstance(allowed_node_ids, (set, frozenset)):
            self._audit_safely("invitation_created", "denied")
            raise Forbidden()
        if not _valid_ttl(ttl, current) or ttl > MAX_INVITATION_TTL:
            self._audit_safely("invitation_created", "denied")
            raise Forbidden()
        allowed_node_ids = frozenset(allowed_node_ids)
        try:
            inviter = self._resolve_inviter(inviter_session_token, now=current)
        except (InvalidSession, Forbidden) as error:
            self._audit_safely("invitation_created", "denied")
            raise Forbidden() from error
        if not self._inviter_is_authorized(inviter, tenant_id, role, allowed_node_ids):
            self._audit_safely("invitation_created", "denied")
            raise Forbidden()
        user = self.identity_store.users.get(user_id)
        actor = self.identity_store.actors.get(actor_id)
        existing_membership = self.identity_store.memberships.get((actor_id, tenant_id))
        if (
            user is None
            or actor is None
            or actor.user_id != user_id
            or actor.tenant_id != tenant_id
            or existing_membership is not None and existing_membership.active
            or not role
        ):
            self._audit_safely("invitation_created", "denied", tenant_id=tenant_id)
            raise Forbidden()
        issued_at = current
        previous_invitations = dict(self.invitations)
        try:
            token = self._new_token()
            token_hash = _hash_value(token)
            self.invitations[token_hash] = Invitation(
                token_hash=token_hash,
                user_id=user_id,
                actor_id=actor_id,
                tenant_id=tenant_id,
                role=role,
                allowed_node_ids=frozenset(allowed_node_ids),
                expires_at=issued_at + ttl,
                invited_by_actor_id=inviter.actor_id,
            )
            self._audit("invitation_created", "approved", user_id=user_id, actor_id=actor_id, tenant_id=tenant_id)
        except Exception as error:
            self.invitations.clear()
            self.invitations.update(previous_invitations)
            self._audit_safely("invitation_created", "denied", tenant_id=tenant_id)
            raise Forbidden() from error
        return token

    @_synchronized
    def accept_invitation(
        self,
        token: str,
        user_id: str,
        actor_id: str,
        tenant_id: str,
        *,
        now: Optional[datetime] = None,
    ) -> str:
        """Accept a one-time invitation and issue a scoped session."""

        if not _valid_now(now):
            self._audit_safely("invitation_accepted", "denied")
            raise InvalidInvitation()
        if not all(isinstance(value, str) for value in (token, user_id, actor_id, tenant_id)):
            self._audit_safely("invitation_accepted", "denied")
            raise InvalidInvitation()
        current = self._clock()
        invitation = self.invitations.get(_maybe_hash_value(token))
        actor = self.identity_store.actors.get(actor_id)
        user = self.identity_store.users.get(user_id)
        existing_membership = self.identity_store.memberships.get((actor_id, tenant_id))
        if (
            invitation is None
            or invitation.revoked_at is not None
            or invitation.accepted_at is not None
            or invitation.expires_at <= current
            or invitation.user_id != user_id
            or invitation.actor_id != actor_id
            or invitation.tenant_id != tenant_id
            or actor is None
            or user is None
            or actor.user_id != user_id
            or actor.tenant_id != tenant_id
            or existing_membership is not None and existing_membership.active
        ):
            self._audit_safely("invitation_accepted", "denied")
            raise InvalidInvitation()

        membership_key = (actor_id, tenant_id)
        previous_membership = self.identity_store.memberships.get(membership_key)
        sessions_to_revoke = [
            session
            for session in self.identity_store.sessions.values()
            if session.actor_id == actor_id and session.tenant_id == tenant_id and session.revoked_at is None
        ]
        previous_revocations = {session.id: session.revoked_at for session in sessions_to_revoke}
        previous_sessions = dict(self.identity_store.sessions)
        previous_accepted_at = invitation.accepted_at
        candidate_membership = Membership(
            actor_id,
            tenant_id,
            invitation.role,
            active=True,
            tenant_node_ids=invitation.allowed_node_ids,
            allowed_node_ids=invitation.allowed_node_ids,
        )
        self.identity_store.memberships[membership_key] = candidate_membership
        for session in sessions_to_revoke:
            session.revoked_at = current
        try:
            session_token = self.identity_store.issue_session(
                user_id,
                actor_id,
                tenant_id,
                now=current,
                token=self._new_token(),
            )
            invitation.accepted_at = current
            self._audit("invitation_accepted", "approved", user_id=user_id, actor_id=actor_id, tenant_id=tenant_id)
        except Exception as error:
            if previous_membership is None:
                self.identity_store.memberships.pop(membership_key, None)
            else:
                self.identity_store.memberships[membership_key] = previous_membership
            self.identity_store.sessions.clear()
            self.identity_store.sessions.update(previous_sessions)
            for session in sessions_to_revoke:
                session.revoked_at = previous_revocations[session.id]
            invitation.accepted_at = previous_accepted_at
            self._audit_safely("invitation_accepted", "denied")
            raise InvalidInvitation() from error
        return session_token

    @_synchronized
    def revoke_invitation(self, inviter_session_token: str, token: str, *, now: Optional[datetime] = None) -> None:
        """Revoke an invitation without revealing unknown-token state."""

        if not _valid_now(now):
            self._audit_safely("invitation_revoked", "denied")
            raise Forbidden()
        current = self._clock()
        try:
            inviter = self._resolve_inviter(inviter_session_token, now=current)
        except (InvalidSession, Forbidden) as error:
            self._audit_safely("invitation_revoked", "denied")
            raise Forbidden() from error
        invitation = self.invitations.get(_maybe_hash_value(token))
        if invitation is None or invitation.tenant_id != inviter.tenant_id:
            self._inviter_is_authorized(
                inviter,
                inviter.tenant_id,
                inviter.role,
                inviter.allowed_node_ids,
            )
            self._audit_safely("invitation_revoked", "ignored")
            return
        if not self._inviter_is_authorized(
            inviter,
            invitation.tenant_id,
            invitation.role,
            invitation.allowed_node_ids,
        ):
            self._audit_safely("invitation_revoked", "ignored")
            return
        previous_revocation = invitation.revoked_at
        try:
            invitation.revoked_at = current
            self._audit(
                "invitation_revoked",
                "approved",
                user_id=invitation.user_id,
                actor_id=invitation.actor_id,
                tenant_id=invitation.tenant_id,
            )
        except Exception as error:
            invitation.revoked_at = previous_revocation
            self._audit_safely("invitation_revoked", "denied")
            raise Forbidden() from error

    @_synchronized
    def request_recovery(
        self,
        subject: str,
        *,
        ttl: timedelta = timedelta(minutes=30),
        now: Optional[datetime] = None,
    ) -> None:
        """Return the same-shaped synthetic response for known and unknown subjects."""

        if not _valid_now(now):
            raise InvalidRecovery()
        current = self._clock()
        if not _valid_ttl(ttl, current) or ttl > MAX_RECOVERY_TTL:
            raise InvalidRecovery()
        if not isinstance(subject, str) or not subject.strip():
            raise InvalidRecovery()
        subject = subject.strip()
        if self._recovery_delivery is None:
            raise InvalidRecovery()
        subject_key = _hash_value(subject)
        last_requested_at = self._recovery_last_requested_at.get(subject_key)
        if last_requested_at is not None and current < last_requested_at + RECOVERY_REQUEST_COOLDOWN:
            self._audit_safely("recovery_requested", "throttled")
            return None
        previous_requests = dict(self.recovery_requests)
        previous_recovery_state = {
            item.token_hash: (item.used_at, item.revoked_at)
            for item in self.recovery_requests.values()
        }
        previous_last_requested_at = self._recovery_last_requested_at.get(subject_key)
        audit_start = len(self.audit_log)
        try:
            token = self._new_token()
            user = self._user_for_subject(subject)
            request_hash = _hash_value(token)
            if user is not None:
                issued_at = current
                for other in self.recovery_requests.values():
                    if other.user_id == user.id and other.used_at is None and other.revoked_at is None:
                        other.revoked_at = current
                self.recovery_requests[request_hash] = RecoveryRequest(
                    token_hash=request_hash,
                    user_id=user.id,
                    expires_at=issued_at + ttl,
                )
                self._audit("recovery_requested", "accepted", user_id=user.id)
                delivery_subject = user.subject
            else:
                self._audit("recovery_requested", "accepted")
                delivery_subject = "synthetic:recovery-discarded"
            self._recovery_last_requested_at[subject_key] = current
            self._recovery_delivery(delivery_subject, token)
        except Exception as error:
            self.recovery_requests.clear()
            self.recovery_requests.update(previous_requests)
            for item in self.recovery_requests.values():
                item.used_at, item.revoked_at = previous_recovery_state[item.token_hash]
            if previous_last_requested_at is None:
                self._recovery_last_requested_at.pop(subject_key, None)
            else:
                self._recovery_last_requested_at[subject_key] = previous_last_requested_at
            del self.audit_log[audit_start:]
            self._audit_safely("recovery_requested", "denied")
            raise InvalidRecovery() from error
        return None

    @_synchronized
    def revoke_recovery(self, token: str, *, now: Optional[datetime] = None) -> None:
        """Revoke a recovery token as a no-op for unknown tokens."""

        if not _valid_now(now):
            raise InvalidRecovery()
        request = self.recovery_requests.get(_maybe_hash_value(token))
        if request is not None:
            previous_revocation = request.revoked_at
            try:
                request.revoked_at = self._clock()
                self._audit("recovery_revoked", "approved", user_id=request.user_id)
            except Exception as error:
                request.revoked_at = previous_revocation
                self._audit_safely("recovery_revoked", "denied", user_id=request.user_id)
                raise InvalidRecovery() from error

    @_synchronized
    def complete_recovery(self, token: str, new_secret: str, *, now: Optional[datetime] = None) -> None:
        """Consume a valid recovery token, rotate credentials, and revoke sessions."""

        if not _valid_now(now):
            raise InvalidRecovery()
        current = self._clock()
        request = self.recovery_requests.get(_maybe_hash_value(token))
        user = self.identity_store.users.get(request.user_id) if request is not None else None
        if (
            request is None
            or request.revoked_at is not None
            or request.used_at is not None
            or request.expires_at <= current
            or user is None
            or not isinstance(new_secret, str)
            or not new_secret
        ):
            self._audit_safely("recovery_completed", "denied")
            raise InvalidRecovery()

        previous_credential = self._credentials.get(user.id)
        if previous_credential is None:
            self._audit_safely("recovery_completed", "denied")
            raise InvalidRecovery()
        previous_sessions = dict(self.identity_store.sessions)
        previous_session_revocations = {
            session.id: session.revoked_at for session in previous_sessions.values()
        }
        previous_recovery_state = {
            item.token_hash: (item.used_at, item.revoked_at)
            for item in self.recovery_requests.values()
        }
        audit_start = len(self.audit_log)
        try:
            self._credentials[user.id] = _hash_secret(new_secret)
            for session in self.identity_store.sessions.values():
                if session.user_id == user.id and session.revoked_at is None:
                    session.revoked_at = current
            request.used_at = current
            for other in self.recovery_requests.values():
                if other.user_id == user.id and other is not request and other.used_at is None:
                    other.revoked_at = current
            self._audit("recovery_completed", "approved", user_id=user.id)
        except Exception as error:
            self._credentials[user.id] = previous_credential
            self.identity_store.sessions.clear()
            self.identity_store.sessions.update(previous_sessions)
            for session in previous_sessions.values():
                session.revoked_at = previous_session_revocations[session.id]
            for item in self.recovery_requests.values():
                item.used_at, item.revoked_at = previous_recovery_state[item.token_hash]
            del self.audit_log[audit_start:]
            self._audit_safely("recovery_completed", "denied")
            raise InvalidRecovery() from error

    @_synchronized
    def rotate_session(self, token: str, *, now: Optional[datetime] = None) -> str:
        """Rotate a live session while preserving its server-derived scope."""

        if not isinstance(token, str) or not token:
            raise InvalidSession()
        if not _valid_now(now):
            raise InvalidSession()
        # `now` remains a validation-only compatibility parameter. Expiry must
        # use server-owned time so callers cannot rotate an actually expired
        # session by supplying an earlier timestamp.
        current = self._clock()
        session = self.identity_store.sessions.get(_maybe_hash_value(token))
        context = self.identity_store.resolve_session(token, now=current)
        if session is None:
            raise InvalidSession()
        remaining = session.expires_at - current
        if remaining <= timedelta(0) or remaining > MAX_SESSION_TTL:
            raise InvalidSession()
        previous_revocation = session.revoked_at
        previous_sessions = dict(self.identity_store.sessions)
        previous_session_revocations = {
            item.id: item.revoked_at for item in previous_sessions.values()
        }
        new_token = None
        try:
            new_token = self.identity_store.issue_session(
                context.user_id,
                context.actor_id,
                context.tenant_id,
                ttl=remaining,
                now=current,
                token=self._new_token(),
            )
            self.identity_store.revoke_session(token, now=current)
            self._audit(
                "session_rotated",
                "approved",
                user_id=context.user_id,
                actor_id=context.actor_id,
                tenant_id=context.tenant_id,
            )
        except Exception as error:
            self.identity_store.sessions.clear()
            self.identity_store.sessions.update(previous_sessions)
            for item in previous_sessions.values():
                item.revoked_at = previous_session_revocations[item.id]
            session.revoked_at = previous_revocation
            self._audit_safely(
                "session_rotated",
                "denied",
                user_id=context.user_id,
                actor_id=context.actor_id,
                tenant_id=context.tenant_id,
            )
            raise InvalidSession() from error
        return new_token


def synthetic_account_auth(
    *,
    token_factory: Optional[TokenFactory] = None,
    recovery_delivery: Optional[RecoveryDelivery] = None,
    clock: Optional[Clock] = None,
) -> AccountAuthAdapter:
    """Build the deterministic synthetic account fixture used by focused tests."""

    store = synthetic_identity_store()
    credentials = {
        "u_methodist_admin": "synthetic-methodist-secret",
        "u_pentecostal_lead": "synthetic-pentecostal-secret",
        "u_association_admin": "synthetic-association-secret",
    }
    node_tenant_ids = {
        "n_m_society": "t_methodist",
        "n_m_circuit": "t_methodist",
        "n_p_branch_a": "t_pentecostal",
        "n_p_branch_b": "t_pentecostal",
        "n_c_chapter": "t_association",
    }
    return AccountAuthAdapter(
        store,
        credentials,
        token_factory=token_factory,
        node_tenant_ids=node_tenant_ids,
        recovery_delivery=recovery_delivery,
        clock=clock,
    )
