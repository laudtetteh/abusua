from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class IdentitySchemaTests(unittest.TestCase):
    def test_database_baseline_contains_identity_and_session_contract(self):
        schema = (ROOT / "db" / "init" / "001_schema.sql").read_text()
        for table in ("users", "roles", "actors", "memberships", "membership_nodes", "sessions"):
            self.assertIn(f"CREATE TABLE {table}", schema)
        self.assertIn("token_hash text NOT NULL UNIQUE", schema)
        self.assertIn("revoked_at timestamptz", schema)
        self.assertIn("CREATE POLICY people_tenant_isolation", schema)
        self.assertIn("memberships.active", schema)
        self.assertIn("request_proof IS NULL OR", schema)
        self.assertIn("FOREIGN KEY (actor_id, tenant_id) REFERENCES actors(id, tenant_id)", schema)
        self.assertIn("FOREIGN KEY (actor_id, user_id) REFERENCES actors(id, user_id)", schema)
        self.assertIn("FOREIGN KEY (node_id, tenant_id) REFERENCES organization_nodes(id, tenant_id)", schema)
        self.assertIn("FOREIGN KEY (parent_id, tenant_id) REFERENCES organization_nodes(id, tenant_id)", schema)
        self.assertIn("CREATE POLICY tenants_tenant_isolation", schema)
        self.assertIn("CREATE POLICY organization_nodes_tenant_isolation", schema)
        self.assertIn("AND memberships.active", schema)
        for table in ("users", "actors", "memberships", "membership_nodes", "actor_nodes", "sessions"):
            self.assertIn(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY", schema)

    def test_alembic_contract_has_safe_downgrade_policy(self):
        migration = (ROOT / "api" / "alembic" / "versions" / "001_identity_session_contract.py").read_text()
        self.assertIn("def upgrade", migration)
        self.assertIn("def downgrade", migration)
        self.assertIn("cannot be downgraded safely", migration)
        self.assertIn("FOREIGN KEY (user_id) REFERENCES users(id)", migration)

    def test_tenant_scope_migration_and_orm_bind_nodes_to_tenants(self):
        migration = (ROOT / "api" / "alembic" / "versions" / "002_tenant_scope_integrity.py").read_text()
        models = (ROOT / "api" / "app" / "models.py").read_text()
        self.assertIn('revision = "002_tenant_scope_integrity"', migration)
        self.assertIn("actor_nodes_actor_tenant_fkey", migration)
        self.assertIn("actor_nodes_node_tenant_fkey", migration)
        self.assertIn("people_node_tenant_fkey", migration)
        self.assertIn("ALTER TABLE tenants ENABLE ROW LEVEL SECURITY", migration)
        self.assertIn("ALTER TABLE organization_nodes ENABLE ROW LEVEL SECURITY", migration)
        self.assertIn("cannot be downgraded safely", migration)
        self.assertIn("organization_nodes_parent_tenant_fkey", models)
        self.assertIn('"actor_nodes"', models)
        self.assertIn('"people"', models)

    def test_tenant_scope_migration_requires_context_secret(self):
        env = (ROOT / "api" / "alembic" / "env.py").read_text()
        migration = (ROOT / "api" / "alembic" / "versions" / "002_tenant_scope_integrity.py").read_text()
        app = (ROOT / "api" / "app" / "main.py").read_text()
        runtime_init = (ROOT / "db" / "init" / "999_runtime_secrets.sh").read_text()
        compose = (ROOT / "docker-compose.yml").read_text()
        migration_service = compose.split("  migration:\n", 1)[1].split("\nvolumes:\n", 1)[0]
        self.assertIn("APP_CONTEXT_SECRET is required for online migrations", env)
        self.assertIn("APP_CONTEXT_SECRET is required to initialize app_context_secret", migration)
        self.assertIn("does not match the existing database context secret; rotate explicitly", migration)
        self.assertIn('os.environ["APP_CONTEXT_SECRET"]', app)
        self.assertIn("not APP_CONTEXT_SECRET.strip()", app)
        self.assertIn("APP_CONTEXT_SECRET must contain non-whitespace characters", app)
        self.assertIn("APP_CONTEXT_SECRET must contain non-whitespace characters", runtime_init)
        self.assertLess(runtime_init.index("BEGIN;"), runtime_init.index("CREATE ROLE app_runtime"))
        self.assertIn("COMMIT;", runtime_init)
        self.assertIn("APP_RUNTIME_CREDENTIAL: ${APP_RUNTIME_CREDENTIAL:?set APP_RUNTIME_CREDENTIAL in .env}", migration_service)


if __name__ == "__main__":
    unittest.main()
