import unittest

from spike.tenant_core import Actor, synthetic_fixture


class TenantCoreTests(unittest.TestCase):
    def setUp(self):
        self.repository, self.actors = synthetic_fixture()

    def test_same_person_name_is_isolated_by_tenant(self):
        actor = self.actors["methodist_admin"]
        self.assertEqual(self.repository.get_person(actor, "p_m_ama").tenant_id, "t_methodist")
        self.assertIsNone(self.repository.get_person(actor, "p_p_ama"))

    def test_scoped_actor_cannot_read_sibling_node(self):
        actor = self.actors["pentecostal_branch_a"]
        self.assertIsNotNone(self.repository.get_person(actor, "p_p_ama"))
        self.assertIsNone(self.repository.get_person(actor, "p_p_efua"))

    def test_tenant_admin_can_read_their_tenant_but_not_another(self):
        actor = self.actors["association_admin"]
        self.assertIsNotNone(self.repository.get_person(actor, "p_c_ama"))
        self.assertIsNone(self.repository.get_person(actor, "p_m_ama"))

    def test_export_contains_only_authorized_tenant_records(self):
        export = self.repository.export_people(self.actors["methodist_admin"])
        self.assertEqual({row["tenant_id"] for row in export}, {"t_methodist"})
        self.assertEqual({row["id"] for row in export}, {"p_m_ama", "p_m_kojo"})

    def test_malformed_person_node_is_not_authorized(self):
        self.repository.people["p_m_foreign_node"] = self.repository.people["p_m_ama"].__class__(
            "p_m_foreign_node", "t_methodist", "Mis-scoped", "n_p_branch_a"
        )
        actor = self.actors["methodist_admin"]
        self.assertIsNone(self.repository.get_person(actor, "p_m_foreign_node"))
        self.assertNotIn("p_m_foreign_node", {row["id"] for row in self.repository.export_people(actor)})

    def test_malformed_node_is_excluded_from_requested_export(self):
        self.repository.people["p_m_foreign_node"] = self.repository.people["p_m_ama"].__class__(
            "p_m_foreign_node", "t_methodist", "Mis-scoped", "n_p_branch_a"
        )
        rows = self.repository.export_people_for_nodes(self.actors["methodist_admin"], {"n_p_branch_a"})
        self.assertEqual(rows, [])

    def test_allowed_scope_cannot_invent_tenant_membership(self):
        actor = Actor(
            "a_m_forged", "t_methodist", "tenant_admin",
            frozenset({"n_p_branch_a"}), frozenset({"n_p_branch_a"}),
        )
        self.assertIsNone(self.repository.get_person(actor, "p_p_ama"))
        self.assertEqual(self.repository.export_people(actor), [])

    def test_unknown_actor_cannot_use_valid_looking_scope(self):
        actor = Actor(
            "a_unknown", "t_methodist", "tenant_admin",
            frozenset({"n_m_society", "n_m_circuit"}),
            frozenset({"n_m_society", "n_m_circuit"}),
        )
        self.assertEqual(self.repository.export_people(actor), [])

    def test_known_actor_without_server_authority_cannot_use_valid_scope(self):
        actor = Actor(
            "a_m_admin", "t_methodist", "tenant_admin",
            frozenset({"n_m_society", "n_m_circuit"}),
            frozenset({"n_m_society", "n_m_circuit"}),
        )
        self.assertEqual(self.repository.export_people(actor), [])

    def test_copying_actor_authority_cannot_forge_identity(self):
        legitimate = self.actors["pentecostal_branch_a"]
        forged = Actor(
            "a_p_branch_b",
            "t_pentecostal",
            "branch_lead",
            legitimate.tenant_node_ids,
            frozenset({"n_p_branch_b"}),
            legitimate._authority,
        )
        self.assertEqual(self.repository.export_people(forged), [])

    def test_different_tenant_labels_do_not_change_identifiers(self):
        self.assertEqual(self.repository.tenants["t_methodist"].node_label, "society")
        self.assertEqual(self.repository.tenants["t_pentecostal"].node_label, "branch")
        self.assertEqual(self.repository.tenants["t_association"].node_label, "chapter")
        self.assertNotEqual(self.repository.tenants["t_methodist"].id, self.repository.tenants["t_pentecostal"].id)


if __name__ == "__main__":
    unittest.main()
