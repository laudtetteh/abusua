import unittest

from spike.model_boundary import ToolProposal, validate_tool_proposal
from spike.tenant_core import Actor, synthetic_fixture


class ModelBoundaryTests(unittest.TestCase):
    def setUp(self):
        _, self.actors = synthetic_fixture()

    def test_allowed_scoped_report_preview_passes(self):
        actor = self.actors["pentecostal_branch_a"]
        proposal = ToolProposal("preview_people_report", actor.tenant_id, actor.id, {"n_p_branch_a"}, False)
        validate_tool_proposal(proposal, actor)

    def test_model_cannot_choose_another_tenant(self):
        actor = self.actors["pentecostal_branch_a"]
        proposal = ToolProposal("preview_people_report", "t_methodist", actor.id, {"n_p_branch_a"}, False)
        with self.assertRaises(PermissionError):
            validate_tool_proposal(proposal, actor)

    def test_model_cannot_expand_scope(self):
        actor = self.actors["pentecostal_branch_a"]
        proposal = ToolProposal("preview_people_report", actor.tenant_id, actor.id, {"n_p_branch_b"}, False)
        with self.assertRaises(PermissionError):
            validate_tool_proposal(proposal, actor)

    def test_model_cannot_submit_empty_scope(self):
        actor = self.actors["pentecostal_branch_a"]
        proposal = ToolProposal("preview_people_report", actor.tenant_id, actor.id, set(), False)
        with self.assertRaises(PermissionError):
            validate_tool_proposal(proposal, actor)

    def test_unapproved_external_action_is_rejected(self):
        actor = self.actors["pentecostal_branch_a"]
        proposal = ToolProposal("prepare_export", actor.tenant_id, actor.id, {"n_p_branch_a"}, False)
        with self.assertRaises(PermissionError):
            validate_tool_proposal(proposal, actor)

    def test_unknown_tool_is_rejected(self):
        actor = self.actors["pentecostal_branch_a"]
        proposal = ToolProposal("send_money", actor.tenant_id, actor.id, {"n_p_branch_a"}, True)
        with self.assertRaises(PermissionError):
            validate_tool_proposal(proposal, actor)

    def test_tenant_admin_cannot_propose_foreign_node(self):
        actor = self.actors["methodist_admin"]
        proposal = ToolProposal("prepare_export", actor.tenant_id, actor.id, {"n_p_branch_a"}, True)
        with self.assertRaises(PermissionError):
            validate_tool_proposal(proposal, actor)

    def test_forged_tenant_scope_cannot_authorize_proposal(self):
        actor = Actor(
            "a_m_forged", "t_methodist", "tenant_admin",
            frozenset({"n_m_society", "n_m_circuit"}), frozenset({"n_p_branch_a"}),
        )
        proposal = ToolProposal("preview_people_report", actor.tenant_id, actor.id, {"n_p_branch_a"}, False)
        with self.assertRaises(PermissionError):
            validate_tool_proposal(proposal, actor)


if __name__ == "__main__":
    unittest.main()
