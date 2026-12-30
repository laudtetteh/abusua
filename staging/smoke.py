"""Disposable, provider-free staging smoke for the architecture spike."""

from evals.run_evals import load_cases, synthetic_documents
from spike.evaluation import all_passed, run_retrieval_evals
from spike.import_preview import preview_people_csv
from spike.model_boundary import ToolProposal, validate_tool_proposal
from spike.report_actions import AuditLog, approve_export, execute_people_export, plan_people_report
from spike.tenant_core import synthetic_fixture


def run() -> dict:
    repository, actors = synthetic_fixture()
    methodist = actors["methodist_admin"]
    authoritative_people = repository.people.values()
    import_result = preview_people_csv(
        "id,name,node_id\nnew,New Person,n_m_circuit\nbad,,n_m_circuit\n",
        methodist.tenant_id,
        {"n_m_society", "n_m_circuit"},
        authoritative_people,
    )
    report = plan_people_report("show people", methodist, ["n_m_society", "n_m_circuit"])
    audit = AuditLog()
    exported = execute_people_export(report, approve_export(report, methodist, repository), methodist, repository, audit, "staging-smoke")
    evaluations = run_retrieval_evals(actors, synthetic_documents(), load_cases())
    validate_tool_proposal(
        ToolProposal("preview_people_report", methodist.tenant_id, methodist.id, {"n_m_society"}, False),
        methodist,
        repository,
    )
    return {
        "import_accepted": len(import_result.accepted),
        "import_invalid": len(import_result.invalid),
        "exported": len(exported),
        "audit_events": len(audit.events),
        "evaluations_passed": all_passed(evaluations),
    }


if __name__ == "__main__":
    print(run())
