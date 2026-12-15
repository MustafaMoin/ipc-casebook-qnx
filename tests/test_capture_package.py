from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


package = load_script("package_capture")
doctor = load_script("qnx_doctor")


class CapturePackageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.meta = {
            "run_id": "fixture-one", "label": "Packaging test fixture", "source_kind": "synthetic_fixture",
            "target_session_id": "fixture-session", "clock_domain_id": "fixture-session:CLOCK_MONOTONIC",
            "target": {"os": "QNX", "version": "8.0", "architecture": "fixture", "profile": "packaging-test"},
            "workload_id": "test.v1", "response_contract": "integer.v1", "instrumentation_version": "test.v1",
            "expected_producers": ["client"], "source_revision": "synthetic-only",
            "provenance_note": "Synthetic unit-test records. No target execution.",
            "event_files": ["client.events.jsonl"],
        }
        self.events = []
        for seq, kind in enumerate(("run.start", "ipc.send.enter", "ipc.send.return", "run.end", "capture.summary")):
            is_call = kind.startswith("ipc.")
            self.events.append({
                "schema_version": "casebook.capture.v1", "event_id": f"event-{seq}", "run_id": "fixture-one",
                "target_session_id": "fixture-session", "clock_domain_id": "fixture-session:CLOCK_MONOTONIC",
                "producer_id": "client", "process_instance_id": "fixture-process", "sequence": seq,
                "ts_ns": str(9007199254740993 + seq * 1000), "pid": 1, "tid": 1, "process_name": "fixture",
                "event_type": kind, "request_id": "req000001" if is_call else None,
                "span_id": "req000001.client" if is_call else None, "parent_span_id": None,
                "linked_request_id": None, "work_item_id": None,
                "operation": "control.request" if is_call else "capture",
                "status": None if kind == "ipc.send.enter" else "ok",
                "attributes": {"dropped_events": 0, "flush_complete": True, "recorded_events": 4} if kind == "capture.summary" else {},
            })
        self.responses = [{"request_id": "req000001", "expected": 3, "actual": 3, "status": "ok"}]
        self.telemetry = {"expected_ids": ["item000001"], "accepted_ids": ["item000001"],
                          "completed_ids": ["item000001"], "failed_ids": [], "rejected_ids": [],
                          "drain_complete": True, "queue_capacity": 1, "overflow_policy": "reject_new_with_explicit_error"}
        self.write_inputs()

    def write_inputs(self):
        (self.base / "run_meta.json").write_text(json.dumps(self.meta), encoding="utf-8")
        (self.base / "client.events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in self.events), encoding="utf-8")
        (self.base / "responses.json").write_text(json.dumps(self.responses), encoding="utf-8")
        (self.base / "telemetry.json").write_text(json.dumps(self.telemetry), encoding="utf-8")

    def test_envelope_integrity_and_exact_timestamps(self):
        capture = package.build_capture(self.base)
        self.assertEqual(set(capture), {"manifest", "events", "responses", "telemetry", "policy"})
        self.assertEqual(capture["events"][0]["ts_ns"], "9007199254740993")
        for entry in capture["manifest"]["files"]:
            raw = (self.base / entry["path"]).read_bytes()
            self.assertEqual(entry["size_bytes"], len(raw))
            self.assertEqual(entry["sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(capture["manifest"]["source_kind"], "synthetic_fixture")

    def test_no_runtime_attestation_inferred(self):
        self.meta["verification"] = {"target_execution_verified": True}
        self.write_inputs()
        capture = package.build_capture(self.base)
        self.assertFalse(capture["manifest"]["verification"]["target_execution_verified"])
        self.assertFalse(capture["manifest"]["verification"]["qnx_build_verified"])

    def test_hash_changes_when_input_changes(self):
        first = package.build_capture(self.base)["manifest"]["files"]
        self.responses[0]["actual"] = 4
        self.write_inputs()
        second = package.build_capture(self.base)["manifest"]["files"]
        a = next(v for v in first if v["path"] == "responses.json")
        b = next(v for v in second if v["path"] == "responses.json")
        self.assertNotEqual(a["sha256"], b["sha256"])

    def test_mixed_clock_rejected(self):
        self.events[1]["clock_domain_id"] = "different-clock"
        self.write_inputs()
        with self.assertRaisesRegex(package.PackageError, "clock_domain_id"):
            package.build_capture(self.base)

    def test_path_traversal_rejected(self):
        self.meta["event_files"] = ["../outside.jsonl"]
        self.write_inputs()
        with self.assertRaisesRegex(package.PackageError, "basenames"):
            package.build_capture(self.base)

    def test_symlink_source_rejected(self):
        original = self.base / "client.events.jsonl"
        original.rename(self.base / "real.jsonl")
        try:
            original.symlink_to(self.base / "real.jsonl")
        except OSError:
            self.skipTest("This host cannot create test symlinks.")
        with self.assertRaisesRegex(package.PackageError, "unsafe"):
            package.build_capture(self.base)

    def test_duplicate_event_ids_rejected(self):
        self.events[1]["event_id"] = self.events[0]["event_id"]
        self.write_inputs()
        with self.assertRaisesRegex(package.PackageError, "duplicate event_id"):
            package.build_capture(self.base)

    def test_invalid_provenance_and_producer_types_are_actionable(self):
        self.meta["source_kind"] = ["qnx_app_capture"]
        self.write_inputs()
        with self.assertRaisesRegex(package.PackageError, "source_kind"):
            package.build_capture(self.base)
        self.meta["source_kind"] = "synthetic_fixture"
        self.events[0]["producer_id"] = {"role": "client"}
        self.write_inputs()
        with self.assertRaisesRegex(package.PackageError, "producer"):
            package.build_capture(self.base)

    def test_nonincreasing_sequence_rejected(self):
        self.events[1]["sequence"] = 0
        self.write_inputs()
        with self.assertRaisesRegex(package.PackageError, "sequence"):
            package.build_capture(self.base)

    def test_duplicate_json_keys_rejected(self):
        (self.base / "run_meta.json").write_text('{"run_id":"a","run_id":"b"}')
        with self.assertRaisesRegex(package.PackageError, "Duplicate JSON"):
            package.build_capture(self.base)

    def test_missing_summary_is_preserved_for_core_diagnosis(self):
        self.events = self.events[:-1]
        self.write_inputs()
        result = package.build_capture(self.base)
        self.assertEqual(result["manifest"]["sequence_bounds"]["client"]["summary_count"], 0)
        self.assertFalse(result["manifest"]["verification"]["target_execution_verified"])

    def test_limit_rejected_without_truncation(self):
        with mock.patch.object(package, "MAX_EVENTS", 2):
            with self.assertRaisesRegex(package.PackageError, "event limit"):
                package.build_capture(self.base)

    def test_uint64_bounds_and_nonfinite_values_rejected(self):
        self.events[0]["ts_ns"] = str(1 << 64)
        self.write_inputs()
        with self.assertRaisesRegex(package.PackageError, "64-bit"):
            package.build_capture(self.base)
        self.events[0]["ts_ns"] = "0"
        self.write_inputs()
        (self.base / "responses.json").write_text('[{"actual": NaN}]')
        with self.assertRaisesRegex(package.PackageError, "Non-finite"):
            package.build_capture(self.base)

    def test_output_is_exclusive_and_digest_matches(self):
        capture = package.build_capture(self.base)
        output = self.base / "capture.json"
        digest = package.write_capture(capture, output)
        self.assertEqual(digest, hashlib.sha256(output.read_bytes()).hexdigest())
        with self.assertRaisesRegex(package.PackageError, "already exists"):
            package.write_capture(capture, output)

    def test_packaged_output_must_fit_the_import_limit(self):
        capture = package.build_capture(self.base)
        output = self.base / "too-large.json"
        with mock.patch.object(package, "MAX_TOTAL_BYTES", 64):
            with self.assertRaisesRegex(package.PackageError, "import limit"):
                package.write_capture(capture, output)
        self.assertFalse(output.exists())

    def test_packaged_fixture_matches_engine_contract(self):
        # Host-only integration: this does not turn this synthetic input into a native run.
        from ipc_casebook.engine import analyze_capture
        result = analyze_capture(package.build_capture(self.base))
        self.assertEqual(result["source_kind"], "synthetic_fixture")
        self.assertEqual(result["summary"]["complete_requests"], 1)
        self.assertEqual(result["summary"]["median_ns"], "1000")


class DoctorAndQueueTests(unittest.TestCase):
    def test_absent_sdk_report_is_honest(self):
        with mock.patch.object(doctor.shutil, "which", return_value=None):
            result = doctor.inventory()
        self.assertFalse(result["qcc_available"])
        self.assertFalse(result["native_build_verified"])
        self.assertFalse(result["target_execution_verified"])
        self.assertIn("UNVERIFIED", result["issues"][0])

    def test_portable_queue_on_host(self):
        compiler = shutil.which("cc")
        if not compiler:
            self.skipTest("No host C compiler. QNX execution remains unverified.")
        with tempfile.TemporaryDirectory() as tmp:
            executable = Path(tmp) / ("queue_test.exe" if os.name == "nt" else "queue_test")
            built = subprocess.run([compiler, "-std=c11", "-Wall", "-Wextra", "-Werror", "-pthread",
                                    str(ROOT / "qnx-sample/queue.c"), str(ROOT / "qnx-sample/queue_host_test.c"),
                                    "-o", str(executable)], capture_output=True, text=True, timeout=15)
            self.assertEqual(built.returncode, 0, built.stderr)
            ran = subprocess.run([str(executable)], capture_output=True, text=True, timeout=5)
            self.assertEqual(ran.returncode, 0, ran.stderr)
            self.assertIn("QNX IPC NOT TESTED", ran.stdout)


if __name__ == "__main__":
    unittest.main()
