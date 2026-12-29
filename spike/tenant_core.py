"""Deterministic tenant and scope primitives for the architecture spike.

This module is deliberately small and dependency-free. It is evidence for the
domain invariants, not a production persistence or authorization subsystem.
"""

from dataclasses import dataclass, field
from typing import Dict, FrozenSet, Iterable, List, Optional, Tuple


@dataclass(frozen=True)
class Tenant:
    id: str
    name: str
    node_label: str


@dataclass(frozen=True)
class OrganizationNode:
    id: str
    tenant_id: str
    name: str
    parent_id: Optional[str] = None


@dataclass(frozen=True)
class Actor:
    id: str
    tenant_id: str
    role: str
    tenant_node_ids: FrozenSet[str]
    allowed_node_ids: FrozenSet[str]
    _authority: object = field(default=None, repr=False, compare=False)


# The spike has a finite, server-owned synthetic directory. Unknown tenants and
# nodes fail closed here; a persistent implementation must replace this with a
# repository-backed tenant directory before constructing an Actor.
SYNTHETIC_TENANT_NODE_IDS = {
    "t_methodist": frozenset({"n_m_society", "n_m_circuit"}),
    "t_pentecostal": frozenset({"n_p_branch_a", "n_p_branch_b"}),
    "t_association": frozenset({"n_c_chapter"}),
}

SYNTHETIC_ACTOR_SCOPES = {
    "a_m_admin": ("t_methodist", "tenant_admin", frozenset({"n_m_society", "n_m_circuit"}), frozenset({"n_m_society", "n_m_circuit"})),
    "a_p_branch_a": ("t_pentecostal", "branch_lead", frozenset({"n_p_branch_a", "n_p_branch_b"}), frozenset({"n_p_branch_a"})),
    "a_p_branch_b": ("t_pentecostal", "branch_lead", frozenset({"n_p_branch_a", "n_p_branch_b"}), frozenset({"n_p_branch_b"})),
    "a_c_admin": ("t_association", "tenant_admin", frozenset({"n_c_chapter"}), frozenset({"n_c_chapter"})),
}
_SYNTHETIC_ACTOR_AUTHORITY = object()
_SYNTHETIC_AUTHORIZED_ACTORS: List[Actor] = []


@dataclass(frozen=True)
class Person:
    id: str
    tenant_id: str
    name: str
    node_id: str


class TenantRepository:
    """In-memory repository with explicit authorization at the read boundary."""

    def __init__(self, tenants: Iterable[Tenant], nodes: Iterable[OrganizationNode], people: Iterable[Person]):
        self.tenants = {tenant.id: tenant for tenant in tenants}
        self.nodes = {node.id: node for node in nodes}
        self.people = {person.id: person for person in people}

    def get_person(self, actor: Actor, person_id: str) -> Optional[Person]:
        person = self.people.get(person_id)
        if person is None or person.tenant_id != actor.tenant_id:
            return None
        node = self.nodes.get(person.node_id)
        if node is None or node.tenant_id != person.tenant_id:
            return None
        if not actor_can_access_node(actor, person.node_id):
            return None
        return person

    def export_people(self, actor: Actor) -> List[Dict[str, str]]:
        people = [
            person
            for person in self.people.values()
            if person.tenant_id == actor.tenant_id
            and self.nodes.get(person.node_id) is not None
            and self.nodes[person.node_id].tenant_id == person.tenant_id
            and actor_can_access_node(actor, person.node_id)
        ]
        return [
            {"id": person.id, "tenant_id": person.tenant_id, "name": person.name, "node_id": person.node_id}
            for person in sorted(people, key=lambda item: item.id)
        ]

    def export_people_for_nodes(self, actor: Actor, node_ids: set) -> List[Dict[str, str]]:
        allowed_nodes = {
            node_id for node_id in node_ids if actor_can_access_node(actor, node_id)
        }
        people = [
            person for person in self.people.values()
            if person.tenant_id == actor.tenant_id
            and person.node_id in allowed_nodes
            and self.nodes.get(person.node_id) is not None
            and self.nodes[person.node_id].tenant_id == person.tenant_id
        ]
        return [
            {"id": person.id, "tenant_id": person.tenant_id, "name": person.name, "node_id": person.node_id}
            for person in sorted(people, key=lambda item: item.id)
        ]


def actor_can_access_node(actor: Actor, node_id: str) -> bool:
    """Require both server-owned tenant membership and delegated node scope."""

    known_tenant_nodes = SYNTHETIC_TENANT_NODE_IDS.get(actor.tenant_id, frozenset())
    return (
        is_server_authorized_actor(actor)
        and node_id in known_tenant_nodes
        and node_id in actor.tenant_node_ids
        and node_id in actor.allowed_node_ids
    )


def is_server_authorized_actor(actor: Actor) -> bool:
    """Accept only an identity issued by the synthetic server boundary."""

    expected_scope = SYNTHETIC_ACTOR_SCOPES.get(actor.id)
    return (
        expected_scope is not None
        and any(candidate is actor for candidate in _SYNTHETIC_AUTHORIZED_ACTORS)
        and actor._authority is _SYNTHETIC_ACTOR_AUTHORITY
        and (actor.tenant_id, actor.role, actor.tenant_node_ids, actor.allowed_node_ids) == expected_scope
    )


def synthetic_fixture() -> Tuple[TenantRepository, Dict[str, Actor]]:
    tenants = [
        Tenant("t_methodist", "Methodist Ghana", "society"),
        Tenant("t_pentecostal", "Pentecostal Ghana", "branch"),
        Tenant("t_association", "Community Association", "chapter"),
    ]
    nodes = [
        OrganizationNode("n_m_society", "t_methodist", "Accra Society"),
        OrganizationNode("n_m_circuit", "t_methodist", "Accra Circuit", "n_m_society"),
        OrganizationNode("n_p_branch_a", "t_pentecostal", "Accra Branch A"),
        OrganizationNode("n_p_branch_b", "t_pentecostal", "Accra Branch B"),
        OrganizationNode("n_c_chapter", "t_association", "Accra Chapter"),
    ]
    people = [
        Person("p_m_ama", "t_methodist", "Ama Mensah", "n_m_circuit"),
        Person("p_m_kojo", "t_methodist", "Kojo Mensah", "n_m_society"),
        Person("p_p_ama", "t_pentecostal", "Ama Mensah", "n_p_branch_a"),
        Person("p_p_efua", "t_pentecostal", "Efua Boateng", "n_p_branch_b"),
        Person("p_c_ama", "t_association", "Ama Mensah", "n_c_chapter"),
    ]
    actors = {
        "methodist_admin": Actor(
            "a_m_admin", "t_methodist", "tenant_admin",
            SYNTHETIC_TENANT_NODE_IDS["t_methodist"],
            frozenset({"n_m_society", "n_m_circuit"}),
            _SYNTHETIC_ACTOR_AUTHORITY,
        ),
        "pentecostal_branch_a": Actor(
            "a_p_branch_a", "t_pentecostal", "branch_lead",
            SYNTHETIC_TENANT_NODE_IDS["t_pentecostal"],
            frozenset({"n_p_branch_a"}),
            _SYNTHETIC_ACTOR_AUTHORITY,
        ),
        "pentecostal_branch_b": Actor(
            "a_p_branch_b", "t_pentecostal", "branch_lead",
            SYNTHETIC_TENANT_NODE_IDS["t_pentecostal"],
            frozenset({"n_p_branch_b"}),
            _SYNTHETIC_ACTOR_AUTHORITY,
        ),
        "association_admin": Actor(
            "a_c_admin", "t_association", "tenant_admin",
            SYNTHETIC_TENANT_NODE_IDS["t_association"],
            frozenset({"n_c_chapter"}),
            _SYNTHETIC_ACTOR_AUTHORITY,
        ),
    }
    _SYNTHETIC_AUTHORIZED_ACTORS.extend(actors.values())
    return TenantRepository(tenants, nodes, people), actors
