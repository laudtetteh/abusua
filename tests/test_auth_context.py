from datetime import datetime, timedelta, timezone
import unittest

from api.app.auth_context import (
    Actor,
    Forbidden,
    InvalidSession,
    IdentityStore,
    Membership,
    User,
    bearer_token,
    require_role,
    resolve_context,
    synthetic_identity_store,
)


class AuthContextTests(unittest.TestCase):
    def test_known_actor_and_tenant_resolve(self):
        context = resolve_context("a_p_branch_a", "t_pentecostal")
        self.assertEqual(context.actor_id, "a_p_branch_a")
        self.assertEqual(context.tenant_id, "t_pentecostal")
        self.assertEqual(context.user_id, "u_pentecostal_lead")
        self.assertEqual(context.role, "branch_lead")

    def test_resolved_context_carries_server_owned_tenant_and_delegated_scope(self):
        context = resolve_context("a_m_admin", "t_methodist")
        self.assertEqual(context.tenant_node_ids, {"n_m_society", "n_m_circuit"})
        self.assertEqual(context.allowed_node_ids, {"n_m_society", "n_m_circuit"})

    def test_malformed_membership_scope_fails_closed_at_store_boundary(self):
        with self.assertRaises(ValueError):
            IdentityStore(
                memberships=[
                    Membership(
                        "a_m_admin", "t_methodist", "tenant_admin",
                        tenant_node_ids=frozenset({"n_p_branch_a"}),
                        allowed_node_ids=frozenset({"n_p_branch_a"}),
                    )
                ]
            )

    def test_unknown_tenant_fails_closed_at_store_boundary(self):
        with self.assertRaises(ValueError):
            IdentityStore(
                users=[User("u_unknown", "subject")],
                actors=[Actor("a_unknown", "u_unknown", "t_unknown", "Unknown")],
                memberships=[Membership("a_unknown", "t_unknown", "tenant_admin")],
            )

    def test_mismatched_actor_and_tenant_are_rejected(self):
        with self.assertRaises(ValueError):
            resolve_context("a_p_branch_a", "t_methodist")

    def test_session_derives_context_without_client_actor_or_tenant_headers(self):
        store = synthetic_identity_store()
        token = store.issue_session(
            "u_pentecostal_lead",
            "a_p_branch_a",
            "t_pentecostal",
            token="test-session",
        )
        context = store.resolve_session(token)
        self.assertEqual(context.actor_id, "a_p_branch_a")
        self.assertEqual(context.tenant_id, "t_pentecostal")

    def test_expired_session_is_indistinguishable_from_unknown_session(self):
        store = synthetic_identity_store()
        issued_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        token = store.issue_session(
            "u_methodist_admin",
            "a_m_admin",
            "t_methodist",
            now=issued_at,
            ttl=timedelta(minutes=1),
            token="expired-session",
        )
        with self.assertRaises(InvalidSession) as expired:
            store.resolve_session(token, now=issued_at + timedelta(minutes=2))
        with self.assertRaises(InvalidSession) as unknown:
            store.resolve_session("unknown-session", now=issued_at)
        self.assertEqual(type(expired.exception), type(unknown.exception))
        self.assertEqual(expired.exception.error_code, unknown.exception.error_code)

    def test_revoked_session_cannot_be_reused(self):
        store = synthetic_identity_store()
        token = store.issue_session(
            "u_methodist_admin", "a_m_admin", "t_methodist", token="revoked-session"
        )
        store.revoke_session(token)
        with self.assertRaises(InvalidSession):
            store.resolve_session(token)

    def test_inactive_membership_cannot_issue_a_session(self):
        store = synthetic_identity_store()
        membership = store.memberships[("a_m_admin", "t_methodist")]
        store.memberships[(membership.actor_id, membership.tenant_id)] = type(membership)(
            membership.actor_id,
            membership.tenant_id,
            membership.role,
            active=False,
        )
        with self.assertRaises(Forbidden) as error:
            store.issue_session("u_methodist_admin", "a_m_admin", "t_methodist")
        self.assertEqual(error.exception.error_code, "forbidden")

    def test_actor_cannot_issue_a_session_for_another_tenant(self):
        store = synthetic_identity_store()
        with self.assertRaises(Forbidden):
            store.issue_session(
                "u_pentecostal_lead",
                "a_p_branch_a",
                "t_methodist",
                token="cross-tenant-session",
            )

    def test_missing_store_tenant_fails_closed_for_issue_and_resolution(self):
        store = synthetic_identity_store()
        token = store.issue_session(
            "u_methodist_admin", "a_m_admin", "t_methodist", token="missing-tenant"
        )
        del store.tenants["t_methodist"]
        with self.assertRaises(Forbidden):
            store.issue_session(
                "u_methodist_admin", "a_m_admin", "t_methodist", token="missing-tenant-2"
            )
        with self.assertRaises(InvalidSession):
            store.resolve_session(token)

    def test_mutated_membership_identity_fails_closed_on_issue_and_resolution(self):
        store = synthetic_identity_store()
        token = store.issue_session(
            "u_pentecostal_lead", "a_p_branch_a", "t_pentecostal", token="mismatched-membership"
        )
        store.memberships[("a_p_branch_a", "t_pentecostal")] = Membership(
            "a_p_branch_b",
            "t_pentecostal",
            "tenant_admin",
            tenant_node_ids=frozenset({"n_p_branch_a", "n_p_branch_b"}),
            allowed_node_ids=frozenset({"n_p_branch_a", "n_p_branch_b"}),
        )
        with self.assertRaises(Forbidden):
            store.issue_session("u_pentecostal_lead", "a_p_branch_a", "t_pentecostal")
        with self.assertRaises(Forbidden):
            store.resolve_session(token)

    def test_removed_user_invalidates_existing_session(self):
        store = synthetic_identity_store()
        token = store.issue_session(
            "u_methodist_admin", "a_m_admin", "t_methodist", token="removed-user"
        )
        del store.users["u_methodist_admin"]
        with self.assertRaises(InvalidSession):
            store.resolve_session(token)

    def test_deactivated_membership_is_authenticated_but_forbidden(self):
        store = synthetic_identity_store()
        token = store.issue_session(
            "u_methodist_admin", "a_m_admin", "t_methodist", token="membership-disabled"
        )
        membership = store.memberships[("a_m_admin", "t_methodist")]
        store.memberships[(membership.actor_id, membership.tenant_id)] = type(membership)(
            membership.actor_id,
            membership.tenant_id,
            membership.role,
            active=False,
        )
        with self.assertRaises(Forbidden) as error:
            store.resolve_session(token)
        self.assertEqual(error.exception.status_code, 403)

    def test_bearer_parser_rejects_malformed_credentials(self):
        self.assertEqual(bearer_token("Bearer abc"), "abc")
        for value in (None, "Basic abc", "Bearer", "Bearer   "):
            with self.assertRaises(InvalidSession):
                bearer_token(value)

    def test_required_role_allows_matching_role_and_denies_other_roles(self):
        admin = resolve_context("a_m_admin", "t_methodist")
        lead = resolve_context("a_p_branch_a", "t_pentecostal")
        self.assertIs(require_role(admin, "tenant_admin"), admin)
        with self.assertRaises(Forbidden):
            require_role(lead, "tenant_admin")


if __name__ == "__main__":
    unittest.main()
