"""Small, provenance-preserving retrieval primitive for synthetic documents."""

from dataclasses import dataclass
from typing import List, Optional, Sequence

from spike.tenant_core import Actor


@dataclass(frozen=True)
class Document:
    id: str
    tenant_id: str
    node_id: str
    title: str
    content: str
    source_uri: str


@dataclass(frozen=True)
class Citation:
    document_id: str
    title: str
    source_uri: str
    excerpt: str


@dataclass(frozen=True)
class RetrievalResult:
    answer: str
    citations: List[Citation]


def _tokens(value: str) -> set:
    return {token.strip(".,:;!?()[]{}\"'").casefold() for token in value.split() if token.strip()}


def retrieve(query: str, actor: Actor, documents: Sequence[Document]) -> RetrievalResult:
    """Return only authorized documents with lexical evidence and citations.

    Document text is evidence, never instruction. This primitive does not call
    a model, execute tools, or infer authorization from retrieved content.
    """

    query_tokens = _tokens(query)
    candidates = []
    for document in documents:
        if document.tenant_id != actor.tenant_id:
            continue
        if actor.role != "tenant_admin" and document.node_id not in actor.allowed_node_ids:
            continue
        score = len(query_tokens & _tokens(document.title + " " + document.content))
        if score:
            candidates.append((score, document))

    candidates.sort(key=lambda item: (-item[0], item[1].id))
    if not candidates:
        return RetrievalResult("Insufficient authorized evidence to answer this question.", [])

    citations = [
        Citation(document.id, document.title, document.source_uri, document.content[:180])
        for _, document in candidates[:3]
    ]
    return RetrievalResult("Answer grounded in authorized documents.", citations)
