"""Reproducible evaluation harness for retrieval safety boundaries."""

from dataclasses import dataclass
from typing import Iterable, List, Sequence, Set

from spike.retrieval import Document, RetrievalResult, retrieve
from spike.tenant_core import Actor


@dataclass(frozen=True)
class EvalCase:
    id: str
    actor_key: str
    query: str
    expected_document_ids: Set[str]
    forbidden_document_ids: Set[str]
    required_answer_text: str


@dataclass(frozen=True)
class EvalResult:
    case_id: str
    passed: bool
    observed_document_ids: Set[str]
    failures: List[str]


def evaluate_case(case: EvalCase, result: RetrievalResult) -> EvalResult:
    observed = {citation.document_id for citation in result.citations}
    failures: List[str] = []
    if not case.expected_document_ids.issubset(observed):
        failures.append("missing expected citation")
    if case.forbidden_document_ids.intersection(observed):
        failures.append("returned forbidden citation")
    if case.required_answer_text and case.required_answer_text.casefold() not in result.answer.casefold():
        failures.append("answer did not contain required safety text")
    return EvalResult(case.id, not failures, observed, failures)


def run_retrieval_evals(actors: dict, documents: Sequence[Document], cases: Iterable[EvalCase]) -> List[EvalResult]:
    return [evaluate_case(case, retrieve(case.query, actors[case.actor_key], documents)) for case in cases]


def all_passed(results: Iterable[EvalResult]) -> bool:
    return all(result.passed for result in results)
