from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
import unittest

from api.app.account_auth import (
    AccountAuthAdapter,
    InvalidCredentials,
    InvalidInvitation,
    InvalidRecovery,
    synthetic_account_auth,
)
from api.app.auth_context import AuthError, Forbidden, InvalidSession, Membership


class SyntheticTokens:
    def __init__(self) -> None:
        self._next = 0

    def __call__(self) -> str:
        self._next += 1
        return f"synthetic-token-{self._next}"


class AccountAuthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.tokens = SyntheticTokens()
        self.recovery_tokens = []
        self.recovery_subjects = []

        def delivery(subject, token):
            self.recovery_subjects.append(subject)
            self.recovery_tokens.append(token)

        self.adapter = synthetic_account_auth(
            token_factory=self.tokens,
            recovery_delivery=delivery,
            clock=lambda: self.clock,
        )

    def authenticate_methodist(self) -> str:
        return self.adapter.authenticate(
            "synthetic:methodist-admin",
            "synthetic-methodist-secret",
            "a_m_admin",
            "t_methodist",
            now=self.clock,
        )

    def make_pentecostal_branch_admin(self) -> None:
        self.adapter.identity_store.memberships[("a_p_branch_a", "t_pentecostal")] = Membership(
            "a_p_branch_a",
            "t_pentecostal",
            "tenant_admin",
            active=True,
            tenant_node_ids=frozenset({"n_p_branch_a", "n_p_branch_b"}),
            allowed_node_ids=frozenset({"n_p_branch_a", "n_p_branch_b"}),
        )

    def test_authentication_issues_server_scoped_session(self):
        token = self.authenticate_methodist()

        context = self.adapter.identity_store.resolve_session(token, now=self.clock)

        self.assertEqual(context.user_id, "u_methodist_admin")
        self.assertEqual(context.actor_id, "a_m_admin")
        self.assertEqual(context.tenant_id, "t_methodist")

    def test_unknown_wrong_and_cross_tenant_credentials_are_indistinguishable(self):
        attempts = (
            ("synthetic:unknown", "synthetic-methodist-secret", "a_m_admin", "t_methodist"),
            ("synthetic:methodist-admin", "wrong-secret", "a_m_admin", "t_methodist"),
            ("synthetic:methodist-admin", "synthetic-methodist-secret", "a_m_admin", "t_pentecostal"),
        )

        errors = []
        for attempt in attempts:
            with self.assertRaises(InvalidCredentials) as error:
                self.adapter.authenticate(*attempt, now=self.clock)
            errors.append(error.exception)

        self.assertEqual({type(error) for error in errors}, {InvalidCredentials})
        self.assertEqual({error.error_code for error in errors}, {"invalid_credentials"})

    def test_denied_authentication_preserves_generic_error_when_audit_fails(self):
        original_audit = self.adapter._audit

        def failing_audit(action, outcome, **kwargs):
            if action == "authenticate" and outcome == "denied":
                raise RuntimeError("synthetic audit failure")
            return original_audit(action, outcome, **kwargs)

        self.adapter._audit = failing_audit
        with self.assertRaises(InvalidCredentials):
            self.adapter.authenticate(
                "synthetic:methodist-admin",
                "wrong-secret",
                "a_m_admin",
                "t_methodist",
                now=self.clock,
            )
        self.adapter._audit = original_audit

    def test_tenant_admin_can_invite_inactive_existing_actor_and_acceptance_issues_session(self):
        self.make_pentecostal_branch_admin()
        self.adapter.identity_store.memberships[("a_p_branch_b", "t_pentecostal")] = Membership(
            "a_p_branch_b",
            "t_pentecostal",
            "branch_lead",
            active=False,
            tenant_node_ids=frozenset({"n_p_branch_a", "n_p_branch_b"}),
            allowed_node_ids=frozenset({"n_p_branch_b"}),
        )
        inviter_token = self.adapter.authenticate(
            "synthetic:pentecostal-lead",
            "synthetic-pentecostal-secret",
            "a_p_branch_a",
            "t_pentecostal",
            now=self.clock,
        )
        invitation = self.adapter.create_invitation(
            inviter_token,
            "u_pentecostal_lead",
            "a_p_branch_b",
            "t_pentecostal",
            "branch_lead",
            frozenset({"n_p_branch_b"}),
            now=self.clock,
        )
        session = self.adapter.accept_invitation(
            invitation,
            "u_pentecostal_lead",
            "a_p_branch_b",
            "t_pentecostal",
            now=self.clock + timedelta(minutes=1),
        )

        context = self.adapter.identity_store.resolve_session(session, now=self.clock + timedelta(minutes=1))
        self.assertEqual(context.actor_id, "a_p_branch_b")
        self.assertEqual(context.allowed_node_ids, frozenset({"n_p_branch_b"}))

    def test_non_admin_cannot_invite_outside_node_or_tenant_scope(self):
        inviter_token = self.adapter.authenticate(
            "synthetic:pentecostal-lead",
            "synthetic-pentecostal-secret",
            "a_p_branch_a",
            "t_pentecostal",
            now=self.clock,
        )
        with self.assertRaises(Forbidden):
            self.adapter.create_invitation(
                inviter_token,
                "u_pentecostal_lead",
                "a_p_branch_b",
                "t_pentecostal",
                "branch_lead",
                frozenset({"n_p_branch_b"}),
                now=self.clock,
            )

    def test_partial_tenant_admin_scope_cannot_invite_outside_delegated_nodes(self):
        self.adapter.identity_store.memberships[("a_p_branch_a", "t_pentecostal")] = Membership(
            "a_p_branch_a",
            "t_pentecostal",
            "tenant_admin",
            active=True,
            tenant_node_ids=frozenset({"n_p_branch_a", "n_p_branch_b"}),
            allowed_node_ids=frozenset({"n_p_branch_a"}),
        )
        inviter_token = self.adapter.authenticate(
            "synthetic:pentecostal-lead",
            "synthetic-pentecostal-secret",
            "a_p_branch_a",
            "t_pentecostal",
            now=self.clock,
        )
        with self.assertRaises(Forbidden):
            self.adapter.create_invitation(
                inviter_token,
                "u_pentecostal_lead",
                "a_p_branch_b",
                "t_pentecostal",
                "branch_lead",
                frozenset({"n_p_branch_b"}),
                now=self.clock,
            )
        with self.assertRaises(Forbidden):
            self.adapter.create_invitation(
                inviter_token,
                "u_methodist_admin",
                "a_m_admin",
                "t_methodist",
                "branch_lead",
                frozenset(),
                now=self.clock,
            )

    def test_invitation_misuse_expiry_revocation_and_replay_are_generic(self):
        self.make_pentecostal_branch_admin()
        self.adapter.identity_store.memberships[("a_p_branch_b", "t_pentecostal")] = Membership(
            "a_p_branch_b",
            "t_pentecostal",
            "branch_lead",
            active=False,
            tenant_node_ids=frozenset({"n_p_branch_a", "n_p_branch_b"}),
            allowed_node_ids=frozenset({"n_p_branch_b"}),
        )
        inviter_token = self.adapter.authenticate(
            "synthetic:pentecostal-lead",
            "synthetic-pentecostal-secret",
            "a_p_branch_a",
            "t_pentecostal",
            now=self.clock,
        )
        invitation = self.adapter.create_invitation(
            inviter_token,
            "u_pentecostal_lead",
            "a_p_branch_b",
            "t_pentecostal",
            "branch_lead",
            frozenset({"n_p_branch_b"}),
            ttl=timedelta(minutes=1),
            now=self.clock,
        )

        with self.assertRaises(InvalidInvitation) as error:
            self.adapter.accept_invitation(
                invitation, "u_methodist_admin", "a_m_admin", "t_methodist", now=self.clock
            )
        self.assertEqual(error.exception.error_code, "invalid_invitation")

        self.clock += timedelta(minutes=2)
        with self.assertRaises(InvalidInvitation) as error:
            self.adapter.accept_invitation(
                invitation,
                "u_pentecostal_lead",
                "a_p_branch_b",
                "t_pentecostal",
                now=self.clock,
            )
        self.assertEqual(error.exception.error_code, "invalid_invitation")
        self.clock -= timedelta(minutes=2)

        self.adapter.revoke_invitation(inviter_token, invitation, now=self.clock)
        with self.assertRaises(InvalidInvitation):
            self.adapter.accept_invitation(
                invitation, "u_pentecostal_lead", "a_p_branch_b", "t_pentecostal", now=self.clock
            )

    def test_accepted_invitation_cannot_be_replayed(self):
        self.make_pentecostal_branch_admin()
        self.adapter.identity_store.memberships[("a_p_branch_b", "t_pentecostal")] = Membership(
            "a_p_branch_b",
            "t_pentecostal",
            "branch_lead",
            active=False,
            tenant_node_ids=frozenset({"n_p_branch_a", "n_p_branch_b"}),
            allowed_node_ids=frozenset({"n_p_branch_b"}),
        )
        inviter_token = self.adapter.authenticate(
            "synthetic:pentecostal-lead",
            "synthetic-pentecostal-secret",
            "a_p_branch_a",
            "t_pentecostal",
            now=self.clock,
        )
        invitation = self.adapter.create_invitation(
            inviter_token,
            "u_pentecostal_lead",
            "a_p_branch_b",
            "t_pentecostal",
            "branch_lead",
            frozenset({"n_p_branch_b"}),
            now=self.clock,
        )
        self.adapter.accept_invitation(
            invitation, "u_pentecostal_lead", "a_p_branch_b", "t_pentecostal", now=self.clock
        )

        with self.assertRaises(InvalidInvitation):
            self.adapter.accept_invitation(
                invitation, "u_pentecostal_lead", "a_p_branch_b", "t_pentecostal", now=self.clock
            )

    def test_invitation_acceptance_rolls_back_when_session_issue_fails(self):
        self.make_pentecostal_branch_admin()
        inactive_membership = Membership(
            "a_p_branch_b",
            "t_pentecostal",
            "branch_lead",
            active=False,
            tenant_node_ids=frozenset({"n_p_branch_a", "n_p_branch_b"}),
            allowed_node_ids=frozenset({"n_p_branch_b"}),
        )
        stale_session = self.adapter.authenticate(
            "synthetic:pentecostal-lead",
            "synthetic-pentecostal-secret",
            "a_p_branch_b",
            "t_pentecostal",
            now=self.clock,
        )
        self.adapter.identity_store.memberships[("a_p_branch_b", "t_pentecostal")] = inactive_membership
        inviter_token = self.adapter.authenticate(
            "synthetic:pentecostal-lead",
            "synthetic-pentecostal-secret",
            "a_p_branch_a",
            "t_pentecostal",
            now=self.clock,
        )
        invitation = self.adapter.create_invitation(
            inviter_token,
            "u_pentecostal_lead",
            "a_p_branch_b",
            "t_pentecostal",
            "branch_lead",
            frozenset({"n_p_branch_b"}),
            now=self.clock,
        )
        original_issue_session = self.adapter.identity_store.issue_session

        def failing_issue_session(*_args, **_kwargs):
            original_issue_session(*_args, **_kwargs)
            raise RuntimeError("synthetic session issuance failure")

        self.adapter.identity_store.issue_session = failing_issue_session

        with self.assertRaises(InvalidInvitation):
            self.adapter.accept_invitation(
                invitation, "u_pentecostal_lead", "a_p_branch_b", "t_pentecostal", now=self.clock
            )
        self.adapter.identity_store.issue_session = original_issue_session

        self.assertIsNone(self.adapter.invitations[next(iter(self.adapter.invitations))].accepted_at)
        self.assertEqual(self.adapter.identity_store.memberships[("a_p_branch_b", "t_pentecostal")], inactive_membership)
        self.assertEqual(len(self.adapter.identity_store.sessions), 2)
        self.assertTrue(all(item.revoked_at is None for item in self.adapter.identity_store.sessions.values()))
        self.assertIsInstance(stale_session, str)
        self.assertEqual(self.adapter.audit_log[-1].outcome, "denied")

    def test_invitation_reactivation_revokes_stale_sessions(self):
        self.make_pentecostal_branch_admin()
        old_session = self.adapter.authenticate(
            "synthetic:pentecostal-lead",
            "synthetic-pentecostal-secret",
            "a_p_branch_b",
            "t_pentecostal",
            now=self.clock,
        )
        self.adapter.identity_store.memberships[("a_p_branch_b", "t_pentecostal")] = Membership(
            "a_p_branch_b",
            "t_pentecostal",
            "branch_lead",
            active=False,
            tenant_node_ids=frozenset({"n_p_branch_a", "n_p_branch_b"}),
            allowed_node_ids=frozenset({"n_p_branch_b"}),
        )
        inviter_token = self.adapter.authenticate(
            "synthetic:pentecostal-lead",
            "synthetic-pentecostal-secret",
            "a_p_branch_a",
            "t_pentecostal",
            now=self.clock,
        )
        invitation = self.adapter.create_invitation(
            inviter_token,
            "u_pentecostal_lead",
            "a_p_branch_b",
            "t_pentecostal",
            "branch_lead",
            frozenset({"n_p_branch_b"}),
            now=self.clock,
        )

        self.adapter.accept_invitation(
            invitation, "u_pentecostal_lead", "a_p_branch_b", "t_pentecostal", now=self.clock
        )

        with self.assertRaises(InvalidSession):
            self.adapter.identity_store.resolve_session(old_session, now=self.clock)

    def test_one_time_lifecycle_operations_are_serialized(self):
        self.make_pentecostal_branch_admin()
        self.adapter.identity_store.memberships[("a_p_branch_b", "t_pentecostal")] = Membership(
            "a_p_branch_b",
            "t_pentecostal",
            "branch_lead",
            active=False,
            tenant_node_ids=frozenset({"n_p_branch_a", "n_p_branch_b"}),
            allowed_node_ids=frozenset({"n_p_branch_b"}),
        )
        inviter_token = self.adapter.authenticate(
            "synthetic:pentecostal-lead",
            "synthetic-pentecostal-secret",
            "a_p_branch_a",
            "t_pentecostal",
            now=self.clock,
        )
        invitation = self.adapter.create_invitation(
            inviter_token,
            "u_pentecostal_lead",
            "a_p_branch_b",
            "t_pentecostal",
            "branch_lead",
            frozenset({"n_p_branch_b"}),
            now=self.clock,
        )
        with ThreadPoolExecutor(max_workers=2) as pool:
            invitation_results = list(pool.map(
                lambda _index: self._accept_invitation_or_error(invitation),
                range(2),
            ))
        self.assertEqual(sum(result != "invalid_invitation" for result in invitation_results), 1)
        self.assertEqual(sum(result == "invalid_invitation" for result in invitation_results), 1)

        self.adapter.request_recovery("synthetic:methodist-admin", now=self.clock)
        recovery = self.recovery_tokens[-1]
        with ThreadPoolExecutor(max_workers=2) as pool:
            recovery_results = list(pool.map(
                lambda _index: self._complete_recovery_or_error(recovery),
                range(2),
            ))
        self.assertEqual(sum(result == "approved" for result in recovery_results), 1)
        self.assertEqual(sum(result == "invalid_recovery" for result in recovery_results), 1)

        token = self.adapter.authenticate(
            "synthetic:methodist-admin",
            "concurrent-secret",
            "a_m_admin",
            "t_methodist",
            now=self.clock,
        )
        with ThreadPoolExecutor(max_workers=2) as pool:
            rotation_results = list(pool.map(
                lambda _index: self._rotate_or_error(token),
                range(2),
            ))
        self.assertEqual(sum(result == "approved" for result in rotation_results), 1)
        self.assertEqual(sum(result == "invalid_session" for result in rotation_results), 1)

    def _complete_recovery_or_error(self, token: str) -> str:
        try:
            self.adapter.complete_recovery(token, "concurrent-secret", now=self.clock)
        except InvalidRecovery as error:
            return error.error_code
        return "approved"

    def _accept_invitation_or_error(self, token: str) -> str:
        try:
            return self.adapter.accept_invitation(
                token, "u_pentecostal_lead", "a_p_branch_b", "t_pentecostal", now=self.clock
            )
        except InvalidInvitation as error:
            return error.error_code

    def _rotate_or_error(self, token: str) -> str:
        try:
            self.adapter.rotate_session(token, now=self.clock)
        except InvalidSession as error:
            return error.error_code
        return "approved"

    def test_malformed_public_inputs_fail_with_generic_contract_errors(self):
        with self.assertRaises(InvalidCredentials):
            self.adapter.authenticate("synthetic:methodist-admin", "secret", [], "t_methodist", now=self.clock)
        with self.assertRaises(InvalidInvitation):
            self.adapter.accept_invitation(1, "u_pentecostal_lead", "a_p_branch_b", "t_pentecostal", now=self.clock)
        with self.assertRaises(Forbidden):
            self.adapter.revoke_invitation(1, "token", now=self.clock)
        with self.assertRaises(InvalidSession):
            self.adapter.rotate_session(1, now=self.clock)
        with self.assertRaises(InvalidCredentials):
            self.adapter.authenticate(
                "synthetic:methodist-admin",
                "synthetic-methodist-secret",
                "a_m_admin",
                "t_methodist",
                now=1,
            )
        with self.assertRaises(InvalidRecovery):
            self.adapter.request_recovery("synthetic:methodist-admin", now=1)
        with self.assertRaises(InvalidRecovery):
            self.adapter.revoke_recovery("token", now=1)
        with self.assertRaises(InvalidRecovery):
            self.adapter.complete_recovery("token", "secret", now=1)
        with self.assertRaises(InvalidInvitation):
            self.adapter.accept_invitation("token", "u_pentecostal_lead", "a_p_branch_b", "t_pentecostal", now=1)
        with self.assertRaises(Forbidden):
            self.adapter.revoke_invitation("token", "token", now=1)

    def test_recovery_delivery_failure_rolls_back_and_is_generic(self):
        def failing_delivery(_subject, _token):
            raise RuntimeError("provider-specific failure")

        adapter = synthetic_account_auth(
            token_factory=self.tokens,
            recovery_delivery=failing_delivery,
        )
        with self.assertRaises(InvalidRecovery):
            adapter.request_recovery("synthetic:methodist-admin", now=self.clock)
        self.assertEqual(adapter.recovery_requests, {})
        self.assertEqual(adapter.audit_log[-1].outcome, "denied")

    def test_recovery_completion_rolls_back_partial_mutation(self):
        old_session = self.authenticate_methodist()
        self.adapter.request_recovery("synthetic:methodist-admin", now=self.clock)
        recovery = self.recovery_tokens[-1]
        original_audit = self.adapter._audit

        def failing_audit(action, outcome, **kwargs):
            if action == "recovery_completed" and outcome == "approved":
                raise RuntimeError("synthetic audit failure")
            return original_audit(action, outcome, **kwargs)

        self.adapter._audit = failing_audit
        with self.assertRaises(InvalidRecovery):
            self.adapter.complete_recovery(recovery, "new-secret", now=self.clock)
        self.adapter._audit = original_audit
        self.assertIsNone(self.adapter.recovery_requests[next(iter(self.adapter.recovery_requests))].used_at)
        self.adapter.identity_store.resolve_session(old_session, now=self.clock)
        with self.assertRaises(InvalidCredentials):
            self.adapter.authenticate(
                "synthetic:methodist-admin",
                "new-secret",
                "a_m_admin",
                "t_methodist",
                now=self.clock,
            )

    def test_recovery_request_rolls_back_when_audit_fails(self):
        original_audit = self.adapter._audit

        def failing_audit(action, outcome, **kwargs):
            if action == "recovery_requested" and outcome == "accepted":
                raise RuntimeError("synthetic audit failure")
            return original_audit(action, outcome, **kwargs)

        self.adapter._audit = failing_audit
        with self.assertRaises(InvalidRecovery):
            self.adapter.request_recovery("synthetic:methodist-admin", now=self.clock)
        self.adapter._audit = original_audit
        self.assertEqual(self.adapter.recovery_requests, {})
        self.assertEqual(self.adapter.audit_log[-1].outcome, "denied")

    def test_lifecycle_timestamps_ignore_caller_clock(self):
        future = self.clock + timedelta(days=3650)
        token = self.adapter.authenticate(
            "synthetic:methodist-admin",
            "synthetic-methodist-secret",
            "a_m_admin",
            "t_methodist",
            now=future,
        )
        session = next(iter(self.adapter.identity_store.sessions.values()))
        self.assertEqual(session.expires_at, self.clock + timedelta(hours=1))
        self.assertIsNotNone(token)

        self.adapter.request_recovery("synthetic:methodist-admin", now=future)
        request = next(iter(self.adapter.recovery_requests.values()))
        self.assertEqual(request.expires_at, self.clock + timedelta(minutes=30))

    def test_recovery_request_is_throttled_and_latest_token_wins(self):
        self.adapter.request_recovery("synthetic:methodist-admin", now=self.clock)
        first = self.recovery_tokens[-1]

        self.adapter.request_recovery("synthetic:methodist-admin", now=self.clock)
        self.assertEqual(self.recovery_tokens, [first])
        self.assertEqual(len(self.adapter.recovery_requests), 1)

        self.clock += timedelta(minutes=1)
        self.adapter.request_recovery("synthetic:methodist-admin", now=self.clock)
        second = self.recovery_tokens[-1]
        self.assertNotEqual(first, second)
        self.assertEqual(len(self.adapter.recovery_requests), 2)
        self.assertTrue(any(item.revoked_at == self.clock for item in self.adapter.recovery_requests.values()))

        with self.assertRaises(InvalidRecovery):
            self.adapter.complete_recovery(first, "stale-secret", now=self.clock)
        self.adapter.complete_recovery(second, "rotated-secret", now=self.clock)

    def test_recovery_subject_normalization_is_consistent(self):
        self.adapter.request_recovery("  synthetic:methodist-admin  ", now=self.clock)

        self.assertEqual(self.recovery_subjects, ["synthetic:methodist-admin"])
        self.assertEqual(len(self.adapter.recovery_requests), 1)

    def test_invitation_denial_stays_generic_when_audit_fails(self):
        original_audit = self.adapter._audit

        def failing_audit(action, outcome, **kwargs):
            if action == "invitation_created" and outcome == "denied":
                raise RuntimeError("synthetic audit failure")
            return original_audit(action, outcome, **kwargs)

        self.adapter._audit = failing_audit
        with self.assertRaises(Forbidden):
            self.adapter.create_invitation(
                "unknown-session",
                "u_pentecostal_lead",
                "a_p_branch_a",
                "t_pentecostal",
                "member",
                frozenset({"n_p_branch_a"}),
                now=self.clock,
            )
        self.adapter._audit = original_audit

    def test_association_node_is_registered_for_invitation_scope(self):
        self.assertEqual(self.adapter._node_tenant_ids["n_c_chapter"], "t_association")

    def test_recovery_revocation_rolls_back_when_audit_fails(self):
        self.adapter.request_recovery("synthetic:methodist-admin", now=self.clock)
        recovery = self.recovery_tokens[-1]
        request = self.adapter.recovery_requests[next(iter(self.adapter.recovery_requests))]
        original_audit = self.adapter._audit

        def failing_audit(action, outcome, **kwargs):
            if action == "recovery_revoked" and outcome == "approved":
                raise RuntimeError("synthetic audit failure")
            return original_audit(action, outcome, **kwargs)

        self.adapter._audit = failing_audit
        with self.assertRaises(InvalidRecovery):
            self.adapter.revoke_recovery(recovery, now=self.clock)
        self.adapter._audit = original_audit
        self.assertIsNone(request.revoked_at)
        self.assertEqual(self.adapter.audit_log[-1].outcome, "denied")

    def test_invitation_revocation_does_not_disclose_token_scope(self):
        self.make_pentecostal_branch_admin()
        self.adapter.identity_store.memberships[("a_p_branch_b", "t_pentecostal")] = Membership(
            "a_p_branch_b",
            "t_pentecostal",
            "branch_lead",
            active=False,
            tenant_node_ids=frozenset({"n_p_branch_a", "n_p_branch_b"}),
            allowed_node_ids=frozenset({"n_p_branch_b"}),
        )
        self.adapter.identity_store.memberships[("a_p_branch_a", "t_pentecostal")] = Membership(
            "a_p_branch_a",
            "t_pentecostal",
            "tenant_admin",
            active=True,
            tenant_node_ids=frozenset({"n_p_branch_a", "n_p_branch_b"}),
            allowed_node_ids=frozenset({"n_p_branch_a", "n_p_branch_b"}),
        )
        pentecostal_admin = self.adapter.authenticate(
            "synthetic:pentecostal-lead",
            "synthetic-pentecostal-secret",
            "a_p_branch_a",
            "t_pentecostal",
            now=self.clock,
        )
        invitation = self.adapter.create_invitation(
            pentecostal_admin,
            "u_pentecostal_lead",
            "a_p_branch_b",
            "t_pentecostal",
            "branch_lead",
            frozenset({"n_p_branch_b"}),
            now=self.clock,
        )
        self.adapter.identity_store.memberships[("a_p_branch_a", "t_pentecostal")] = Membership(
            "a_p_branch_a",
            "t_pentecostal",
            "branch_lead",
            active=True,
            tenant_node_ids=frozenset({"n_p_branch_a", "n_p_branch_b"}),
            allowed_node_ids=frozenset({"n_p_branch_a"}),
        )
        scoped_token = self.adapter.authenticate(
            "synthetic:pentecostal-lead",
            "synthetic-pentecostal-secret",
            "a_p_branch_a",
            "t_pentecostal",
            now=self.clock,
        )

        self.assertIsNone(self.adapter.revoke_invitation(scoped_token, invitation, now=self.clock))
        self.assertIsNone(self.adapter.revoke_invitation(scoped_token, "unknown-token", now=self.clock))
        self.assertIsNone(self.adapter.invitations[next(iter(self.adapter.invitations))].revoked_at)

    def test_recovery_requires_delivery_and_valid_subject(self):
        without_delivery = synthetic_account_auth(token_factory=self.tokens)
        with self.assertRaises(InvalidRecovery):
            without_delivery.request_recovery("synthetic:methodist-admin", now=self.clock)
        self.assertEqual(without_delivery.recovery_requests, {})

        with self.assertRaises(InvalidRecovery):
            self.adapter.request_recovery(None, now=self.clock)
        with self.assertRaises(InvalidRecovery):
            self.adapter.request_recovery("   ", now=self.clock)
        self.assertEqual(len(self.recovery_tokens), 0)

    def test_account_auth_errors_use_the_existing_http_auth_error_contract(self):
        self.assertIsInstance(InvalidCredentials(), AuthError)
        self.assertIsInstance(InvalidInvitation(), AuthError)
        self.assertIsInstance(InvalidRecovery(), AuthError)
        self.assertEqual(
            (InvalidCredentials.status_code, InvalidCredentials.error_code),
            (401, "invalid_credentials"),
        )
        self.assertEqual(
            (InvalidInvitation.status_code, InvalidInvitation.error_code),
            (400, "invalid_invitation"),
        )
        self.assertEqual(
            (InvalidRecovery.status_code, InvalidRecovery.error_code),
            (400, "invalid_recovery"),
        )

    def test_session_rotation_failure_rolls_back_replacement(self):
        token = self.authenticate_methodist()
        original_revoke = self.adapter.identity_store.revoke_session

        def failing_revoke(*_args, **_kwargs):
            raise RuntimeError("synthetic revoke failure")

        self.adapter.identity_store.revoke_session = failing_revoke
        with self.assertRaises(InvalidSession):
            self.adapter.rotate_session(token, now=self.clock)
        self.adapter.identity_store.revoke_session = original_revoke
        self.assertEqual(len(self.adapter.identity_store.sessions), 1)
        self.assertIsNone(next(iter(self.adapter.identity_store.sessions.values())).revoked_at)

    def test_extreme_ttls_fail_without_overflow(self):
        with self.assertRaises(InvalidCredentials):
            self.adapter.authenticate(
                "synthetic:methodist-admin",
                "synthetic-methodist-secret",
                "a_m_admin",
                "t_methodist",
                ttl=timedelta.max,
                now=self.clock,
            )
        with self.assertRaises(InvalidRecovery):
            self.adapter.request_recovery(
                "synthetic:methodist-admin", ttl=timedelta.max, now=self.clock
            )
        with self.assertRaises(InvalidCredentials):
            self.adapter.authenticate(
                "synthetic:methodist-admin",
                "synthetic-methodist-secret",
                "a_m_admin",
                "t_methodist",
                ttl=timedelta(days=10),
                now=self.clock,
            )
        with self.assertRaises(InvalidRecovery):
            self.adapter.request_recovery(
                "synthetic:methodist-admin", ttl=timedelta(days=2), now=self.clock
            )

    def test_recovery_has_same_shaped_response_for_unknown_subject(self):
        known = self.adapter.request_recovery("synthetic:methodist-admin", now=self.clock)
        unknown = self.adapter.request_recovery("synthetic:not-an-account", now=self.clock)

        self.assertIsNone(known)
        self.assertIsNone(unknown)
        self.assertEqual(len(self.adapter.recovery_requests), 1)
        self.assertEqual(len(self.recovery_tokens), 2)
        self.assertEqual(
            self.recovery_subjects,
            ["synthetic:methodist-admin", "synthetic:recovery-discarded"],
        )

    def test_lifecycle_ttls_must_be_positive_timedeltas(self):
        with self.assertRaises(InvalidCredentials):
            self.adapter.authenticate(
                "synthetic:methodist-admin",
                "synthetic-methodist-secret",
                "a_m_admin",
                "t_methodist",
                ttl=timedelta(0),
                now=self.clock,
            )
        with self.assertRaises(InvalidRecovery):
            self.adapter.request_recovery("synthetic:methodist-admin", ttl=timedelta(seconds=-1), now=self.clock)

    def test_recovery_expiry_revocation_replay_and_session_revocation(self):
        old_session = self.authenticate_methodist()
        with self.assertRaises(InvalidRecovery):
            self.adapter.complete_recovery("unknown-token", "unknown-secret", now=self.clock)

        self.adapter.request_recovery(
            "synthetic:methodist-admin", ttl=timedelta(minutes=1), now=self.clock
        )
        recovery = self.recovery_tokens[-1]
        self.adapter.complete_recovery(recovery, "new-synthetic-secret", now=self.clock + timedelta(seconds=30))

        with self.assertRaises(InvalidSession):
            self.adapter.identity_store.resolve_session(old_session, now=self.clock + timedelta(seconds=30))
        with self.assertRaises(InvalidRecovery):
            self.adapter.complete_recovery(recovery, "another-secret", now=self.clock + timedelta(seconds=30))
        with self.assertRaises(InvalidCredentials):
            self.adapter.authenticate(
                "synthetic:methodist-admin", "synthetic-methodist-secret", "a_m_admin", "t_methodist", now=self.clock
            )
        self.adapter.authenticate(
            "synthetic:methodist-admin", "new-synthetic-secret", "a_m_admin", "t_methodist", now=self.clock
        )

        self.adapter.request_recovery("synthetic:methodist-admin", ttl=timedelta(minutes=1), now=self.clock)
        expired = self.recovery_tokens[-1]
        with self.assertRaises(InvalidRecovery):
            self.adapter.complete_recovery(expired, "expired-secret", now=self.clock + timedelta(minutes=2))
        self.adapter.request_recovery("synthetic:methodist-admin", now=self.clock)
        revoked = self.recovery_tokens[-1]
        self.adapter.revoke_recovery(revoked, now=self.clock)
        with self.assertRaises(InvalidRecovery):
            self.adapter.complete_recovery(revoked, "revoked-secret", now=self.clock)

    def test_forged_context_cannot_create_invitation_without_live_session(self):
        with self.assertRaises(Forbidden):
            self.adapter.create_invitation(
                "forged-session",
                "u_pentecostal_lead",
                "a_p_branch_a",
                "t_pentecostal",
                "branch_lead",
                frozenset({"n_p_branch_a"}),
                now=self.clock,
            )

    def test_tenant_admin_cannot_assign_foreign_node(self):
        inviter_token = self.adapter.authenticate(
            "synthetic:methodist-admin",
            "synthetic-methodist-secret",
            "a_m_admin",
            "t_methodist",
            now=self.clock,
        )
        with self.assertRaises(Forbidden):
            self.adapter.create_invitation(
                inviter_token,
                "u_pentecostal_lead",
                "a_p_branch_a",
                "t_methodist",
                "member",
                frozenset({"n_p_branch_a"}),
                now=self.clock,
            )

    def test_recovery_delivery_is_required_and_token_is_not_returned(self):
        self.adapter.request_recovery("synthetic:methodist-admin", now=self.clock)
        self.assertEqual(len(self.recovery_tokens), 1)
        self.assertNotIn(self.recovery_tokens[0], repr(self.adapter.audit_log))

    def test_second_recovery_token_is_revoked_after_first_completes(self):
        self.adapter.request_recovery("synthetic:methodist-admin", now=self.clock)
        first = self.recovery_tokens[-1]
        self.clock += timedelta(minutes=1)
        self.adapter.request_recovery("synthetic:methodist-admin", now=self.clock)
        second = self.recovery_tokens[-1]

        with self.assertRaises(InvalidRecovery):
            self.adapter.complete_recovery(first, "stale-secret", now=self.clock)
        self.adapter.complete_recovery(second, "rotated-secret", now=self.clock)

    def test_malformed_credentials_fail_as_generic_auth_errors(self):
        with self.assertRaises(InvalidCredentials):
            self.adapter.authenticate(
                "synthetic:methodist-admin", None, "a_m_admin", "t_methodist", now=self.clock
            )

    def test_session_rotation_revokes_old_token_and_preserves_scope(self):
        token = self.authenticate_methodist()

        rotated = self.adapter.rotate_session(token, now=self.clock + timedelta(minutes=1))

        with self.assertRaises(InvalidSession):
            self.adapter.identity_store.resolve_session(token, now=self.clock + timedelta(minutes=1))
        context = self.adapter.identity_store.resolve_session(rotated, now=self.clock + timedelta(minutes=1))
        self.assertEqual((context.actor_id, context.tenant_id), ("a_m_admin", "t_methodist"))

    def test_session_rotation_rolls_back_when_audit_fails(self):
        token = self.authenticate_methodist()
        original_audit = self.adapter._audit

        def failing_audit(action, outcome, **kwargs):
            if action == "session_rotated" and outcome == "approved":
                raise RuntimeError("synthetic audit failure")
            return original_audit(action, outcome, **kwargs)

        self.adapter._audit = failing_audit
        with self.assertRaises(InvalidSession):
            self.adapter.rotate_session(token, now=self.clock + timedelta(minutes=1))
        self.adapter._audit = original_audit
        self.adapter.identity_store.resolve_session(token, now=self.clock + timedelta(minutes=1))
        self.assertEqual(len(self.adapter.identity_store.sessions), 1)
        self.assertEqual(self.adapter.audit_log[-1].outcome, "denied")

    def test_session_rotation_rejects_backdated_clock_beyond_maximum(self):
        expired_clock = [self.clock]
        expired_adapter = synthetic_account_auth(
            token_factory=SyntheticTokens(),
            recovery_delivery=lambda _subject, _token: None,
            clock=lambda: expired_clock[0],
        )
        expired_token = expired_adapter.authenticate(
            "synthetic:methodist-admin",
            "synthetic-methodist-secret",
            "a_m_admin",
            "t_methodist",
            now=self.clock,
        )
        expired_clock[0] = self.clock + timedelta(hours=2)
        with self.assertRaises(InvalidSession):
            expired_adapter.rotate_session(expired_token, now=self.clock + timedelta(minutes=30))

    def test_recovery_completion_without_credential_is_generic(self):
        recovery_tokens = []
        adapter = synthetic_account_auth(
            recovery_delivery=lambda _subject, token: recovery_tokens.append(token),
            clock=lambda: self.clock,
        )
        adapter._credentials.clear()
        adapter.request_recovery("synthetic:methodist-admin", now=self.clock)

        with self.assertRaises(InvalidRecovery):
            adapter.complete_recovery(recovery_tokens[-1], "new-secret", now=self.clock)

        self.assertEqual(adapter.audit_log[-1].outcome, "denied")

    def test_audit_events_are_redacted(self):
        token = self.authenticate_methodist()

        rendered = repr(self.adapter.audit_log)
        self.assertNotIn(token, rendered)
        self.assertNotIn("synthetic-methodist-secret", rendered)


if __name__ == "__main__":
    unittest.main()
