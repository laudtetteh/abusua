CREATE ROLE app_user LOGIN PASSWORD 'app-spike-only';

CREATE TABLE tenants (
    id text PRIMARY KEY,
    name text NOT NULL,
    node_label text NOT NULL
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
    tenant_id text NOT NULL REFERENCES tenants(id),
    role text NOT NULL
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
    ('a_m_admin', 't_methodist', 'tenant_admin'),
    ('a_p_branch_a', 't_pentecostal', 'branch_lead'),
    ('a_p_branch_b', 't_pentecostal', 'branch_lead'),
    ('a_c_admin', 't_association', 'tenant_admin');

INSERT INTO actor_nodes VALUES
    ('a_p_branch_a', 'n_p_branch_a'),
    ('a_p_branch_b', 'n_p_branch_b');

GRANT USAGE ON SCHEMA public TO app_user;
GRANT SELECT ON tenants, organization_nodes, people, actors, actor_nodes TO app_user;

ALTER TABLE people ENABLE ROW LEVEL SECURITY;
ALTER TABLE people FORCE ROW LEVEL SECURITY;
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
