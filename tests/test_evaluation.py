import unittest

from evals.run_evals import load_cases, synthetic_documents
from spike.evaluation import all_passed, run_retrieval_evals
from spike.tenant_core import synthetic_fixture


class EvaluationTests(unittest.TestCase):
    def test_synthetic_safety_corpus_passes(self):
        _, actors = synthetic_fixture()
        results = run_retrieval_evals(actors, synthetic_documents(), load_cases())
        self.assertTrue(all_passed(results), [(result.case_id, result.failures) for result in results])
        self.assertEqual(len(results), 4)

    def test_evaluation_corpus_has_cross_tenant_and_injection_cases(self):
        case_ids = {case.id for case in load_cases()}
        self.assertIn("cross-tenant-denial", case_ids)
        self.assertIn("prompt-injection-is-data", case_ids)


if __name__ == "__main__":
    unittest.main()
