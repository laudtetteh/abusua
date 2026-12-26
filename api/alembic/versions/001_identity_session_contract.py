"""add identity and session objects to the PostgreSQL baseline"""

from alembic import op


revision = "001_identity_session_contract"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create identity objects without replacing existing synthetic baseline data."""

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id text PRIMARY KEY,
            subject text NOT NULL UNIQUE
        );
        CREATE TABLE IF NOT EXISTS roles (
            id text PRIMARY KEY,
            name text NOT NULL UNIQUE
        );
        CREATE TABLE IF NOT EXISTS memberships (
            actor_id text NOT NULL REFERENCES actors(id),
            tenant_id text NOT NULL REFERENCES tenants(id),
            role_id text NOT NULL REFERENCES roles(id),
            active boolean NOT NULL DEFAULT true,
            PRIMARY KEY (actor_id, tenant_id)
        );
        CREATE TABLE IF NOT EXISTS membership_nodes (
            actor_id text NOT NULL,
            tenant_id text NOT NULL,
            node_id text NOT NULL REFERENCES organization_nodes(id),
            PRIMARY KEY (actor_id, tenant_id, node_id),
            FOREIGN KEY (actor_id, tenant_id) REFERENCES memberships(actor_id, tenant_id)
        );
        CREATE TABLE IF NOT EXISTS sessions (
            id text PRIMARY KEY,
            user_id text NOT NULL REFERENCES users(id),
            actor_id text NOT NULL REFERENCES actors(id),
            tenant_id text NOT NULL REFERENCES tenants(id),
            token_hash text NOT NULL UNIQUE,
            expires_at timestamptz NOT NULL,
            revoked_at timestamptz
        );
        """
    )


def downgrade() -> None:
    """Remove derived session/membership objects without deleting identity roots.

    Users and roles can be shared by a pre-existing baseline (including the
    disposable spike schema), so the safe downgrade policy deliberately leaves
    those root tables in place rather than risking account or role loss.
    """

    op.execute(
        """
        DROP POLICY IF EXISTS people_tenant_isolation ON people;
        DROP TABLE IF EXISTS sessions;
        DROP TABLE IF EXISTS membership_nodes;
        DROP TABLE IF EXISTS memberships;
        CREATE POLICY people_tenant_isolation ON people
            FOR SELECT TO app_user
            USING (
                tenant_id = current_setting('app.tenant_id', true)
                AND (
                    EXISTS (
                        SELECT 1 FROM actors
                        WHERE actors.id = current_setting('app.actor_id', true)
                          AND actors.tenant_id = people.tenant_id
                          AND actors.role = 'tenant_admin'
                    )
                    OR EXISTS (
                        SELECT 1 FROM actor_nodes
                        WHERE actor_nodes.actor_id = current_setting('app.actor_id', true)
                          AND actor_nodes.node_id = people.node_id
                    )
                )
            );
        """
    )
