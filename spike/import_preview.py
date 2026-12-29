"""Reviewable, deterministic CSV import preview for the architecture spike."""

import csv
import io
from dataclasses import dataclass
from typing import Dict, Iterable, List

from spike.tenant_core import Actor, Person, actor_can_access_node, is_server_authorized_actor


@dataclass(frozen=True)
class ImportPreview:
    accepted: List[Dict[str, str]]
    invalid: List[Dict[str, str]]
    duplicates: List[Dict[str, str]]


def preview_people_csv(
    csv_text: str,
    actor: Actor,
    existing: Iterable[Person],
) -> ImportPreview:
    """Parse and classify rows without mutating records.

    Tenant and node scope come from server-owned actor and tenant directories.
    The caller cannot supply or relabel either boundary to widen access.
    """

    if not is_server_authorized_actor(actor):
        return ImportPreview([], [{"reason": "unauthorized actor"}], [])

    tenant_id = actor.tenant_id
    existing_names = {
        person.name.strip().casefold()
        for person in existing
        if (
            person.tenant_id == tenant_id
            and actor_can_access_node(actor, person.node_id)
        )
    }
    accepted: List[Dict[str, str]] = []
    invalid: List[Dict[str, str]] = []
    duplicates: List[Dict[str, str]] = []
    seen_names = set(existing_names)

    reader = csv.DictReader(io.StringIO(csv_text))
    required = {"id", "name", "node_id"}
    if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
        return ImportPreview([], [{"reason": "missing required columns"}], [])

    for row in reader:
        normalized = {key: (value or "").strip() for key, value in row.items() if key}
        name_key = normalized.get("name", "").casefold()
        if (
            not normalized.get("id")
            or not normalized.get("name")
            or not actor_can_access_node(actor, normalized.get("node_id"))
        ):
            invalid.append(dict(normalized, reason="missing field or node outside tenant scope"))
            continue
        if name_key in seen_names:
            duplicates.append(dict(normalized, reason="name matches an existing or staged person"))
            continue
        seen_names.add(name_key)
        accepted.append(normalized)

    return ImportPreview(accepted, invalid, duplicates)
