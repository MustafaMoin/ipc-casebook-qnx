"""Synthetic verifier tests only. No qcc, QNX APIs, kernel or target is simulated.

The suite fixture intentionally makes an untrusted native-origin declaration.
Even internally consistent invented records must never acquire attestation flags.
Nothing produced here is a release measurement or a native-validation artifact.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from tests.test_capture_package import ROOT, load_script

verify = load_script("verify_qnx_capture")
doctor = load_script("qnx_doctor")


def descriptor(name: str, raw: bytes) -> dict:
    return {"path": name, "size_bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def synthetic_case(name: str, revision: str) -> tuple[dict, dict[str, list], list, dict]:
    settings = verify.SCENARIOS[name]
    count = settings["requests"]
    session, run = "unit-session", "unit-session-" + name
    positive = name in {"baseline", "async"}
    roles = ["client", "controller", "telemetry"] + ([] if name == "baseline" else ["worker"])
    meta = {"run_id": run, "label": "SYNTHETIC verifier unit test", "source_kind": "qnx_app_capture",
            "target_session_id": session, "clock_domain_id": session + ":CLOCK_MONOTONIC",
            "target": {"os": "QNX", "version": "8.0.0", "architecture": "x86_64", "profile": "one-process-private-native-channels"},
            "workload_id": f"control.v1.n{count}.delay{settings['delay_ms']}.timeout{settings['timeout_ms']}",
            "response_contract": "control.response.v1:value=2*request+1;telemetry_accepted=true",
            "instrumentation_version": "buffered-app-spans.v1", "source_revision": revision,
            "provenance_note": "SYNTHETIC UNIT TEST. Invented native-origin assertion to test that consistency never authenticates a target.",
            "expected_producers": roles, "event_files": [r + ".events.jsonl" for r in roles],
            "scenario": deepcopy(settings), "policy": {"operation": "control.request", "budget_ns": "10000000"},
            "capture_status": {"run_error": 0 if positive else 1, "interrupted": name == "interrupt",
                               "signal_name": "SIGTERM" if name == "interrupt" else None,
                               "signal_number": 15 if name == "interrupt" else 0}}
    streams = {role: [] for role in roles}

    def emit(role, kind, stamp, request=0, telemetry=False, status="ok", result=0):
        root = f"req{request:06d}" if request else None
        e = {"schema_version": "casebook.capture.v1", "event_id": "assigned-after-ordering", "run_id": run,
             "target_session_id": session, "clock_domain_id": meta["clock_domain_id"],
             "producer_id": role, "process_instance_id": run + ".pid1", "pid": 1, "tid": roles.index(role) + 1,
             "process_name": "synthetic-verifier-input", "sequence": 0, "ts_ns": str(stamp), "event_type": kind,
             "request_id": root, "span_id": root + (".telemetry" if telemetry else ".client") if root else None,
             "parent_span_id": root + ".client" if root and telemetry and name == "baseline" else None,
             "linked_request_id": root if root and telemetry and name != "baseline" else None,
             "work_item_id": f"item{request:06d}" if request else None,
             "operation": "telemetry.write" if telemetry else "control.request" if root else "capture",
             "status": status, "result": result, "error_code": 1 if status in {"error", "timeout"} else None,
             "attributes": {}}
        streams[role].append(e)
        return e

    accepted, completed, failed, rejected, sink, responses = [], [], [], [], [], []
    emit("client", "run.start", 999_999_000)
    for request in range(1, count + 1):
        item = f"item{request:06d}"
        start = 1_000_000_000 + (request - 1) * (25_000_000 if name == "baseline" else 50_000)
        root_end = start + (20_002_000 if name == "baseline" else 10_000)
        admitted = name != "queue-full" or request == 1
        success = positive or name == "queue-full" or (name in {"drain-expiry", "interrupt"} and request == 1)
        emit("client", "ipc.send.enter", start, request, status=None)
        emit("controller", "ipc.receive.return", start + 100, request, result=request)
        if admitted:
            accepted.append(item)
            emit("controller", "telemetry.enqueue", start + 200, request, True)
            sender = "controller" if name == "baseline" else "worker"
            work = start + 500 if name == "baseline" else 2_000_000_000 + (request - 1) * 25_000_000
            emit(sender, "telemetry.dequeue", work - 100, request, True)
            if success or name == "timeout":
                emit(sender, "ipc.send.enter", work, request, True, None)
                emit(sender, "ipc.send.return", work + 20_000_000, request, True,
                     "ok" if success else "timeout", request)
            if success:
                completed.append(item)
                emit(sender, "telemetry.complete", work + 20_000_100, request, True)
                emit("telemetry", "ipc.receive.return", work + 100, request, True, result=request)
                emit("telemetry", "ipc.reply.enter", work + 19_999_000, request, True, None, request)
                emit("telemetry", "ipc.reply.return", work + 19_999_100, request, True, "ok", request)
                sink.append({"work_item_id": item, "expected_value": request, "actual_value": request, "deliveries": 1})
            else:
                failed.append(item)
                emit(sender, "telemetry.failed", work + 20_000_100, request, True,
                     "error" if name == "interrupt" else "timeout", request)
        else:
            rejected.append(item)
            emit("controller", "telemetry.rejected", start + 200, request, True, "error", request)
        outcome = "ok" if admitted else "error"
        emit("controller", "ipc.reply.enter", root_end - 200, request, status=None, result=request * 2 + 1)
        emit("controller", "ipc.reply.return", root_end - 100, request, result=request * 2 + 1)
        emit("client", "ipc.send.return", root_end, request, status=outcome, result=request * 2 + 1)
        responses.append({"request_id": f"req{request:06d}", "expected": {"value": request * 2 + 1, "telemetry_accepted": True},
                          "actual": {"value": request * 2 + 1, "telemetry_accepted": admitted}, "status": outcome})
    latest = max(int(e["ts_ns"]) for events in streams.values() for e in events)
    emit("client", "run.end", latest + 1000, status="ok" if positive else "error")
    for role in roles:
        total = len(streams[role])
        summary = emit(role, "capture.summary", latest + 2000)
        summary["attributes"] = {"dropped_events": 0, "flush_complete": True, "recorded_events": total,
                                  "receive_errors": 0, "reply_errors": 0}
        streams[role].sort(key=lambda e: int(e["ts_ns"]))
        for sequence, e in enumerate(streams[role]):
            e["sequence"] = sequence
            e["event_id"] = f"{run}.{role}.{sequence}"
    ledger = {"expected_ids": [f"item{i:06d}" for i in range(1, count + 1)], "accepted_ids": accepted,
              "completed_ids": completed, "failed_ids": failed, "rejected_ids": rejected,
              "drain_complete": positive or name == "queue-full", "drain_expired": name == "drain-expiry",
              "queue_capacity": settings["queue_capacity"], "overflow_policy": "reject_new_with_explicit_error", "sink_records": sink}
    return meta, streams, responses, ledger


class NativeVerificationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name) / "suite"
        self.base.mkdir()
        revision, sources = doctor.source_identity()
        text = {"suite_version.txt": "casebook.native-suite.v1", "suite_complete.txt": "complete",
                "session_id.txt": "unit-session", "target_os.txt": "QNX", "target_release.txt": "8.0.0",
                "target_architecture.txt": "x86_64", "target_uname.txt": "SYNTHETIC QNX uname record",
                "started_utc.txt": "SYNTHETIC start time", "finished_utc.txt": "SYNTHETIC finish time",
                "collection_exit_code.txt": "0", "source_revision.txt": revision,
                "compiler.log": "SYNTHETIC UNIT TEST. No compiler was run."}
        for name, value in text.items():
            (self.base / name).write_text(value + "\n", encoding="utf-8")
        # A header-shaped byte string exercises file-consistency checking only.
        binary = b"\x7fELF\x02\x01" + b"\0" * 12 + (62).to_bytes(2, "little") + b"SYNTHETIC UNIT TEST"
        (self.base / "executed_casebook_demo").write_bytes(binary)
        shutil.copyfile(ROOT / "qnx-sample/run_verification.sh", self.base / "run_verification.sh")
        build = {"schema_version": "casebook.native-build.v1", "source_revision": revision, "source_files": sources,
                 "status": "RECORDED", "returncode": 0, "target": "gcc_ntox86_64",
                 "compiler_inventory": {"qcc_path": "/fake/qcc", "qcc_available": True,
                                        "qcc_version": "FAKE UNIT TEST COMPILER RECORD", "qcc_targets": ["gcc_ntox86_64"]},
                 "command": ["/fake/qcc", "-Vgcc_ntox86_64", *doctor.BUILD_FLAGS,
                             "/fake/source/casebook_demo.c", "/fake/source/queue.c", "-o", "/fake/casebook_demo"],
                 "binary": descriptor("casebook_demo", binary),
                 "support_files": [descriptor(name, (self.base / name).read_bytes()) for name in
                                   ("compiler.log", "source_revision.txt", "run_verification.sh")],
                 "native_build_verified": True, "target_execution_verified": True}
        write_json(self.base / "build.json", build)
        rows = ["scenario\texit_code\texpected_exit_code"]
        for name, settings in verify.SCENARIOS.items():
            case = self.base / name
            case.mkdir()
            meta, streams, responses, ledger = synthetic_case(name, revision)
            write_json(case / "run_meta.json", meta)
            write_json(case / "responses.json", responses)
            write_json(case / "telemetry.json", ledger)
            for role, events in streams.items():
                (case / (role + ".events.jsonl")).write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
            log = self.base / "logs" / name
            log.mkdir(parents=True)
            argv = ["/fake/target/executed_casebook_demo", "--out", "/fake/target/" + name,
                    "--run-id", "unit-session-" + name, "--session-id", "unit-session", "--source-revision", revision]
            for key, value in settings.items():
                argv.extend(("--" + key.replace("_", "-"), str(value)))
            (log / "argv.txt").write_text("\n".join(argv) + "\n", encoding="utf-8")
            for filename in ("stdout.log", "stderr.log", "started_utc.txt", "finished_utc.txt"):
                (log / filename).write_text("SYNTHETIC UNIT TEST\n", encoding="utf-8")
            if name == "interrupt":
                (log / "injected_signal.txt").write_text("SIGTERM\n", encoding="utf-8")
            exit_code = 0 if name in {"baseline", "async"} else 1
            rows.append(f"{name}\t{exit_code}\t{exit_code}")
        (self.base / "results.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8")

    def inspect(self):
        return verify.inspect_suite(self.base)[0]

    def test_consistent_records_never_attest_native_execution(self):
        report = self.inspect()
        failures = [c for c in report["checks"] if c["state"] != "pass"]
        failures.extend(case for case in report["scenarios"] if case["state"] != "pass")
        self.assertEqual(report["state"], "pass", failures)
        self.assertFalse(report["native_build_verified"])
        self.assertFalse(report["target_execution_verified"])
        self.assertIn("Not authenticated", report["authenticity"])

    def test_actual_binary_must_match_build_hash(self):
        with (self.base / "executed_casebook_demo").open("ab") as handle:
            handle.write(b"changed")
        report = self.inspect()
        self.assertEqual(report["state"], "fail")
        self.assertEqual(next(c for c in report["checks"] if c["name"] == "executed_binary_matches_build")["state"], "fail")

    def test_signal_negative_needs_application_and_runner_signal_evidence(self):
        (self.base / "logs/interrupt/injected_signal.txt").unlink()
        report = self.inspect()
        case = next(c for c in report["scenarios"] if c["name"] == "interrupt")
        self.assertEqual(case["state"], "fail")
        self.assertEqual(next(c for c in case["checks"] if c["name"] == "actual_signal_recorded")["state"], "fail")

    def test_negative_exit_without_failure_records_does_not_pass(self):
        path = self.base / "timeout/telemetry.json"
        ledger = json.loads(path.read_text())
        ledger["failed_ids"] = []
        write_json(path, ledger)
        case = next(c for c in self.inspect()["scenarios"] if c["name"] == "timeout")
        self.assertEqual(case["state"], "fail")
        self.assertEqual(next(c for c in case["checks"] if c["name"] == "actual_timeout_recorded")["state"], "fail")

    def test_missing_summary_cannot_be_expected_negative_success(self):
        path = self.base / "drain-expiry/worker.events.jsonl"
        path.write_text("\n".join(path.read_text().splitlines()[:-1]) + "\n", encoding="utf-8")
        case = next(c for c in self.inspect()["scenarios"] if c["name"] == "drain-expiry")
        self.assertEqual(next(c for c in case["checks"] if c["name"] == "complete_capture")["state"], "fail")

    def test_tampered_command_and_weakened_budget_are_rejected(self):
        path = self.base / "logs/async/argv.txt"
        path.write_text(path.read_text().replace("--mode\nasync", "--mode\nbaseline"), encoding="utf-8")
        path = self.base / "async/run_meta.json"
        meta = json.loads(path.read_text())
        meta["policy"]["budget_ns"] = "999999999"
        write_json(path, meta)
        case = next(c for c in self.inspect()["scenarios"] if c["name"] == "async")
        self.assertEqual(next(c for c in case["checks"] if c["name"] == "recorded_command")["state"], "fail")
        self.assertEqual(next(c for c in case["checks"] if c["name"] == "native_contract")["state"], "fail")

    def test_duplicate_or_missing_scenarios_are_rejected(self):
        path = self.base / "results.tsv"
        path.write_text(path.read_text().replace("timeout\t1\t1", "async\t1\t1"), encoding="utf-8")
        self.assertEqual(self.inspect()["state"], "fail")

    def test_malformed_build_metadata_is_a_reported_failure(self):
        path = self.base / "build.json"
        original = json.loads(path.read_text())
        for key, value in (("target", ["gcc_ntox86_64"]), ("compiler_inventory", {"qcc_targets": None}),
                           ("support_files", [{"path": {"bad": "type"}}])):
            with self.subTest(key=key):
                malformed = deepcopy(original)
                malformed[key] = value
                write_json(path, malformed)
                self.assertEqual(self.inspect()["state"], "fail")

    def test_symlink_input_is_rejected(self):
        path = self.base / "compiler.log"
        path.rename(self.base / "real-compiler.log")
        try:
            path.symlink_to(self.base / "real-compiler.log")
        except OSError:
            self.skipTest("Host cannot create test symlinks.")
        self.assertEqual(self.inspect()["state"], "fail")

    def test_written_reports_are_reviewable_and_outputs_are_exclusive(self):
        output = Path(self.tmp.name) / "review"
        result = verify.inspect_suite(self.base)
        report = verify.write_results(output, result)
        self.assertTrue((output / "NATIVE_VERIFICATION.json").is_file())
        self.assertTrue((output / "async.report.html").is_file())
        self.assertEqual(len(report["output_files"]), 19)
        raw = json.loads((output / "async.capture.json").read_text())
        self.assertFalse(raw["manifest"]["verification"]["target_execution_verified"])
        with self.assertRaisesRegex(verify.VerificationError, "Output exists"):
            verify.write_results(output, result)


class RecordedBuildTests(unittest.TestCase):
    def test_absent_qcc_records_not_run_without_compiling(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(doctor.shutil, "which", return_value=None):
            output = Path(tmp) / "build"
            record = doctor.record_build(output, "gcc_ntox86_64")
            self.assertEqual(record["status"], "NOT_RUN")
            self.assertIsNone(record["command"])
            self.assertIsNone(record["binary"])
            self.assertFalse(record["target_execution_verified"])
            self.assertTrue((output / "build.json").is_file())
            self.assertTrue((output / "source/stop.h").is_file())
            self.assertEqual((output / "source_revision.txt").read_bytes(),
                             (record["source_revision"] + "\n").encode("ascii"))

    def test_recorded_build_refuses_unlisted_target_and_existing_output(self):
        inventory = {"qcc_available": True, "qcc_targets": ["gcc_ntoaarch64le"]}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(doctor, "inventory", return_value=inventory), \
                mock.patch.object(doctor.subprocess, "run") as process:
            output = Path(tmp) / "build"
            record = doctor.record_build(output, "gcc_ntox86_64")
            self.assertEqual(record["status"], "NOT_RUN")
            process.assert_not_called()
            with self.assertRaisesRegex(ValueError, "already exists"):
                doctor.record_build(output, "gcc_ntox86_64")

    def test_target_runner_refuses_host_execution(self):
        if platform.system() == "QNX" or not shutil.which("sh"):
            self.skipTest("This guard test requires a non-QNX POSIX host.")
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "must-not-exist"
            result = subprocess.run(["sh", str(ROOT / "qnx-sample/run_verification.sh"), tmp, str(output), "test"],
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 2)
            self.assertIn("must run on QNX 8", result.stderr)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
