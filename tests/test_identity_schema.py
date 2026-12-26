from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class IdentitySchemaTests(unittest.TestCase):
    def test_database_baseline_contains_identity_and_session_contract(self):
        schema = (ROOT / "db" / "init" / "001_schema.sql").read_text()
        for table in ("users", "roles", "actors", "memberships", "sessions"):
            self.assertIn(f"CREATE TABLE {table}", schema)
        self.assertIn("token_hash text NOT NULL UNIQUE", schema)
        self.assertIn("revoked_at timestamptz", schema)
        self.assertIn("CREATE POLICY people_tenant_isolation", schema)
        self.assertIn("memberships.active", schema)

    def test_alembic_contract_has_safe_downgrade_policy(self):
        migration = (ROOT / "api" / "alembic" / "versions" / "001_identity_session_contract.py").read_text()
        self.assertIn("def upgrade", migration)
        self.assertIn("def downgrade", migration)
        self.assertIn("deliberately leaves", migration)
        self.assertIn("DROP TABLE IF EXISTS sessions", migration)


if __name__ == "__main__":
    unittest.main()
