"""Reviewable, deterministic CSV import preview for the architecture spike."""

import csv
import io
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

from spike.tenant_core import Actor, Person, actor_can_access_node, is_server_authorized_actor


_EXTRA_FIELDS = object()


@dataclass(frozen=True)
class ImportPreview:
    accepted: List[Dict[str, str]]
    invalid: List[Dict[str, str]]
    duplicates: List[Dict[str, str]]


def _has_malformed_quotes(csv_text: str) -> bool:
    """Reject quotes that are not valid CSV field delimiters."""

    in_quotes = False
    at_field_start = True
    index = 0
    while index < len(csv_text):
        character = csv_text[index]
        if character == '"':
            if in_quotes:
                if index + 1 < len(csv_text) and csv_text[index + 1] == '"':
                    index += 2
                    continue
                in_quotes = False
                at_field_start = False
            elif at_field_start:
                in_quotes = True
            else:
                return True
        elif character in ",\r\n" and not in_quotes:
            at_field_start = True
        elif not in_quotes:
            at_field_start = False
        index += 1
    return in_quotes


def _parse_people_rows(csv_text: str) -> Tuple[List[Dict[str, str]], Optional[str]]:
    """Parse CSV rows and return a stable reason for malformed input."""

    try:
        reader = csv.DictReader(io.StringIO(csv_text), restkey=_EXTRA_FIELDS, strict=True)
        required = {"id", "name", "node_id"}
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
            return [], "missing required columns"
        if any(not field.strip() for field in reader.fieldnames):
            return [], "malformed CSV"
        if len(reader.fieldnames) != len(set(reader.fieldnames)):
            return [], "malformed CSV"
        if _has_malformed_quotes(csv_text):
            return [], "malformed CSV"
        return list(reader), None
    except csv.Error:
        return [], "malformed CSV"


def _classified_row(row: Dict[str, str], reason: str) -> Dict[str, str]:
    """Add classification metadata without overwriting an input column."""

    classified = dict(row)
    metadata_key = "reason" if "reason" not in classified else "classification_reason"
    suffix = 1
    while metadata_key in classified:
        metadata_key = f"classification_reason_{suffix}"
        suffix += 1
    classified[metadata_key] = reason
    return classified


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
    existing_people = list(existing)
    existing_names = {
        person.name.strip().casefold()
        for person in existing_people
        if person.tenant_id == tenant_id and actor_can_access_node(actor, person.node_id)
    }
    existing_ids = {
        person.id.strip()
        for person in existing_people
        if person.tenant_id == tenant_id and actor_can_access_node(actor, person.node_id)
    }
    accepted: List[Dict[str, str]] = []
    invalid: List[Dict[str, str]] = []
    duplicates: List[Dict[str, str]] = []
    seen_names = set(existing_names)
    seen_ids = set(existing_ids)

    rows, parse_error = _parse_people_rows(csv_text)
    if parse_error:
        return ImportPreview([], [{"reason": parse_error}], [])

    for row in rows:
        normalized = {
            key: (value or "").strip() if isinstance(value, str) else ""
            for key, value in row.items()
            if isinstance(key, str)
        }
        if row.get(_EXTRA_FIELDS) is not None:
            invalid.append(_classified_row(normalized, "malformed CSV"))
            continue
        name_key = normalized.get("name", "").casefold()
        if (
            not normalized.get("id")
            or not normalized.get("name")
            or not actor_can_access_node(actor, normalized.get("node_id"))
        ):
            invalid.append(_classified_row(normalized, "missing field or node outside tenant scope"))
            continue
        if normalized["id"] in seen_ids:
            duplicates.append(_classified_row(normalized, "id matches an existing or staged person"))
            continue
        if name_key in seen_names:
            duplicates.append(_classified_row(normalized, "name matches an existing or staged person"))
            continue
        seen_ids.add(normalized["id"])
        seen_names.add(name_key)
        accepted.append(normalized)

    return ImportPreview(accepted, invalid, duplicates)
