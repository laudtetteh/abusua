import unittest

from spike.report_actions import AuditLog, AuditEvent, approve_export, execute_people_export, plan_people_report
from spike.tenant_core import synthetic_fixture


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

    def test_unsupported_resource_is_rejected(self):
        with self.assertRaises(ValueError):
            plan_people_report("run arbitrary sql", self.actors["methodist_admin"])

    def test_report_cannot_expand_scope(self):
        actor = self.actors["pentecostal_branch_a"]
        with self.assertRaises(PermissionError):
            plan_people_report("show people", actor, ["n_p_branch_a", "n_p_branch_b"])

    def test_report_cannot_use_empty_scope(self):
        actor = self.actors["pentecostal_branch_a"]
        with self.assertRaises(PermissionError):
            plan_people_report("show people", actor, [])

    def test_tenant_admin_cannot_name_a_foreign_node(self):
        actor = self.actors["methodist_admin"]
        with self.assertRaises(PermissionError):
            plan_people_report("show people", actor, ["n_p_branch_a"])

    def test_export_requires_approval_bound_to_plan_hash(self):
        actor = self.actors["methodist_admin"]
        plan = plan_people_report("show members", actor, ["n_m_society", "n_m_circuit"])
        approval = approve_export(plan, actor)
        rows = execute_people_export(plan, approval, actor, self.repository, self.audit, "corr-1")
        self.assertEqual({row["tenant_id"] for row in rows}, {"t_methodist"})
        self.assertEqual(self.audit.events[-1].outcome, "approved")

        altered = plan.__class__(plan.plan_id, plan.tenant_id, plan.actor_id, [], plan.resource, plan.output_fields, plan.plan_hash + "changed")
        with self.assertRaises(PermissionError):
            execute_people_export(altered, approval, actor, self.repository, self.audit, "corr-2")
        self.assertEqual(self.audit.events[-1].outcome, "denied")

    def test_export_rejects_approval_from_another_actor(self):
        actor = self.actors["methodist_admin"]
        plan = plan_people_report("show people", actor)
        forged = approve_export(plan, actor).__class__(
            plan.plan_id, plan.plan_hash, "other-actor", "export"
        )
        with self.assertRaises(PermissionError):
            execute_people_export(plan, forged, actor, self.repository, self.audit, "corr-forged")
        self.assertEqual(self.audit.events[-1].outcome, "denied")

    def test_export_rejects_caller_constructed_plan_and_approval(self):
        actor = self.actors["methodist_admin"]
        plan = plan_people_report("show people", actor)
        forged_plan = plan.__class__(
            plan.plan_id, plan.tenant_id, plan.actor_id, plan.node_ids,
            plan.resource, plan.output_fields, plan.plan_hash,
        )
        with self.assertRaises(PermissionError):
            approve_export(forged_plan, actor)

    def test_export_rejects_mutated_plan_hash(self):
        actor = self.actors["methodist_admin"]
        plan = plan_people_report("show people", actor)
        approval = approve_export(plan, actor)
        object.__setattr__(plan, "node_ids", ("n_m_circuit",))
        with self.assertRaises(PermissionError):
            execute_people_export(plan, approval, actor, self.repository, self.audit, "corr-mutated")

    def test_approval_rejects_mutated_plan_id(self):
        actor = self.actors["methodist_admin"]
        plan = plan_people_report("show people", actor)
        object.__setattr__(plan, "plan_id", "plan-forged")
        with self.assertRaises(PermissionError):
            approve_export(plan, actor)

    def test_audit_log_preserves_denied_and_approved_events(self):
        self.audit.append(AuditEvent("actor", "tenant", "test", "target", "denied", "corr-denied"))
        self.audit.append(AuditEvent("actor", "tenant", "test", "target", "approved", "corr-approved"))
        self.assertEqual([event.outcome for event in self.audit.events], ["denied", "approved"])


if __name__ == "__main__":
    unittest.main()
