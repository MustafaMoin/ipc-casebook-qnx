from copy import deepcopy
import unittest

from ipc_casebook.engine import analyze_capture, compare_analyses
from ipc_casebook.examples import get_example, list_examples


class ExampleTests(unittest.TestCase):
    def test_catalog_has_six_named_cases(self):
        self.assertEqual({row["id"] for row in list_examples()},
                         {"healthy", "baseline", "candidate", "incomplete", "mismatch", "dropped-work"})

    def test_catalog_and_examples_return_independent_objects(self):
        a = list_examples()
        a[0]["title"] = "changed"
        self.assertNotEqual(a, list_examples())
        c = get_example("candidate")
        c["events"].clear()
        self.assertTrue(get_example("candidate")["events"])

    def test_every_case_is_explicitly_synthetic(self):
        for row in list_examples():
            with self.subTest(example=row["id"]):
                c = get_example(row["id"])
                self.assertEqual(c["manifest"]["source_kind"], "synthetic_fixture")
                self.assertFalse(c["manifest"]["target_execution_verified"])
                self.assertTrue(all(e["attributes"]["synthetic"] for e in c["events"]))

    def test_expected_diagnostic_outcomes(self):
        expected = {"healthy": ("pass", "pass"), "baseline": ("fail", "pass"),
                    "candidate": ("pass", "pass"), "incomplete": ("inconclusive", "inconclusive"),
                    "mismatch": ("pass", "pass"), "dropped-work": ("fail", "pass")}
        for name, (summary, quality) in expected.items():
            with self.subTest(name=name):
                a = analyze_capture(get_example(name))
                self.assertEqual(a["summary"]["state"], summary)
                self.assertEqual(a["quality"]["state"], quality)

    def test_baseline_candidate_retain_same_response_and_work_ids(self):
        a, b = get_example("baseline"), get_example("candidate")
        self.assertEqual(a["responses"], b["responses"])
        self.assertEqual(a["telemetry"]["expected_ids"], b["telemetry"]["expected_ids"])
        self.assertEqual(compare_analyses(analyze_capture(a), analyze_capture(b))["state"], "pass")

    def test_fixture_outputs_are_repeatable(self):
        self.assertEqual(get_example("baseline"), get_example("baseline"))
        self.assertEqual(get_example("dropped_work"), get_example("dropped-work"))

    def test_unknown_id_is_not_a_path_lookup(self):
        with self.assertRaises(KeyError):
            get_example("../../etc/passwd")


if __name__ == "__main__":
    unittest.main()
