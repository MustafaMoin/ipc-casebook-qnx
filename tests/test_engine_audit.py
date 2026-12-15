"""Regressions reproduced during the independent engine v2 audit."""
from copy import deepcopy
from fractions import Fraction
import unittest

from ipc_casebook.engine import (
    CaptureError, ENGINE_VERSION, MAX_ISSUES, MAX_JSON_DEPTH,
    analyze_capture, compare_analyses,
)
from ipc_casebook.examples import get_example
from tests.test_engine import add_child, codes, make_capture


class ExactPolicyAuditTests(unittest.TestCase):
    def test_decimal_tolerance_beyond_24_places_does_not_create_regression(self):
        relative = "0.3333333333333333333333333334"
        baseline = analyze_capture(make_capture([3]))
        candidate = analyze_capture(make_capture([4], run_id="candidate"))
        result = compare_analyses(baseline, candidate, {
            "absolute_tolerance_ns": "0", "relative_tolerance": relative})
        self.assertGreater(3 * Fraction(relative), 1)
        self.assertEqual(result["policy"]["relative_tolerance"], relative)
        self.assertFalse(result["timing"]["metric_regression"])
        self.assertEqual(result["timing"]["allowed_delta_ns"],
                         "1.0000000000000000000000000002")
        self.assertEqual(result["state"], "pass")

    def test_nested_threshold_beyond_24_places_is_not_truncated(self):
        capture = make_capture([100], origin=0)
        add_child(capture, "child", 11, 61)
        threshold = "0.5000000000000000000000000001"
        result = analyze_capture(capture, {"nested_min_ns": "0", "nested_share_threshold": threshold})
        self.assertEqual(result["requests"][0]["nested_share"], "0.5")
        self.assertEqual(result["policy"]["nested_share_threshold"], threshold)
        self.assertFalse(any(f["rule_id"] == "R002" for f in result["findings"]))

    def test_equivalent_decimal_strings_are_normalized_without_precision_loss(self):
        result = analyze_capture(make_capture(), {"relative_tolerance": "+000.01000000000000000000000000010"})
        self.assertEqual(result["policy"]["relative_tolerance"], "0.0100000000000000000000000001")


class InputBoundsAuditTests(unittest.TestCase):
    def test_unpaired_surrogate_is_a_controlled_error(self):
        for location in ("manifest", "attribute", "attribute_key", "policy"):
            with self.subTest(location=location):
                capture = make_capture()
                if location == "manifest":
                    capture["manifest"]["label"] = "\ud800"
                elif location == "attribute":
                    capture["events"][0]["attributes"]["note"] = "\udfff"
                elif location == "attribute_key":
                    capture["events"][0]["attributes"]["\ud800"] = 1
                else:
                    capture["policy"]["operation"] = "\ud800"
                with self.assertRaises(CaptureError):
                    analyze_capture(capture)

    def test_deep_json_is_rejected_before_deepcopy(self):
        capture = make_capture()
        nested = None
        for _ in range(600):
            nested = {"next": nested}
        capture["manifest"]["extra"] = nested
        with self.assertRaisesRegex(CaptureError, "nesting depth"):
            analyze_capture(capture)

    def test_json_nesting_limit_has_an_explicit_boundary(self):
        capture = make_capture()
        nested = None
        # The capture and manifest objects account for two container levels.
        for _ in range(MAX_JSON_DEPTH - 2):
            nested = {"next": nested}
        capture["manifest"]["extra"] = nested
        self.assertEqual(analyze_capture(capture)["summary"]["state"], "pass")
        capture["manifest"]["extra"] = {"next": nested}
        with self.assertRaisesRegex(CaptureError, "nesting depth"):
            analyze_capture(capture)

    def test_deep_valid_response_payload_can_still_be_compared(self):
        capture = make_capture()
        nested = None
        for _ in range(MAX_JSON_DEPTH - 3):
            nested = [nested]
        capture["responses"][0].update(expected=nested, actual=nested)
        next(e for e in capture["events"] if e["event_type"] == "ipc.send.return")["result"] = None
        analysis = analyze_capture(capture)
        self.assertEqual(compare_analyses(analysis, analysis)["state"], "pass")

    def test_cycles_have_a_controlled_error(self):
        capture = make_capture()
        capture["manifest"]["extra"] = capture
        with self.assertRaisesRegex(CaptureError, "acyclic"):
            analyze_capture(capture)

    def test_issue_display_limit_does_not_hide_incomplete_loss_accounting(self):
        capture = make_capture()
        capture["events"] = [None] * (MAX_ISSUES + 1) + capture["events"][:-1]
        result = analyze_capture(capture)
        self.assertGreater(result["quality"]["issue_count"], MAX_ISSUES)
        self.assertEqual(len(result["quality"]["issues"]), MAX_ISSUES + 1)
        self.assertIn("additional_issues", codes(result))
        self.assertFalse(result["quality"]["drop_count_complete"])


class RuntimeEvidenceAuditTests(unittest.TestCase):
    def test_explicit_event_failures_cannot_be_hidden_by_fast_root_requests(self):
        for kind in ("ipc.send.return", "ipc.receive.return", "ipc.reply.return",
                     "telemetry.enqueue", "telemetry.dequeue", "telemetry.complete"):
            for status in ("error", "timeout"):
                with self.subTest(kind=kind, status=status):
                    capture = get_example("candidate")
                    target = next(e for e in capture["events"] if e["event_type"] == kind
                                  and (kind != "ipc.send.return" or e.get("linked_request_id")))
                    target["status"] = status
                    result = analyze_capture(capture)
                    self.assertEqual(result["quality"]["state"], "pass")
                    self.assertEqual(result["summary"]["state"], "fail")
                    self.assertEqual(result["execution"]["state"], "fail")
                    self.assertIn(target["event_id"], [f["event_id"] for f in result["execution"]["failures"]])
                    if kind.startswith("telemetry."):
                        self.assertEqual(result["functional"]["telemetry"]["state"], "fail")
                    baseline = analyze_capture(get_example("baseline"))
                    self.assertEqual(compare_analyses(baseline, result)["state"], "fail")

    def test_one_malformed_status_field_cannot_hide_an_independent_failure(self):
        for status in ({"run_error": [], "interrupted": True},
                       {"run_error": True, "interrupted": []}):
            with self.subTest(status=status):
                capture = make_capture()
                capture["manifest"]["capture_status"] = status
                result = analyze_capture(capture)
                self.assertIn("capture_status", codes(result))
                self.assertEqual(result["execution"]["state"], "fail")
                self.assertEqual(result["summary"]["state"], "fail")

    def test_manifest_success_cannot_hide_envelope_failure(self):
        capture = make_capture()
        capture["manifest"]["capture_status"] = {"run_error": False, "interrupted": False}
        capture["capture_status"] = {"run_error": True, "interrupted": False}
        result = analyze_capture(capture)
        self.assertEqual(result["summary"]["state"], "fail")
        self.assertEqual(result["execution"]["failures"][0]["source"], "capture_status")

    def test_duplicate_status_metadata_is_counted_once(self):
        capture = make_capture()
        capture["manifest"]["capture_status"] = {"run_error": True, "interrupted": False}
        capture["capture_status"] = deepcopy(capture["manifest"]["capture_status"])
        self.assertEqual(analyze_capture(capture)["summary"]["runtime_errors"], 1)


class FunctionalEvidenceAuditTests(unittest.TestCase):
    def test_structured_result_is_compared_with_the_complete_response_object(self):
        capture = make_capture()
        payload = {"value": 1, "telemetry_accepted": 1}
        capture["responses"][0].update(expected=payload, actual=payload)
        target = next(e for e in capture["events"] if e["event_type"] == "ipc.send.return")
        target["result"] = deepcopy(payload)
        self.assertEqual(analyze_capture(capture)["functional"]["responses"]["state"], "pass")
        target["result"]["telemetry_accepted"] = 0
        self.assertEqual(analyze_capture(capture)["functional"]["responses"]["state"], "fail")

    def test_missing_stage_does_not_hide_an_observed_surplus_in_another_stage(self):
        capture = get_example("candidate")
        capture["events"] = [e for e in capture["events"] if not (
            e["event_type"] == "telemetry.complete" and e["work_item_id"] == "item001")]
        next(e for e in capture["events"] if e["event_type"] == "telemetry.enqueue")["work_item_id"] = "unexpected-item"
        result = analyze_capture(capture)
        self.assertEqual(result["quality"]["state"], "inconclusive")
        self.assertEqual(result["functional"]["telemetry"]["state"], "fail")
        self.assertEqual(result["summary"]["state"], "fail")

    def test_missing_event_evidence_alone_remains_inconclusive(self):
        capture = get_example("candidate")
        capture["events"] = [e for e in capture["events"] if not (
            e["event_type"] == "telemetry.complete" and e["work_item_id"] == "item001")]
        result = analyze_capture(capture)
        self.assertEqual(result["functional"]["telemetry"]["state"], "inconclusive")

    def test_changing_both_expected_and_actual_sink_payload_does_not_fake_preservation(self):
        baseline, candidate = get_example("baseline"), get_example("candidate")
        for capture in (baseline, candidate):
            capture["telemetry"]["sink_records"] = [
                {"work_item_id": item, "expected_value": i, "actual_value": i, "deliveries": 1}
                for i, item in enumerate(capture["telemetry"]["expected_ids"])]
        candidate["telemetry"]["sink_records"][0].update(expected_value=99, actual_value=99)
        result = compare_analyses(analyze_capture(baseline), analyze_capture(candidate))
        self.assertEqual(result["functional"]["telemetry"]["payload_comparison_state"], "fail")
        self.assertEqual(result["functional"]["telemetry"]["changed_payload_ids"], ["item001"])
        self.assertEqual(result["state"], "fail")


class ComparisonInputAuditTests(unittest.TestCase):
    def test_engine_versions_are_a_compatibility_requirement(self):
        baseline = analyze_capture(make_capture([10]))
        candidate = analyze_capture(make_capture([5], run_id="candidate"))
        self.assertEqual(candidate["engine_version"], ENGINE_VERSION)
        candidate["engine_version"] = "casebook.engine.v1"
        result = compare_analyses(baseline, candidate)
        self.assertFalse(result["comparable"])
        self.assertEqual(result["state"], "inconclusive")
        self.assertFalse(next(c for c in result["compatibility"] if c["field"] == "engine_version")["match"])

    def test_malformed_nested_analysis_fields_are_controlled_errors(self):
        baseline = analyze_capture(make_capture())
        mutations = [
            (("manifest", "target"), []),
            (("summary", "median_ns"), True),
            (("summary", "median_ns"), "NaN"),
            (("summary", "max_ns"), "-1"),
            (("summary", "budget_misses"), []),
            (("summary", "error_requests"), True),
            (("summary", "runtime_errors"), "0"),
            (("policy", "relative_tolerance"), []),
            (("quality", "state"), []),
            (("functional", "state"), "unknown"),
            (("functional", "responses"), []),
            (("functional", "responses", "results"), None),
            (("functional", "responses", "results"), [{"request_id": []}]),
            (("functional", "telemetry"), False),
            (("functional", "telemetry", "expected_ids"), [{}]),
            (("functional", "telemetry", "sink_records"), [{}]),
            (("functional", "telemetry", "payload_state"), []),
            (("requests",), None),
            (("requests",), [{"event_ids": [[]]}]),
            (("execution",), []),
        ]
        for path, value in mutations:
            with self.subTest(path=path, value=value):
                candidate = deepcopy(baseline)
                target = candidate
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
                with self.assertRaises(CaptureError):
                    compare_analyses(baseline, candidate)


if __name__ == "__main__":
    unittest.main()
