CREATE ROLE app_user NOLOGIN;

CREATE TABLE users (
    id text PRIMARY KEY,
    subject text NOT NULL UNIQUE
);

CREATE TABLE tenants (
    id text PRIMARY KEY,
    name text NOT NULL,
    node_label text NOT NULL
);

CREATE TABLE roles (
    id text PRIMARY KEY,
    name text NOT NULL UNIQUE
);

CREATE TABLE organization_nodes (
    id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenants(id),
    name text NOT NULL,
    parent_id text,
    CONSTRAINT organization_nodes_id_tenant_key UNIQUE (id, tenant_id),
    CONSTRAINT organization_nodes_parent_tenant_fkey
        FOREIGN KEY (parent_id, tenant_id) REFERENCES organization_nodes(id, tenant_id)
);

CREATE TABLE people (
    id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenants(id),
    node_id text NOT NULL,
    name text NOT NULL,
    CONSTRAINT people_node_tenant_fkey
        FOREIGN KEY (node_id, tenant_id) REFERENCES organization_nodes(id, tenant_id)
);

CREATE TABLE actors (
    id text PRIMARY KEY,
    user_id text NOT NULL REFERENCES users(id),
    tenant_id text NOT NULL REFERENCES tenants(id),
    role text NOT NULL,
    display_name text NOT NULL,
    UNIQUE (id, tenant_id),
    UNIQUE (id, user_id)
);

CREATE TABLE memberships (
    actor_id text NOT NULL REFERENCES actors(id),
    tenant_id text NOT NULL REFERENCES tenants(id),
    role_id text NOT NULL REFERENCES roles(id),
    active boolean NOT NULL DEFAULT true,
    PRIMARY KEY (actor_id, tenant_id),
    FOREIGN KEY (actor_id, tenant_id) REFERENCES actors(id, tenant_id)
);

CREATE TABLE membership_nodes (
    actor_id text NOT NULL,
    tenant_id text NOT NULL,
    node_id text NOT NULL,
    PRIMARY KEY (actor_id, tenant_id, node_id),
    CONSTRAINT membership_nodes_actor_tenant_fkey
        FOREIGN KEY (actor_id, tenant_id) REFERENCES memberships(actor_id, tenant_id),
    CONSTRAINT membership_nodes_node_tenant_fkey
        FOREIGN KEY (node_id, tenant_id) REFERENCES organization_nodes(id, tenant_id)
);

CREATE TABLE sessions (
    id text PRIMARY KEY,
    user_id text NOT NULL REFERENCES users(id),
    actor_id text NOT NULL REFERENCES actors(id),
    tenant_id text NOT NULL REFERENCES tenants(id),
    token_hash text NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    FOREIGN KEY (actor_id, tenant_id) REFERENCES actors(id, tenant_id),
    FOREIGN KEY (actor_id, user_id) REFERENCES actors(id, user_id)
);

CREATE TABLE actor_nodes (
    actor_id text NOT NULL REFERENCES actors(id),
    tenant_id text NOT NULL REFERENCES tenants(id),
    node_id text NOT NULL,
    CONSTRAINT actor_nodes_actor_tenant_fkey
        FOREIGN KEY (actor_id, tenant_id) REFERENCES actors(id, tenant_id),
    CONSTRAINT actor_nodes_node_tenant_fkey
        FOREIGN KEY (node_id, tenant_id) REFERENCES organization_nodes(id, tenant_id),
    PRIMARY KEY (actor_id, tenant_id, node_id)
);

CREATE TABLE app_request_context (
    backend_pid integer PRIMARY KEY,
    tenant_id text NOT NULL,
    actor_id text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE TABLE app_context_secret (
    id boolean PRIMARY KEY DEFAULT true CHECK (id),
    secret text NOT NULL
);
INSERT INTO tenants VALUES
    ('t_methodist', 'Methodist Ghana', 'society'),
    ('t_pentecostal', 'Pentecostal Ghana', 'branch'),
    ('t_association', 'Community Association', 'chapter');

INSERT INTO users VALUES
    ('u_methodist_admin', 'synthetic:methodist-admin'),
    ('u_pentecostal_lead', 'synthetic:pentecostal-lead'),
    ('u_association_admin', 'synthetic:association-admin');

INSERT INTO roles VALUES
    ('tenant_admin', 'Tenant administrator'),
    ('branch_lead', 'Organization branch lead');

INSERT INTO organization_nodes VALUES
    ('n_m_society', 't_methodist', 'Accra Society', NULL),
    ('n_m_circuit', 't_methodist', 'Accra Circuit', 'n_m_society'),
    ('n_p_branch_a', 't_pentecostal', 'Accra Branch A', NULL),
    ('n_p_branch_b', 't_pentecostal', 'Accra Branch B', NULL),
    ('n_c_chapter', 't_association', 'Accra Chapter', NULL);

INSERT INTO people VALUES
    ('p_m_ama', 't_methodist', 'n_m_circuit', 'Ama Mensah'),
    ('p_m_kojo', 't_methodist', 'n_m_society', 'Kojo Mensah'),
    ('p_p_ama', 't_pentecostal', 'n_p_branch_a', 'Ama Mensah'),
    ('p_p_efua', 't_pentecostal', 'n_p_branch_b', 'Efua Boateng'),
    ('p_c_ama', 't_association', 'n_c_chapter', 'Ama Mensah');

INSERT INTO actors VALUES
    ('a_m_admin', 'u_methodist_admin', 't_methodist', 'tenant_admin', 'Methodist administrator'),
    ('a_p_branch_a', 'u_pentecostal_lead', 't_pentecostal', 'branch_lead', 'Pentecostal branch lead'),
    ('a_p_branch_b', 'u_pentecostal_lead', 't_pentecostal', 'branch_lead', 'Pentecostal branch lead B'),
    ('a_c_admin', 'u_association_admin', 't_association', 'tenant_admin', 'Association administrator');

INSERT INTO memberships VALUES
    ('a_m_admin', 't_methodist', 'tenant_admin', true),
    ('a_p_branch_a', 't_pentecostal', 'branch_lead', true),
    ('a_p_branch_b', 't_pentecostal', 'branch_lead', true),
    ('a_c_admin', 't_association', 'tenant_admin', true);

INSERT INTO membership_nodes VALUES
    ('a_p_branch_a', 't_pentecostal', 'n_p_branch_a'),
    ('a_p_branch_b', 't_pentecostal', 'n_p_branch_b');

INSERT INTO actor_nodes VALUES
    ('a_p_branch_a', 't_pentecostal', 'n_p_branch_a'),
    ('a_p_branch_b', 't_pentecostal', 'n_p_branch_b');

CREATE OR REPLACE FUNCTION set_app_context(request_tenant_id text, request_actor_id text, request_proof text)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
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
RETURNS void
LANGUAGE sql
SECURITY DEFINER
SET search_path = public
AS $$
    DELETE FROM app_request_context WHERE backend_pid = pg_backend_pid();
$$;

CREATE OR REPLACE FUNCTION app_context_tenant_id()
RETURNS text
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT tenant_id FROM app_request_context WHERE backend_pid = pg_backend_pid();
$$;

CREATE OR REPLACE FUNCTION app_context_actor_id()
RETURNS text
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT actor_id FROM app_request_context WHERE backend_pid = pg_backend_pid();
$$;

GRANT USAGE ON SCHEMA public TO app_user;
GRANT USAGE, CREATE ON SCHEMA public TO spike_admin;
ALTER SCHEMA public OWNER TO spike_admin;
GRANT SELECT ON users, tenants, roles, organization_nodes, people, actors, memberships, membership_nodes, actor_nodes, sessions TO app_user;
REVOKE ALL ON app_request_context FROM PUBLIC, app_user;
REVOKE ALL ON app_context_secret FROM PUBLIC, app_user;
REVOKE ALL ON FUNCTION set_app_context(text, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION clear_app_context() FROM PUBLIC;
REVOKE ALL ON FUNCTION app_context_tenant_id() FROM PUBLIC;
REVOKE ALL ON FUNCTION app_context_actor_id() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION set_app_context(text, text, text), clear_app_context(), app_context_tenant_id(), app_context_actor_id() TO app_user;

ALTER TABLE people ENABLE ROW LEVEL SECURITY;
ALTER TABLE people FORCE ROW LEVEL SECURITY;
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
CREATE POLICY people_tenant_isolation ON people
    FOR SELECT TO app_user
    USING (
        tenant_id = app_context_tenant_id()
        AND (
            EXISTS (
                SELECT 1 FROM memberships
                JOIN actors ON actors.id = memberships.actor_id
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

CREATE POLICY memberships_tenant_isolation ON memberships
    FOR SELECT TO app_user
    USING (
        actor_id = app_context_actor_id()
        AND tenant_id = app_context_tenant_id()
        AND active
    );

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
