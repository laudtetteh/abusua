CREATE ROLE app_user LOGIN PASSWORD 'app-spike-only';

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
    parent_id text REFERENCES organization_nodes(id)
);

CREATE TABLE people (
    id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenants(id),
    node_id text NOT NULL REFERENCES organization_nodes(id),
    name text NOT NULL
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
    node_id text NOT NULL REFERENCES organization_nodes(id),
    PRIMARY KEY (actor_id, node_id)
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

INSERT INTO actor_nodes VALUES
    ('a_p_branch_a', 'n_p_branch_a'),
    ('a_p_branch_b', 'n_p_branch_b');

GRANT USAGE ON SCHEMA public TO app_user;
GRANT USAGE, CREATE ON SCHEMA public TO spike_admin;
ALTER SCHEMA public OWNER TO spike_admin;
GRANT SELECT ON users, tenants, roles, organization_nodes, people, actors, memberships, actor_nodes, sessions TO app_user;

ALTER TABLE people ENABLE ROW LEVEL SECURITY;
ALTER TABLE people FORCE ROW LEVEL SECURITY;
CREATE POLICY people_tenant_isolation ON people
    FOR SELECT TO app_user
    USING (
        tenant_id = current_setting('app.tenant_id', true)
        AND (
            EXISTS (
                SELECT 1 FROM memberships
                JOIN actors ON actors.id = memberships.actor_id
                WHERE memberships.actor_id = current_setting('app.actor_id', true)
                  AND memberships.tenant_id = people.tenant_id
                  AND memberships.active
                  AND memberships.role_id = 'tenant_admin'
            )
            OR EXISTS (
                SELECT 1 FROM actor_nodes
                WHERE actor_nodes.actor_id = current_setting('app.actor_id', true)
                  AND actor_nodes.node_id = people.node_id
            )
        )
    );
