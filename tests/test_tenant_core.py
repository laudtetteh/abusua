import unittest

from spike.tenant_core import synthetic_fixture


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

    def test_different_tenant_labels_do_not_change_identifiers(self):
        self.assertEqual(self.repository.tenants["t_methodist"].node_label, "society")
        self.assertEqual(self.repository.tenants["t_pentecostal"].node_label, "branch")
        self.assertEqual(self.repository.tenants["t_association"].node_label, "chapter")
        self.assertNotEqual(self.repository.tenants["t_methodist"].id, self.repository.tenants["t_pentecostal"].id)


if __name__ == "__main__":
    unittest.main()
