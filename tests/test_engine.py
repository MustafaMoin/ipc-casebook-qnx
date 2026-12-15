from collections import Counter
from copy import deepcopy
import json
import unittest

from ipc_casebook.engine import CaptureError, analyze_capture, compare_analyses, validate_capture
from ipc_casebook.examples import get_example


def event(capture, producer, time, kind, **values):
    m = capture["manifest"]
    return {"schema_version": "casebook.capture.v1", "event_id": "pending", "run_id": m["run_id"],
            "target_session_id": m["target_session_id"], "clock_domain_id": m["clock_domain_id"],
            "producer_id": producer, "sequence": 0, "ts_ns": str(time), "event_type": kind,
            "process_instance_id": producer + ":instance", "pid": 1, "tid": 1,
            "process_name": producer, "request_id": None, "span_id": None, "parent_span_id": None,
            "linked_request_id": None, "work_item_id": None, "operation": None,
            "status": None, "attributes": {}, **values}


def summarize(capture):
    records = [e for e in capture["events"] if e["event_type"] != "capture.summary"]
    records.sort(key=lambda e: (int(e["ts_ns"]), e["producer_id"]))
    last = max((int(e["ts_ns"]) for e in records), default=0)
    counts = Counter(e["producer_id"] for e in records)
    for i, producer in enumerate(capture["manifest"]["expected_producers"], 1):
        records.append(event(capture, producer, last + i, "capture.summary", attributes={
            "recorded_events": counts[producer], "dropped_events": 0, "flush_complete": True}))
    sequence = Counter()
    for e in records:
        p = e["producer_id"]
        e["sequence"] = sequence[p]
        e["event_id"] = f"{p}:{sequence[p]}"
        sequence[p] += 1
    capture["events"] = records
    return capture


def make_capture(durations=(1000,), *, budget=1000, origin=100, run_id="unit-run"):
    capture = {"manifest": {"schema_version": "casebook.manifest.v1", "run_id": run_id,
        "label": "Synthetic unit fixture", "source_kind": "synthetic_fixture", "synthetic": True,
        "target_session_id": run_id + ":session", "clock_domain_id": run_id + ":monotonic",
        "target": {"os": "QNX", "version": "8.0 fixture", "architecture": "x86_64", "profile": "unit-v1"},
        "workload_id": "unit-workload", "response_contract": "integer identity", "instrumentation_version": "v1",
        "expected_producers": ["client"], "source_revision": "fixture-v1", "request_count": len(durations),
        "provenance_note": "Synthetic unit-test values, no target execution."},
        "events": [], "responses": [], "telemetry": {"expected_ids": [], "accepted_ids": [],
        "completed_ids": [], "failed_ids": [], "rejected_ids": [], "drain_complete": True,
        "queue_capacity": 0, "overflow_policy": "no_telemetry"}, "policy": {"budget_ns": str(budget)}}
    capture["events"].append(event(capture, "client", origin, "run.start"))
    last = origin
    for i, duration in enumerate(durations, 1):
        start = last + 1
        context = {"request_id": f"r{i}", "span_id": f"s{i}", "operation": "control.request"}
        capture["events"].append(event(capture, "client", start, "ipc.send.enter", **context))
        capture["events"].append(event(capture, "client", start + duration, "ipc.send.return", status="ok", result=i, **context))
        capture["responses"].append({"request_id": f"r{i}", "expected": i, "actual": i, "status": "ok"})
        last = start + duration
    capture["events"].append(event(capture, "client", last + 1, "run.end", status="ok"))
    return summarize(capture)


def add_child(capture, name, start, end, parent="s1", rid="r1"):
    capture["manifest"]["expected_producers"].append(name)
    context = {"request_id": rid, "span_id": name + ".span", "parent_span_id": parent,
               "operation": "child.call"}
    capture["events"].append(event(capture, name, start, "ipc.send.enter", **context))
    capture["events"].append(event(capture, name, end, "ipc.send.return", status="ok", **context))
    return summarize(capture)


def codes(result):
    return {issue["code"] for issue in result["quality"]["issues"]}


class ArithmeticTests(unittest.TestCase):
    def test_budget_boundary_is_inclusive(self):
        a = analyze_capture(make_capture([1000]))
        self.assertEqual(a["summary"]["state"], "pass")
        self.assertEqual(a["summary"]["budget_misses"], 0)
        self.assertEqual(a["requests"][0]["duration_ns"], "1000")

    def test_one_nanosecond_over_budget_fails(self):
        a = analyze_capture(make_capture([1001]))
        self.assertEqual(a["summary"]["state"], "fail")
        self.assertEqual(a["summary"]["budget_misses"], 1)
        finding = next(f for f in a["findings"] if f["rule_id"] == "R001")
        self.assertEqual(finding["metrics"]["overrun_ns"], "1")

    def test_values_above_javascript_safe_integer_are_exact(self):
        a = analyze_capture(make_capture([1], origin=(1 << 60), budget=1))
        self.assertEqual(a["summary"]["median_ns"], "1")
        self.assertEqual(int(a["requests"][0]["end_ns"]) - int(a["requests"][0]["start_ns"]), 1)

    def test_even_median_preserves_half_nanosecond(self):
        a = analyze_capture(make_capture([1, 2], budget=10))
        self.assertEqual(a["summary"]["median_ns"], "1.5")

    def test_p95_is_suppressed_for_small_samples(self):
        self.assertIsNone(analyze_capture(make_capture([1] * 99))["summary"]["p95_ns"])

    def test_p95_nearest_rank(self):
        a = analyze_capture(make_capture(range(1, 101)))
        self.assertEqual(a["summary"]["p95_ns"], "95")
        self.assertEqual(a["summary"]["median_ns"], "50.5")

    def test_zero_duration_is_not_missing(self):
        a = analyze_capture(make_capture([0], budget=0))
        self.assertEqual(a["summary"]["state"], "pass")
        self.assertEqual(a["summary"]["median_ns"], "0")
        self.assertIsNone(a["requests"][0]["nested_share"])

    def test_warmup_excludes_only_declared_samples(self):
        a = analyze_capture(make_capture([5000, 100]), {"warmup_count": 1})
        self.assertEqual(a["summary"]["total_requests"], 2)
        self.assertEqual(a["summary"]["latency_sample_count"], 1)
        self.assertEqual(a["summary"]["median_ns"], "100")
        self.assertEqual(a["summary"]["budget_misses"], 0)


class QualityTests(unittest.TestCase):
    def test_missing_return_is_not_zero_latency(self):
        c = make_capture()
        c["events"] = [e for e in c["events"] if e["event_type"] != "ipc.send.return"]
        a = analyze_capture(c)
        self.assertEqual(a["summary"]["state"], "inconclusive")
        self.assertIsNone(a["requests"][0]["duration_ns"])
        self.assertIn("incomplete_span", codes(a))

    def test_missing_summary_prevents_pass(self):
        c = make_capture()
        c["events"] = [e for e in c["events"] if e["event_type"] != "capture.summary"]
        a = analyze_capture(c)
        self.assertEqual(a["summary"]["state"], "inconclusive")
        self.assertIn("missing_summary", codes(a))

    def test_dropped_records_prevent_pass(self):
        c = make_capture()
        c["events"][-1]["attributes"]["dropped_events"] = 3
        a = analyze_capture(c)
        self.assertEqual(a["quality"]["dropped_events"], 3)
        self.assertEqual(a["summary"]["state"], "inconclusive")

    def test_record_count_mismatch_is_detected(self):
        c = make_capture()
        c["events"][-1]["attributes"]["recorded_events"] += 1
        self.assertIn("summary_count_mismatch", codes(analyze_capture(c)))

    def test_declared_loss_remains_visible_when_summary_has_sequence_gap(self):
        c = make_capture()
        c["events"][-1]["sequence"] += 4
        c["events"][-1]["attributes"]["dropped_events"] = 4
        a = analyze_capture(c)
        self.assertEqual(a["quality"]["dropped_events"], 4)
        self.assertFalse(a["quality"]["drop_count_complete"])
        self.assertNotEqual(a["summary"]["state"], "pass")

    def test_sequence_gap_is_detected_even_without_counter(self):
        c = make_capture()
        for e in c["events"][2:]:
            e["sequence"] += 1
        del c["events"][-1]["attributes"]["recorded_events"]
        self.assertIn("sequence_gap", codes(analyze_capture(c)))

    def test_duplicate_event_ids_are_not_silently_deduplicated(self):
        c = make_capture()
        c["events"].append(deepcopy(c["events"][1]))
        a = analyze_capture(c)
        self.assertIn("duplicate_event", codes(a))
        self.assertGreaterEqual(a["quality"]["rejected_events"], 2)
        self.assertNotEqual(a["summary"]["state"], "pass")

    def test_conflicting_event_ids(self):
        c = make_capture()
        c["events"][2]["event_id"] = c["events"][1]["event_id"]
        self.assertIn("conflicting_event_id", codes(analyze_capture(c)))

    def test_clock_domain_mismatch_prevents_subtraction(self):
        c = make_capture()
        c["events"][2]["clock_domain_id"] = "another-boot"
        a = analyze_capture(c)
        self.assertIn("clock_scope", codes(a))
        self.assertIsNone(a["requests"][0]["duration_ns"])

    def test_timestamp_types_and_bounds(self):
        for value in (1, True, "-1", "18446744073709551616", "1.5", "NaN"):
            with self.subTest(value=value):
                c = make_capture()
                c["events"][2]["ts_ns"] = value
                a = analyze_capture(c)
                self.assertIn("timestamp", codes(a))
                self.assertIsNone(a["requests"][0]["duration_ns"])

    def test_unsupported_schema_abstains(self):
        c = make_capture()
        c["events"][1]["schema_version"] = "casebook.capture.v999"
        self.assertIn("event_version", codes(analyze_capture(c)))

    def test_whole_missing_request_detected_from_manifest(self):
        c = make_capture([10, 20])
        c["events"] = [e for e in c["events"] if e.get("request_id") != "r2"]
        summarize(c)
        self.assertIn("request_count_mismatch", codes(analyze_capture(c)))

    def test_complete_independent_breach_survives_partial_capture(self):
        c = make_capture([2000, 10])
        c["events"] = [e for e in c["events"] if not (e.get("request_id") == "r2" and e["event_type"] == "ipc.send.return")]
        a = analyze_capture(c)
        self.assertEqual(a["quality"]["state"], "inconclusive")
        self.assertEqual(a["summary"]["state"], "fail")
        self.assertEqual(a["summary"]["budget_misses"], 1)

    def test_run_error_cannot_be_hidden_by_good_requests(self):
        c = make_capture()
        next(e for e in c["events"] if e["event_type"] == "run.end")["status"] = "error"
        a = analyze_capture(c)
        self.assertEqual(a["summary"]["state"], "fail")
        self.assertEqual(a["execution"]["state"], "fail")

    def test_summary_error_counter_and_manifest_error_block_success(self):
        for source in ("summary", "manifest"):
            with self.subTest(source=source):
                c = make_capture()
                if source == "summary":
                    c["events"][-1]["attributes"]["reply_errors"] = 1
                else:
                    c["manifest"]["capture_status"] = {"run_error": 1, "interrupted": False}
                self.assertEqual(analyze_capture(c)["summary"]["state"], "fail")


class LineageTests(unittest.TestCase):
    def test_overlapping_children_count_union_not_sum(self):
        c = make_capture([100], budget=100, origin=0)
        add_child(c, "a", 11, 61)
        add_child(c, "b", 41, 91)
        a = analyze_capture(c, {"nested_min_ns": "0"})
        self.assertEqual(a["quality"]["state"], "pass")
        self.assertEqual(a["requests"][0]["nested_overlap_ns"], "80")
        finding = next(f for f in a["findings"] if f["rule_id"] == "R002")
        self.assertEqual(finding["metrics"]["share"], "0.8")

    def test_clipped_child_preserves_overlap_but_warns(self):
        c = make_capture([100], budget=100, origin=0)
        add_child(c, "a", 81, 121)
        a = analyze_capture(c, {"nested_min_ns": "0", "nested_share_threshold": 0})
        self.assertEqual(a["requests"][0]["nested_overlap_ns"], "20")
        self.assertIn("child_outside_parent", codes(a))

    def test_immediate_parent_not_only_root_is_checked(self):
        c = make_capture([100], budget=100, origin=0)
        add_child(c, "a", 11, 51)
        add_child(c, "b", 31, 71, parent="a.span")
        self.assertIn("child_outside_parent", codes(analyze_capture(c)))

    def test_cycle_is_inconclusive_without_recursion(self):
        c = make_capture([100], budget=100, origin=0)
        add_child(c, "a", 11, 51)
        for e in c["events"]:
            if e.get("span_id") == "s1":
                e["parent_span_id"] = "a.span"
        self.assertIn("lineage_cycle", codes(analyze_capture(c)))

    def test_deferred_work_after_return_is_valid(self):
        a = analyze_capture(get_example("candidate"))
        self.assertEqual(a["quality"]["state"], "pass")
        roots = {r["request_id"]: r for r in a["requests"]}
        deferred = [s for s in a["spans"] if s["linked_request_id"]]
        self.assertTrue(deferred)
        for span in deferred:
            self.assertGreater(int(span["end_ns"]), int(roots[span["linked_request_id"]]["end_ns"]))

    def test_smp_reply_return_log_order_is_valid(self):
        self.assertEqual(analyze_capture(get_example("baseline"))["quality"]["state"], "pass")


class FunctionalTests(unittest.TestCase):
    def test_wrong_response_fails_even_with_fast_timing(self):
        c = make_capture([1])
        c["responses"][0]["actual"] = 99
        a = analyze_capture(c)
        self.assertEqual(a["functional"]["responses"]["state"], "fail")
        self.assertEqual(a["summary"]["state"], "fail")

    def test_json_boolean_is_not_integer_one(self):
        c = make_capture([1])
        c["responses"][0]["actual"] = True
        self.assertEqual(analyze_capture(c)["functional"]["state"], "fail")

    def test_separate_response_ledger_cannot_contradict_event(self):
        c = make_capture([1])
        c["responses"][0].update(expected=99, actual=99)
        a = analyze_capture(c)
        self.assertEqual(a["functional"]["state"], "fail")
        self.assertTrue(a["functional"]["responses"]["event_conflict_ids"])

    def test_native_response_object_value_crosscheck(self):
        c = make_capture([1])
        c["responses"][0].update(expected={"value": 1, "telemetry_accepted": 1}, actual={"value": 1, "telemetry_accepted": 1})
        self.assertEqual(analyze_capture(c)["functional"]["responses"]["state"], "pass")

    def test_missing_correctness_evidence_abstains(self):
        c = make_capture()
        del c["responses"]
        del c["telemetry"]
        self.assertEqual(analyze_capture(c)["functional"]["state"], "inconclusive")

    def test_equal_telemetry_counts_do_not_hide_duplicate_and_loss(self):
        a = analyze_capture(get_example("dropped-work"))
        self.assertEqual(a["quality"]["state"], "pass")
        self.assertEqual(a["functional"]["telemetry"]["state"], "fail")
        self.assertEqual(a["functional"]["telemetry"]["duplicate_ids"]["completed_ids"], ["item001"])
        self.assertEqual(a["functional"]["telemetry"]["outstanding_ids"], ["item002"])

    def test_telemetry_events_cannot_contradict_success_ledger(self):
        c = get_example("candidate")
        event_record = next(e for e in c["events"] if e["event_type"] == "telemetry.complete")
        event_record["event_type"] = "telemetry.failed"
        event_record["status"] = "error"
        a = analyze_capture(c)
        self.assertEqual(a["functional"]["telemetry"]["state"], "fail")
        self.assertTrue(a["functional"]["telemetry"]["event_discrepancies"])

    def test_optional_sink_payloads_are_checked(self):
        c = get_example("candidate")
        c["telemetry"]["sink_records"] = [{"work_item_id": item, "expected_value": i,
                    "actual_value": i, "deliveries": 1} for i, item in enumerate(c["telemetry"]["expected_ids"])]
        self.assertEqual(analyze_capture(c)["functional"]["telemetry"]["payload_state"], "pass")
        c["telemetry"]["sink_records"][0]["actual_value"] = 999
        self.assertEqual(analyze_capture(c)["functional"]["state"], "fail")

    def test_sink_duplicate_or_missing_evidence(self):
        c = get_example("candidate")
        c["telemetry"]["sink_records"] = [{"work_item_id": item, "expected_value": i,
                    "actual_value": i, "deliveries": 1} for i, item in enumerate(c["telemetry"]["expected_ids"])]
        c["telemetry"]["sink_records"].append(deepcopy(c["telemetry"]["sink_records"][0]))
        self.assertEqual(analyze_capture(c)["functional"]["state"], "fail")
        c["telemetry"]["sink_records"] = []
        self.assertEqual(analyze_capture(c)["functional"]["state"], "inconclusive")


class ComparisonTests(unittest.TestCase):
    def test_baseline_candidate_pass_with_separate_boot_scopes(self):
        baseline = analyze_capture(get_example("baseline"))
        candidate = analyze_capture(get_example("candidate"))
        self.assertNotEqual(baseline["manifest"]["clock_domain_id"], candidate["manifest"]["clock_domain_id"])
        c = compare_analyses(baseline, candidate)
        self.assertTrue(c["comparable"])
        self.assertEqual(c["state"], "pass")
        self.assertEqual(c["metrics"]["median_ns"]["delta_ns"], "-40000000")

    def test_workload_mismatch_cannot_pass(self):
        c = compare_analyses(analyze_capture(get_example("baseline")), analyze_capture(get_example("mismatch")))
        self.assertFalse(c["comparable"])
        self.assertEqual(c["state"], "inconclusive")

    def test_faster_but_incorrect_candidate_fails(self):
        c = compare_analyses(analyze_capture(get_example("baseline")), analyze_capture(get_example("dropped-work")))
        self.assertTrue(c["comparable"])
        self.assertEqual(c["timing"]["state"], "pass")
        self.assertEqual(c["functional"]["state"], "fail")
        self.assertEqual(c["state"], "fail")

    def test_zero_baseline_has_undefined_percentage(self):
        c = compare_analyses(analyze_capture(make_capture([0])), analyze_capture(make_capture([1], run_id="candidate")))
        self.assertIsNone(c["metrics"]["median_ns"]["change_percent"])

    def test_regression_threshold_is_strict_and_uses_maximum(self):
        b = analyze_capture(make_capture([100], budget=1000))
        c1 = analyze_capture(make_capture([110], budget=1000, run_id="candidate"))
        c2 = analyze_capture(make_capture([111], budget=1000, run_id="candidate2"))
        policy = {"absolute_tolerance_ns": "1", "relative_tolerance": "0.1"}
        self.assertEqual(compare_analyses(b, c1, policy)["state"], "pass")
        self.assertEqual(compare_analyses(b, c2, policy)["state"], "fail")

    def test_half_nanosecond_comparison_is_exact(self):
        b = analyze_capture(make_capture([1, 2]))
        c = analyze_capture(make_capture([2, 2], run_id="candidate"))
        comparison = compare_analyses(b, c, {"absolute_tolerance_ns": "0", "relative_tolerance": 0})
        self.assertEqual(comparison["metrics"]["median_ns"]["delta_ns"], "0.5")
        self.assertEqual(comparison["state"], "fail")

    def test_p95_comparison_without_samples_is_inconclusive(self):
        a = analyze_capture(make_capture())
        self.assertEqual(compare_analyses(a, a, {"comparison_metric": "p95_ns"})["state"], "inconclusive")

    def test_different_budget_needs_reanalysis_not_override(self):
        a = analyze_capture(make_capture())
        c = compare_analyses(a, a, {"budget_ns": "999"})
        self.assertFalse(c["comparable"])

    def test_incomplete_runs_are_not_comparable_even_if_both_incomplete(self):
        a = analyze_capture(get_example("incomplete"))
        self.assertFalse(compare_analyses(a, a)["comparable"])

    def test_changed_expected_response_does_not_fake_preservation(self):
        b = make_capture([10])
        c = make_capture([5], run_id="candidate")
        c["responses"][0].update(actual=99, expected=99)
        next(e for e in c["events"] if e["event_type"] == "ipc.send.return")["result"] = 99
        comparison = compare_analyses(analyze_capture(b), analyze_capture(c))
        self.assertEqual(comparison["functional"]["responses"]["state"], "fail")

    def test_runtime_failure_prevents_fix_verdict(self):
        b = make_capture([10])
        c = make_capture([5], run_id="candidate")
        c["manifest"]["capture_status"] = {"run_error": True, "interrupted": False}
        self.assertEqual(compare_analyses(analyze_capture(b), analyze_capture(c))["state"], "fail")


class RobustnessTests(unittest.TestCase):
    def test_analysis_is_deterministic_and_does_not_mutate_input(self):
        capture = get_example("baseline")
        original = deepcopy(capture)
        a, b = analyze_capture(capture), analyze_capture(capture)
        self.assertEqual(a, b)
        self.assertEqual(capture, original)
        self.assertEqual(a["content_digest"], b["content_digest"])
        self.assertEqual(validate_capture(capture), [])

    def test_policy_changes_create_new_analysis_preserving_capture_digest(self):
        c = make_capture()
        a, b = analyze_capture(c), analyze_capture(c, {"budget_ns": "999"})
        self.assertNotEqual(a["analysis_id"], b["analysis_id"])
        self.assertEqual(a["capture_digest"], b["capture_digest"])

    def test_synthetic_origin_cannot_be_upgraded_by_one_label(self):
        c = get_example("healthy")
        c["manifest"]["source_kind"] = "qnx_app_capture"
        c["manifest"]["target_execution_verified"] = True
        a = analyze_capture(c)
        self.assertEqual(a["source_kind"], "synthetic_fixture")
        self.assertFalse(a["manifest"]["target_execution_verified"])
        self.assertIn("origin_conflict", codes(a))

    def test_embedded_fixture_markers_prevent_false_native_verification(self):
        c = get_example("healthy")
        c["manifest"].pop("synthetic")
        c["manifest"].pop("fixture_id")
        c["manifest"]["source_kind"] = "qnx_app_capture"
        c["manifest"]["verification"] = {"target_execution_verified": True}
        a = analyze_capture(c)
        self.assertEqual(a["source_kind"], "synthetic_fixture")
        self.assertFalse(a["manifest"]["verification"]["target_execution_verified"])

    def test_unhashable_event_values_have_controlled_outcomes(self):
        for key in ("event_id", "event_type", "run_id", "producer_id", "request_id", "span_id",
                    "parent_span_id", "status", "ts_ns", "sequence", "attributes"):
            for value in ([], {"bad": "value"}):
                with self.subTest(key=key, value=value):
                    c = make_capture()
                    c["events"][2][key] = {"nested": []} if key == "attributes" and isinstance(value, dict) else value
                    try:
                        a = analyze_capture(c)
                    except CaptureError:
                        continue
                    self.assertNotEqual(a["summary"]["state"], "pass")

    def test_unhashable_manifest_values_have_controlled_outcomes(self):
        for key in ("run_id", "source_kind", "target", "expected_producers", "clock_domain_id"):
            for value in ([], {}):
                with self.subTest(key=key):
                    c = make_capture()
                    c["manifest"][key] = value
                    try:
                        a = analyze_capture(c)
                    except CaptureError:
                        continue
                    self.assertNotEqual(a["summary"]["state"], "pass")

    def test_structural_bad_inputs_and_nonfinite_values_are_rejected(self):
        for c in (None, [], {}, {"manifest": {}, "events": "bad"}):
            with self.subTest(c=c), self.assertRaises(CaptureError):
                analyze_capture(c)
        c = make_capture()
        c["bad"] = float("nan")
        with self.assertRaises(CaptureError):
            analyze_capture(c)

    def test_policy_validation(self):
        invalid = [{"budget_ns": "-1"}, {"budget_ns": True}, {"relative_tolerance": float("inf")},
                   {"nested_share_threshold": 1.1}, {"warmup_count": True}, {"comparison_metric": []},
                   {"unknown": 1}, {"operation": ""}]
        for override in invalid:
            with self.subTest(override=override), self.assertRaises(CaptureError):
                analyze_capture(make_capture(), override)

    def test_findings_reference_original_events(self):
        a = analyze_capture(get_example("baseline"))
        ids = {e["event_id"] for e in a["events"]}
        for finding in a["findings"]:
            self.assertTrue(set(finding["event_ids"]) <= ids)
        self.assertEqual(a["events"][0]["source_ref"]["json_pointer"], "/events/0")
        self.assertIsNone(a["events"][0]["source_ref"]["raw_line"])

    def test_producer_limit_is_explicit(self):
        c = make_capture()
        c["manifest"]["expected_producers"] = [f"producer{i}" for i in range(257)]
        with self.assertRaisesRegex(CaptureError, "producer limit"):
            analyze_capture(c)

    def test_deep_lineage_has_controlled_limit(self):
        c = make_capture([1000], budget=1000, origin=0)
        parent = "s1"
        # One additional producer suffices to exercise pathological depth
        # independently of the separate producer-count bound.
        c["manifest"]["expected_producers"].append("nested")
        for i in range(129):
            child = f"nested{i}"
            context = {"request_id": "r1", "span_id": child, "parent_span_id": parent, "operation": "child.call"}
            c["events"].append(event(c, "nested", 2 + i, "ipc.send.enter", **context))
            c["events"].append(event(c, "nested", 999 - i, "ipc.send.return", status="ok", **context))
            parent = child
        summarize(c)
        with self.assertRaisesRegex(CaptureError, "span depth"):
            analyze_capture(c)

    def test_invalid_record_before_duplicate_keeps_source_indices_aligned(self):
        c = make_capture()
        duplicate = deepcopy(c["events"][1])
        c["events"].insert(0, "not-an-event")
        c["events"].append(duplicate)
        a = analyze_capture(c)
        self.assertEqual(len(a["events"]), len(c["events"]))
        self.assertIn("duplicate_event", codes(a))
        self.assertEqual(a["events"][0]["source_ref"]["json_pointer"], "/events/0")

    def test_ambiguous_multi_sender_span_is_one_inconclusive_exchange(self):
        c = make_capture([100], budget=100, origin=0)
        c["manifest"]["expected_producers"].append("another")
        for original in list(c["events"]):
            if original["event_type"] in {"ipc.send.enter", "ipc.send.return"}:
                row = deepcopy(original)
                row["producer_id"] = "another"
                row["process_instance_id"] = "another:instance"
                c["events"].append(row)
        summarize(c)
        a = analyze_capture(c)
        self.assertIn("span_identity_collision", codes(a))
        self.assertEqual(len(a["spans"]), 1)
        self.assertEqual(a["spans"][0]["status"], "inconclusive")


if __name__ == "__main__":
    unittest.main()
