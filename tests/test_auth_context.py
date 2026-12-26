import unittest

from api.app.auth_context import resolve_context


class AuthContextTests(unittest.TestCase):
    def test_known_actor_and_tenant_resolve(self):
        context = resolve_context("a_p_branch_a", "t_pentecostal")
        self.assertEqual(context.actor_id, "a_p_branch_a")
        self.assertEqual(context.tenant_id, "t_pentecostal")

    def test_mismatched_actor_and_tenant_are_rejected(self):
        with self.assertRaises(ValueError):
            resolve_context("a_p_branch_a", "t_methodist")


if __name__ == "__main__":
    unittest.main()
