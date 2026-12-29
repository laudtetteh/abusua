"""bind organization scope to tenant identity across the persistence layer"""

from alembic import op


revision = "002_tenant_scope_integrity"
down_revision = "001_identity_session_contract"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add composite tenant/node constraints to existing synthetic schemas."""

    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_runtime') THEN
                IF current_setting('abusua.app_runtime_password', true) IS NULL THEN
                    RAISE EXCEPTION 'APP_RUNTIME_CREDENTIAL is required to create app_runtime';
                END IF;
                EXECUTE format(
                    'CREATE ROLE app_runtime LOGIN PASSWORD %L',
                    current_setting('abusua.app_runtime_password', true)
                );
            END IF;
        END $$;
        ALTER ROLE app_user NOLOGIN;
        GRANT app_user TO app_runtime;
        CREATE EXTENSION IF NOT EXISTS pgcrypto;
        CREATE TABLE IF NOT EXISTS app_context_secret (
            id boolean PRIMARY KEY DEFAULT true CHECK (id),
            secret text NOT NULL
        );
        DO $$
        DECLARE
            configured_secret text := current_setting('abusua.app_context_secret', true);
            stored_secret text;
        BEGIN
            IF configured_secret IS NULL OR btrim(configured_secret) = '' THEN
                RAISE EXCEPTION 'APP_CONTEXT_SECRET is required to initialize app_context_secret';
            END IF;
            SELECT secret INTO stored_secret FROM app_context_secret WHERE id;
            IF stored_secret IS NOT NULL AND stored_secret <> configured_secret THEN
                RAISE EXCEPTION 'APP_CONTEXT_SECRET does not match the existing database context secret; rotate explicitly';
            END IF;
            INSERT INTO app_context_secret (secret)
            VALUES (configured_secret)
            ON CONFLICT (id) DO NOTHING;
        END $$;
        CREATE TABLE IF NOT EXISTS app_request_context (
            backend_pid integer PRIMARY KEY,
            tenant_id text NOT NULL,
            actor_id text NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE OR REPLACE FUNCTION set_app_context(request_tenant_id text, request_actor_id text, request_proof text)
        RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
        BEGIN
            IF request_proof IS NULL OR NOT EXISTS (
                SELECT 1
                FROM app_context_secret
                WHERE id
                  AND request_proof = encode(
                      hmac((request_tenant_id || ':' || request_actor_id)::bytea, secret::bytea, 'sha256'),
                      'hex'
                  )
            ) THEN
                RAISE EXCEPTION 'invalid actor context proof';
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM memberships
                WHERE actor_id = request_actor_id
                  AND tenant_id = request_tenant_id
                  AND active
            ) THEN
                RAISE EXCEPTION 'inactive or unknown actor context';
            END IF;
            INSERT INTO app_request_context (backend_pid, tenant_id, actor_id)
            VALUES (pg_backend_pid(), request_tenant_id, request_actor_id)
            ON CONFLICT (backend_pid) DO UPDATE
                SET tenant_id = EXCLUDED.tenant_id,
                    actor_id = EXCLUDED.actor_id,
                    updated_at = now();
        END;
        $$;
        CREATE OR REPLACE FUNCTION clear_app_context()
        RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
            DELETE FROM app_request_context WHERE backend_pid = pg_backend_pid();
        $$;
        CREATE OR REPLACE FUNCTION app_context_tenant_id()
        RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
            SELECT tenant_id FROM app_request_context WHERE backend_pid = pg_backend_pid();
        $$;
        CREATE OR REPLACE FUNCTION app_context_actor_id()
        RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
            SELECT actor_id FROM app_request_context WHERE backend_pid = pg_backend_pid();
        $$;
        REVOKE ALL ON app_request_context FROM PUBLIC, app_user;
        REVOKE ALL ON app_context_secret FROM PUBLIC, app_user;
        REVOKE ALL ON FUNCTION set_app_context(text, text, text) FROM PUBLIC;
        REVOKE ALL ON FUNCTION clear_app_context() FROM PUBLIC;
        REVOKE ALL ON FUNCTION app_context_tenant_id() FROM PUBLIC;
        REVOKE ALL ON FUNCTION app_context_actor_id() FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION set_app_context(text, text, text), clear_app_context(), app_context_tenant_id(), app_context_actor_id() TO app_user;

        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'organization_nodes_id_tenant_id_key'
            ) AND NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'organization_nodes_id_tenant_key'
            ) THEN
                ALTER TABLE organization_nodes
                    RENAME CONSTRAINT organization_nodes_id_tenant_id_key
                    TO organization_nodes_id_tenant_key;
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'organization_nodes_id_tenant_key'
            ) THEN
                ALTER TABLE organization_nodes
                    ADD CONSTRAINT organization_nodes_id_tenant_key UNIQUE (id, tenant_id);
            END IF;
        END $$;
        ALTER TABLE organization_nodes
            DROP CONSTRAINT IF EXISTS organization_nodes_parent_id_fkey;
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'organization_nodes_parent_id_tenant_id_fkey'
            ) AND NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'organization_nodes_parent_tenant_fkey'
            ) THEN
                ALTER TABLE organization_nodes
                    RENAME CONSTRAINT organization_nodes_parent_id_tenant_id_fkey
                    TO organization_nodes_parent_tenant_fkey;
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'organization_nodes_parent_tenant_fkey'
            ) THEN
                ALTER TABLE organization_nodes
                    ADD CONSTRAINT organization_nodes_parent_tenant_fkey
                    FOREIGN KEY (parent_id, tenant_id)
                    REFERENCES organization_nodes(id, tenant_id);
            END IF;
        END $$;

        ALTER TABLE people
            DROP CONSTRAINT IF EXISTS people_node_id_fkey;
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'people_node_id_tenant_id_fkey'
            ) AND NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'people_node_tenant_fkey'
            ) THEN
                ALTER TABLE people
                    RENAME CONSTRAINT people_node_id_tenant_id_fkey
                    TO people_node_tenant_fkey;
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'people_node_tenant_fkey'
            ) THEN
                ALTER TABLE people
                    ADD CONSTRAINT people_node_tenant_fkey
                    FOREIGN KEY (node_id, tenant_id)
                    REFERENCES organization_nodes(id, tenant_id);
            END IF;
        END $$;

        ALTER TABLE membership_nodes
            DROP CONSTRAINT IF EXISTS membership_nodes_node_id_fkey;
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'membership_nodes_node_tenant_fkey'
            ) THEN
                ALTER TABLE membership_nodes
                    ADD CONSTRAINT membership_nodes_node_tenant_fkey
                    FOREIGN KEY (node_id, tenant_id)
                    REFERENCES organization_nodes(id, tenant_id);
            END IF;
        END $$;

        ALTER TABLE actor_nodes ADD COLUMN IF NOT EXISTS tenant_id text;
        UPDATE actor_nodes
        SET tenant_id = actors.tenant_id
        FROM actors
        WHERE actor_nodes.actor_id = actors.id
          AND actor_nodes.tenant_id IS NULL;
        ALTER TABLE actor_nodes ALTER COLUMN tenant_id SET NOT NULL;
        ALTER TABLE actor_nodes
            DROP CONSTRAINT IF EXISTS actor_nodes_pkey;
        ALTER TABLE actor_nodes
            ADD CONSTRAINT actor_nodes_pkey PRIMARY KEY (actor_id, tenant_id, node_id);
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'actor_nodes_actor_tenant_fkey'
            ) THEN
                ALTER TABLE actor_nodes
                    ADD CONSTRAINT actor_nodes_actor_tenant_fkey
                    FOREIGN KEY (actor_id, tenant_id)
                    REFERENCES actors(id, tenant_id);
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'actor_nodes_node_tenant_fkey'
            ) THEN
                ALTER TABLE actor_nodes
                    ADD CONSTRAINT actor_nodes_node_tenant_fkey
                    FOREIGN KEY (node_id, tenant_id)
                    REFERENCES organization_nodes(id, tenant_id);
            END IF;
        END $$;

        ALTER TABLE users ENABLE ROW LEVEL SECURITY;
        ALTER TABLE users FORCE ROW LEVEL SECURITY;
        ALTER TABLE actors ENABLE ROW LEVEL SECURITY;
        ALTER TABLE actors FORCE ROW LEVEL SECURITY;
        ALTER TABLE memberships ENABLE ROW LEVEL SECURITY;
        ALTER TABLE memberships FORCE ROW LEVEL SECURITY;
        ALTER TABLE membership_nodes ENABLE ROW LEVEL SECURITY;
        ALTER TABLE membership_nodes FORCE ROW LEVEL SECURITY;
        ALTER TABLE actor_nodes ENABLE ROW LEVEL SECURITY;
        ALTER TABLE actor_nodes FORCE ROW LEVEL SECURITY;
        ALTER TABLE sessions ENABLE ROW LEVEL SECURITY;
        ALTER TABLE sessions FORCE ROW LEVEL SECURITY;
        ALTER TABLE tenants ENABLE ROW LEVEL SECURITY;
        ALTER TABLE tenants FORCE ROW LEVEL SECURITY;
        ALTER TABLE organization_nodes ENABLE ROW LEVEL SECURITY;
        ALTER TABLE organization_nodes FORCE ROW LEVEL SECURITY;

        DROP POLICY IF EXISTS users_tenant_isolation ON users;
        CREATE POLICY users_tenant_isolation ON users
            FOR SELECT TO app_user
            USING (
                EXISTS (
                    SELECT 1 FROM actors
                    WHERE actors.id = app_context_actor_id()
                      AND actors.user_id = users.id
                      AND actors.tenant_id = app_context_tenant_id()
                      AND EXISTS (
                          SELECT 1 FROM memberships
                          WHERE memberships.actor_id = actors.id
                            AND memberships.tenant_id = actors.tenant_id
                            AND memberships.active
                      )
                )
            );
        DROP POLICY IF EXISTS actors_tenant_isolation ON actors;
        CREATE POLICY actors_tenant_isolation ON actors
            FOR SELECT TO app_user
            USING (
                id = app_context_actor_id()
                AND tenant_id = app_context_tenant_id()
                AND EXISTS (
                    SELECT 1 FROM memberships
                    WHERE memberships.actor_id = actors.id
                      AND memberships.tenant_id = actors.tenant_id
                      AND memberships.active
                )
            );
        DROP POLICY IF EXISTS memberships_tenant_isolation ON memberships;
        CREATE POLICY memberships_tenant_isolation ON memberships
            FOR SELECT TO app_user
            USING (
                actor_id = app_context_actor_id()
                AND tenant_id = app_context_tenant_id()
                AND active
            );
        DROP POLICY IF EXISTS actor_nodes_tenant_isolation ON actor_nodes;
        CREATE POLICY actor_nodes_tenant_isolation ON actor_nodes
            FOR SELECT TO app_user
            USING (
                actor_id = app_context_actor_id()
                AND tenant_id = app_context_tenant_id()
                AND EXISTS (
                    SELECT 1 FROM memberships
                    WHERE memberships.actor_id = actor_nodes.actor_id
                      AND memberships.tenant_id = actor_nodes.tenant_id
                      AND memberships.active
                )
            );
        DROP POLICY IF EXISTS membership_nodes_tenant_isolation ON membership_nodes;
        CREATE POLICY membership_nodes_tenant_isolation ON membership_nodes
            FOR SELECT TO app_user
            USING (
                actor_id = app_context_actor_id()
                AND tenant_id = app_context_tenant_id()
                AND EXISTS (
                    SELECT 1 FROM memberships
                    WHERE memberships.actor_id = membership_nodes.actor_id
                      AND memberships.tenant_id = membership_nodes.tenant_id
                      AND memberships.active
                )
            );
        DROP POLICY IF EXISTS sessions_tenant_isolation ON sessions;
        CREATE POLICY sessions_tenant_isolation ON sessions
            FOR SELECT TO app_user
            USING (
                actor_id = app_context_actor_id()
                AND tenant_id = app_context_tenant_id()
                AND EXISTS (
                    SELECT 1 FROM memberships
                    WHERE memberships.actor_id = sessions.actor_id
                      AND memberships.tenant_id = sessions.tenant_id
                      AND memberships.active
                )
            );

        DROP POLICY IF EXISTS people_tenant_isolation ON people;
        CREATE POLICY people_tenant_isolation ON people
            FOR SELECT TO app_user
            USING (
                tenant_id = app_context_tenant_id()
                AND (
                    EXISTS (
                        SELECT 1 FROM memberships
                        WHERE memberships.actor_id = app_context_actor_id()
                          AND memberships.tenant_id = people.tenant_id
                          AND memberships.active
                          AND memberships.role_id = 'tenant_admin'
                    )
                    OR EXISTS (
                        SELECT 1
                        FROM actor_nodes
                        JOIN memberships
                          ON memberships.actor_id = actor_nodes.actor_id
                         AND memberships.tenant_id = actor_nodes.tenant_id
                        WHERE actor_nodes.actor_id = app_context_actor_id()
                          AND actor_nodes.tenant_id = people.tenant_id
                          AND actor_nodes.node_id = people.node_id
                          AND memberships.active
                    )
                )
            );

        DROP POLICY IF EXISTS tenants_tenant_isolation ON tenants;
        CREATE POLICY tenants_tenant_isolation ON tenants
            FOR SELECT TO app_user
            USING (
                id = app_context_tenant_id()
                AND EXISTS (
                    SELECT 1 FROM memberships
                        WHERE memberships.actor_id = app_context_actor_id()
                      AND memberships.tenant_id = tenants.id
                      AND memberships.active
                )
            );

        DROP POLICY IF EXISTS organization_nodes_tenant_isolation ON organization_nodes;
        CREATE POLICY organization_nodes_tenant_isolation ON organization_nodes
            FOR SELECT TO app_user
            USING (
                tenant_id = app_context_tenant_id()
                AND (
                    EXISTS (
                        SELECT 1 FROM memberships
                        WHERE memberships.actor_id = app_context_actor_id()
                          AND memberships.tenant_id = organization_nodes.tenant_id
                          AND memberships.active
                          AND memberships.role_id = 'tenant_admin'
                    )
                    OR EXISTS (
                        SELECT 1
                        FROM actor_nodes
                        JOIN memberships
                          ON memberships.actor_id = actor_nodes.actor_id
                         AND memberships.tenant_id = actor_nodes.tenant_id
                        WHERE actor_nodes.actor_id = app_context_actor_id()
                          AND actor_nodes.tenant_id = organization_nodes.tenant_id
                          AND actor_nodes.node_id = organization_nodes.id
                          AND memberships.active
                    )
                )
            );
        """
    )


def downgrade() -> None:
    """Refuse a downgrade that would misrepresent the tenant-scope baseline.

    `db/init/001_schema.sql` owns the composite tenant constraints and RLS
    policies for the synthetic baseline. Removing them during a migration
    downgrade would weaken the database and make the checked-in ORM contract
    invalid, so this revision fails explicitly and leaves the revision intact.
    """

    raise RuntimeError(
        "002_tenant_scope_integrity cannot be downgraded safely because the "
        "checked-in synthetic baseline owns the tenant-scope security contract; "
        "recreate the disposable database instead"
    )
