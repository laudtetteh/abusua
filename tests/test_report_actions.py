import unittest

from spike.report_actions import (
    Approval,
    AuditLog,
    AuditEvent,
    approve_export,
    approve_follow_up,
    create_follow_up,
    execute_people_export,
    plan_people_report,
)
from spike.tenant_core import Actor, synthetic_fixture


class ReportActionTests(unittest.TestCase):
    def setUp(self):
        self.repository, self.actors = synthetic_fixture()
        self.audit = AuditLog()

    def test_report_request_becomes_constrained_typed_plan(self):
        actor = self.actors["pentecostal_branch_a"]
        plan = plan_people_report("show people", actor)
        self.assertEqual(plan.resource, "people")
        self.assertEqual(plan.output_fields, ("id", "tenant_id", "name", "node_id"))
        self.assertEqual(plan.node_ids, ("n_p_branch_a",))

    def test_report_plan_scope_is_deeply_immutable(self):
        plan = plan_people_report("show people", self.actors["pentecostal_branch_a"])
        with self.assertRaises(AttributeError):
            plan.node_ids.append("n_p_branch_b")
        with self.assertRaises(TypeError):
            plan.node_ids[0] = "n_p_branch_b"

    def test_directly_constructed_report_plan_normalizes_mutable_collections(self):
        actor = self.actors["pentecostal_branch_a"]
        plan = plan_people_report("show people", actor)
        constructed = plan.__class__(
            plan.plan_id,
            plan.tenant_id,
            plan.actor_id,
            list(plan.node_ids),
            plan.resource,
            list(plan.output_fields),
            plan.plan_hash,
        )
        with self.assertRaises(AttributeError):
            constructed.node_ids.append("n_p_branch_b")

    def test_unsupported_resource_is_rejected(self):
        with self.assertRaises(ValueError):
            plan_people_report("run arbitrary sql", self.actors["methodist_admin"])

    def test_report_cannot_expand_scope(self):
        actor = self.actors["pentecostal_branch_a"]
        with self.assertRaises(PermissionError):
            plan_people_report("show people", actor, ["n_p_branch_a", "n_p_branch_b"])

    def test_explicit_empty_report_scope_is_rejected(self):
        actor = self.actors["methodist_admin"]
        with self.assertRaises(ValueError):
            plan_people_report("show people", actor, [])

    def test_duplicate_report_nodes_are_rejected(self):
        actor = self.actors["methodist_admin"]
        with self.assertRaises(ValueError):
            plan_people_report("show people", actor, ["n_m_society", "n_m_society"])

    def test_export_requires_approval_bound_to_plan_hash(self):
        actor = self.actors["methodist_admin"]
        plan = plan_people_report("show members", actor, ["n_m_society", "n_m_circuit"])
        approval = approve_export(plan, actor, self.repository)
        rows = execute_people_export(plan, approval, actor, self.repository, self.audit, "corr-1")
        self.assertEqual({row["tenant_id"] for row in rows}, {"t_methodist"})
        self.assertEqual(self.audit.events[-1].outcome, "approved")

        altered = plan.__class__(plan.plan_id, plan.tenant_id, plan.actor_id, [], plan.resource, plan.output_fields, plan.plan_hash + "changed")
        with self.assertRaises(PermissionError):
            execute_people_export(altered, approval, actor, self.repository, self.audit, "corr-2")
        self.assertEqual(self.audit.events[-1].outcome, "denied")

    def test_directly_constructed_approval_cannot_authorize_export(self):
        actor = self.actors["methodist_admin"]
        plan = plan_people_report("show people", actor, ["n_m_society"])
        forged = Approval(plan.plan_id, plan.plan_hash, actor.id, "export")
        with self.assertRaises(PermissionError):
            execute_people_export(plan, forged, actor, self.repository, self.audit, "corr-forged")
        self.assertEqual(self.audit.events[-1].outcome, "denied")

    def test_approval_issuance_is_idempotent_for_a_reviewed_plan(self):
        actor = self.actors["methodist_admin"]
        plan = plan_people_report("show people", actor, ["n_m_society"])
        self.assertIs(
            approve_export(plan, actor, self.repository),
            approve_export(plan, actor, self.repository),
        )

    def test_replaying_an_approval_is_rejected_and_audited(self):
        actor = self.actors["methodist_admin"]
        plan = plan_people_report("show people", actor, ["n_m_society"])
        approval = approve_export(plan, actor, self.repository)
        execute_people_export(plan, approval, actor, self.repository, self.audit, "corr-first")
        with self.assertRaises(PermissionError):
            execute_people_export(plan, approval, actor, self.repository, self.audit, "corr-replay")
        self.assertEqual(self.audit.events[-1].outcome, "denied")
        self.assertEqual([event.correlation_id for event in self.audit.events], ["corr-first", "corr-replay"])

    def test_changed_principal_cannot_reuse_an_approval(self):
        actor = self.actors["methodist_admin"]
        plan = plan_people_report("show people", actor, ["n_m_society"])
        approval = approve_export(plan, actor, self.repository)
        with self.assertRaises(PermissionError):
            execute_people_export(
                plan,
                approval,
                self.actors["association_admin"],
                self.repository,
                self.audit,
                "corr-principal-change",
            )
        self.assertEqual(self.audit.events[-1].outcome, "denied")

    def test_same_tenant_different_executor_cannot_use_approval(self):
        actor = self.actors["methodist_admin"]
        other_actor = Actor("a_m_other_admin", "t_methodist", "tenant_admin", frozenset())
        plan = plan_people_report("show people", actor, ["n_m_society"])
        approval = approve_export(plan, actor, self.repository)
        with self.assertRaises(PermissionError):
            execute_people_export(
                plan,
                approval,
                other_actor,
                self.repository,
                self.audit,
                "corr-same-tenant-principal-change",
            )
        self.assertEqual(self.audit.events[-1].outcome, "denied")

    def test_foreign_tenant_node_is_rejected_at_execution(self):
        actor = self.actors["methodist_admin"]
        plan = plan_people_report("show people", actor, ["n_p_branch_a"])
        with self.assertRaises(PermissionError):
            approve_export(plan, actor, self.repository)

    def test_fabricated_report_resource_cannot_be_approved_or_executed(self):
        actor = self.actors["methodist_admin"]
        plan = plan_people_report("show people", actor, ["n_m_society"])
        object.__setattr__(plan, "resource", "financial_accounts")
        object.__setattr__(plan, "output_fields", ("account_number", "balance"))
        with self.assertRaises(PermissionError):
            approve_export(plan, actor, self.repository)

        with self.assertRaises(PermissionError):
            execute_people_export(
                plan,
                Approval(plan.plan_id, plan.plan_hash, actor.id, "export"),
                actor,
                self.repository,
                self.audit,
                "corr-fabricated-report",
            )

    def test_tampered_approval_actor_is_rejected(self):
        actor = self.actors["methodist_admin"]
        plan = plan_people_report("show people", actor, ["n_m_society"])
        approval = approve_export(plan, actor, self.repository)
        object.__setattr__(approval, "approved_by", "a_p_branch_a")
        with self.assertRaises(PermissionError):
            execute_people_export(plan, approval, actor, self.repository, self.audit, "corr-tampered-approver")

    def test_follow_up_creation_is_approval_bound_deterministic_and_idempotent(self):
        actor = self.actors["methodist_admin"]
        plan = plan_people_report("show people", actor, ["n_m_society"])
        approval = approve_follow_up(plan, actor, self.repository)
        first = create_follow_up(
            plan,
            approval,
            actor,
            self.repository,
            idempotency_key="follow-up:membership-1",
            title="Review synthetic membership",
            details="Confirm the scoped synthetic record.",
            audit=self.audit,
            correlation_id="corr-follow-up",
        )
        replay = create_follow_up(
            plan,
            approval,
            actor,
            self.repository,
            idempotency_key="follow-up:membership-1",
            title="Review synthetic membership",
            details="Confirm the scoped synthetic record.",
            audit=self.audit,
            correlation_id="corr-replay",
        )
        self.assertEqual(first, replay)
        self.assertEqual(first.follow_up_id, "followup-" + first.follow_up_id.removeprefix("followup-"))
        self.assertEqual([event.action for event in self.audit.events], ["follow_up_created"])

        with self.assertRaises(PermissionError):
            create_follow_up(
                plan,
                approval,
                actor,
                self.repository,
                idempotency_key="follow-up:membership-2",
                title="Second follow-up",
                details="The same approval cannot authorize another artifact.",
                audit=self.audit,
                correlation_id="corr-second-follow-up",
            )

    def test_follow_up_rejects_export_approval_and_foreign_scope(self):
        actor = self.actors["methodist_admin"]
        plan = plan_people_report("show people", actor, ["n_m_society"])
        export_approval = approve_export(plan, actor, self.repository)
        with self.assertRaises(PermissionError):
            create_follow_up(
                plan,
                export_approval,
                actor,
                self.repository,
                idempotency_key="follow-up:wrong-approval",
                title="Nope",
                details="Nope",
                audit=self.audit,
                correlation_id="corr-wrong-approval",
            )

    def test_audit_log_preserves_denied_and_approved_events(self):
        self.audit.append(AuditEvent("actor", "tenant", "test", "target", "denied", "corr-denied"))
        self.audit.append(AuditEvent("actor", "tenant", "test", "target", "approved", "corr-approved"))
        self.assertEqual([event.outcome for event in self.audit.events], ["denied", "approved"])


if __name__ == "__main__":
    unittest.main()
