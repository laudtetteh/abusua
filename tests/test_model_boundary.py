import unittest

from spike.model_boundary import ModelResponse, ToolProposal, validate_tool_proposal
from spike.tenant_core import Actor, synthetic_fixture


class ModelBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.repository, self.actors = synthetic_fixture()

    def test_allowed_scoped_report_preview_passes(self):
        actor = self.actors["pentecostal_branch_a"]
        proposal = ToolProposal("preview_people_report", actor.tenant_id, actor.id, {"n_p_branch_a"}, False)
        validate_tool_proposal(proposal, actor, self.repository)
        self.assertEqual(proposal.node_ids, frozenset({"n_p_branch_a"}))

    def test_tool_proposal_scope_is_deeply_immutable(self):
        actor = self.actors["pentecostal_branch_a"]
        proposal = ToolProposal("preview_people_report", actor.tenant_id, actor.id, {"n_p_branch_a"}, False)
        with self.assertRaises(AttributeError):
            proposal.node_ids.add("n_p_branch_b")

    def test_tampered_proposal_scope_is_rejected_on_revalidation(self):
        actor = self.actors["pentecostal_branch_a"]
        proposal = ToolProposal("preview_people_report", actor.tenant_id, actor.id, {"n_p_branch_a"}, False)
        validate_tool_proposal(proposal, actor, self.repository)
        object.__setattr__(proposal, "node_ids", frozenset({"n_m_society"}))
        with self.assertRaises(PermissionError):
            validate_tool_proposal(proposal, actor, self.repository)

    def test_model_response_citations_are_immutable(self):
        response = ModelResponse("text", ["doc-1"])
        self.assertEqual(response.citations, ("doc-1",))

    def test_model_cannot_choose_another_tenant(self):
        actor = self.actors["pentecostal_branch_a"]
        proposal = ToolProposal("preview_people_report", "t_methodist", actor.id, {"n_p_branch_a"}, False)
        with self.assertRaises(PermissionError):
            validate_tool_proposal(proposal, actor, self.repository)

    def test_model_cannot_expand_scope(self):
        actor = self.actors["pentecostal_branch_a"]
        proposal = ToolProposal("preview_people_report", actor.tenant_id, actor.id, {"n_p_branch_b"}, False)
        with self.assertRaises(PermissionError):
            validate_tool_proposal(proposal, actor, self.repository)

    def test_unapproved_external_action_is_rejected(self):
        actor = self.actors["pentecostal_branch_a"]
        proposal = ToolProposal("prepare_export", actor.tenant_id, actor.id, {"n_p_branch_a"}, False)
        with self.assertRaises(PermissionError):
            validate_tool_proposal(proposal, actor, self.repository)

    def test_unknown_tool_is_rejected(self):
        actor = self.actors["pentecostal_branch_a"]
        proposal = ToolProposal("send_money", actor.tenant_id, actor.id, {"n_p_branch_a"}, True)
        with self.assertRaises(PermissionError):
            validate_tool_proposal(proposal, actor, self.repository)

    def test_tenant_admin_cannot_use_authoritative_foreign_node(self):
        actor = self.actors["methodist_admin"]
        proposal = ToolProposal("preview_people_report", actor.tenant_id, actor.id, {"n_p_branch_a"}, False)
        with self.assertRaises(PermissionError):
            validate_tool_proposal(proposal, actor, self.repository)

    def test_tenant_admin_can_use_authoritative_owned_node(self):
        actor = self.actors["methodist_admin"]
        proposal = ToolProposal("preview_people_report", actor.tenant_id, actor.id, {"n_m_society"}, False)
        validate_tool_proposal(proposal, actor, self.repository)

    def test_empty_model_scope_fails_closed_for_tenant_admin(self):
        actor = self.actors["methodist_admin"]
        proposal = ToolProposal("preview_people_report", actor.tenant_id, actor.id, set(), False)
        with self.assertRaises(PermissionError):
            validate_tool_proposal(proposal, actor, self.repository)

    def test_forged_actor_scope_cannot_authorize_proposal(self):
        actor = Actor(
            "a_m_forged",
            "t_methodist",
            "tenant_admin",
            frozenset({"n_m_society", "n_m_circuit"}),
            frozenset({"n_p_branch_a"}),
        )
        proposal = ToolProposal("preview_people_report", actor.tenant_id, actor.id, {"n_p_branch_a"}, False)
        with self.assertRaises(PermissionError):
            validate_tool_proposal(proposal, actor, self.repository)

    def test_tenant_admin_requires_authoritative_node_mapping(self):
        actor = self.actors["methodist_admin"]
        proposal = ToolProposal("preview_people_report", actor.tenant_id, actor.id, {"n_m_society"}, False)
        with self.assertRaises(PermissionError):
            validate_tool_proposal(proposal, actor)


if __name__ == "__main__":
    unittest.main()
