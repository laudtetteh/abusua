"""add identity and session objects to the PostgreSQL baseline"""

from alembic import op


revision = "001_identity_session_contract"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Upgrade the prior synthetic actor schema before adding dependent FKs."""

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

        ALTER TABLE actors ADD COLUMN IF NOT EXISTS user_id text;
        ALTER TABLE actors ADD COLUMN IF NOT EXISTS display_name text;

        INSERT INTO users VALUES
            ('u_methodist_admin', 'synthetic:methodist-admin'),
            ('u_pentecostal_lead', 'synthetic:pentecostal-lead'),
            ('u_association_admin', 'synthetic:association-admin')
        ON CONFLICT (id) DO NOTHING;
        INSERT INTO roles VALUES
            ('tenant_admin', 'Tenant administrator'),
            ('branch_lead', 'Organization branch lead')
        ON CONFLICT (id) DO NOTHING;

        UPDATE actors SET
            user_id = CASE id
                WHEN 'a_m_admin' THEN 'u_methodist_admin'
                WHEN 'a_p_branch_a' THEN 'u_pentecostal_lead'
                WHEN 'a_p_branch_b' THEN 'u_pentecostal_lead'
                WHEN 'a_c_admin' THEN 'u_association_admin'
                ELSE user_id
            END,
            display_name = COALESCE(display_name, id)
        WHERE user_id IS NULL OR display_name IS NULL;

        ALTER TABLE actors ALTER COLUMN user_id SET NOT NULL;
        ALTER TABLE actors ALTER COLUMN display_name SET NOT NULL;

        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'actors_user_fkey') THEN
                ALTER TABLE actors ADD CONSTRAINT actors_user_fkey
                    FOREIGN KEY (user_id) REFERENCES users(id);
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'actors_id_tenant_key') THEN
                ALTER TABLE actors ADD CONSTRAINT actors_id_tenant_key UNIQUE (id, tenant_id);
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'actors_id_user_key') THEN
                ALTER TABLE actors ADD CONSTRAINT actors_id_user_key UNIQUE (id, user_id);
            END IF;
        END $$;

        CREATE TABLE IF NOT EXISTS memberships (
            actor_id text NOT NULL,
            tenant_id text NOT NULL REFERENCES tenants(id),
            role_id text NOT NULL REFERENCES roles(id),
            active boolean NOT NULL DEFAULT true,
            PRIMARY KEY (actor_id, tenant_id),
            CONSTRAINT memberships_actor_tenant_fkey
                FOREIGN KEY (actor_id, tenant_id) REFERENCES actors(id, tenant_id)
        );
        CREATE TABLE IF NOT EXISTS membership_nodes (
            actor_id text NOT NULL,
            tenant_id text NOT NULL,
            node_id text NOT NULL REFERENCES organization_nodes(id),
            PRIMARY KEY (actor_id, tenant_id, node_id),
            CONSTRAINT membership_nodes_actor_tenant_fkey
                FOREIGN KEY (actor_id, tenant_id) REFERENCES memberships(actor_id, tenant_id)
        );
        CREATE TABLE IF NOT EXISTS sessions (
            id text PRIMARY KEY,
            user_id text NOT NULL REFERENCES users(id),
            actor_id text NOT NULL,
            tenant_id text NOT NULL REFERENCES tenants(id),
            token_hash text NOT NULL UNIQUE,
            expires_at timestamptz NOT NULL,
            revoked_at timestamptz,
            CONSTRAINT sessions_actor_tenant_fkey
                FOREIGN KEY (actor_id, tenant_id) REFERENCES actors(id, tenant_id),
            CONSTRAINT sessions_actor_user_fkey
                FOREIGN KEY (actor_id, user_id) REFERENCES actors(id, user_id)
        );

        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'memberships_actor_tenant_fkey') THEN
                ALTER TABLE memberships ADD CONSTRAINT memberships_actor_tenant_fkey
                    FOREIGN KEY (actor_id, tenant_id) REFERENCES actors(id, tenant_id);
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'membership_nodes_actor_tenant_fkey') THEN
                ALTER TABLE membership_nodes ADD CONSTRAINT membership_nodes_actor_tenant_fkey
                    FOREIGN KEY (actor_id, tenant_id) REFERENCES memberships(actor_id, tenant_id);
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'sessions_actor_tenant_fkey') THEN
                ALTER TABLE sessions ADD CONSTRAINT sessions_actor_tenant_fkey
                    FOREIGN KEY (actor_id, tenant_id) REFERENCES actors(id, tenant_id);
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'sessions_actor_user_fkey') THEN
                ALTER TABLE sessions ADD CONSTRAINT sessions_actor_user_fkey
                    FOREIGN KEY (actor_id, user_id) REFERENCES actors(id, user_id);
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    """Remove derived session/membership objects without deleting identity roots.

    Users, roles, actor columns, and their uniqueness constraints are retained
    because they may have upgraded a shared baseline. This conservative policy
    avoids deleting account data or weakening the actor tenant binding during a
    downgrade.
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
