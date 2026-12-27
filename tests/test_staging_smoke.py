import unittest

from staging.smoke import run


class StagingSmokeTests(unittest.TestCase):
    def test_disposable_staging_smoke_is_provider_free_and_complete(self):
        result = run()
        self.assertEqual(result["import_accepted"], 1)
        self.assertEqual(result["import_invalid"], 1)
        self.assertEqual(result["exported"], 2)
        self.assertEqual(result["audit_events"], 1)
        self.assertTrue(result["evaluations_passed"])


if __name__ == "__main__":
    unittest.main()
