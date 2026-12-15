#!/usr/bin/env python3
"""Verify recorded native-suite outcomes and package evidence; never infer authenticity."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from ipc_casebook.engine import CaptureError, ENGINE_VERSION, analyze_capture, compare_analyses
from ipc_casebook.reports import render_report
from package_capture import PackageError, _json, build_capture, write_capture
from qnx_doctor import BUILD_FLAGS, source_identity

SCENARIOS = {
    "baseline": {"mode": "baseline", "requests": 64, "queue_capacity": 64, "delay_ms": 20, "timeout_ms": 1000, "drain_ms": 10000},
    "async": {"mode": "async", "requests": 64, "queue_capacity": 64, "delay_ms": 20, "timeout_ms": 1000, "drain_ms": 10000},
    "queue-full": {"mode": "async", "requests": 64, "queue_capacity": 1, "delay_ms": 500, "timeout_ms": 2000, "drain_ms": 10000},
    "timeout": {"mode": "async", "requests": 8, "queue_capacity": 8, "delay_ms": 200, "timeout_ms": 10, "drain_ms": 2000},
    "drain-expiry": {"mode": "async", "requests": 32, "queue_capacity": 32, "delay_ms": 100, "timeout_ms": 1000, "drain_ms": 1},
    "interrupt": {"mode": "async", "requests": 64, "queue_capacity": 64, "delay_ms": 100, "timeout_ms": 2000, "drain_ms": 10000},
}
MAX_FILE_BYTES = 50 * 1024 * 1024


class VerificationError(ValueError):
    pass


class Inputs:
    """Read only selected local evidence. No input text is ever executed."""
    def __init__(self, directory: Path):
        if directory.is_symlink() or not directory.is_dir():
            raise VerificationError("Suite input must be a real directory, not a symlink.")
        self.base = directory.resolve()
        self.files = {}

    def read(self, name: str) -> bytes:
        relative = Path(name)
        if relative.is_absolute() or any(p in {".", ".."} for p in relative.parts) or "\\" in name:
            raise VerificationError("Unsafe evidence path.")
        path = self.base / relative
        for part in (path, *path.parents):
            if part == self.base:
                break
            if part.is_symlink():
                raise VerificationError(f"Symlink evidence is not accepted: {name}")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        fd = os.open(path, flags)
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE_BYTES:
                raise VerificationError(f"Evidence is not a regular file within the size limit: {name}")
            raw = handle.read(MAX_FILE_BYTES + 1)
        if len(raw) > MAX_FILE_BYTES:
            raise VerificationError(f"Evidence exceeds the size limit: {name}")
        self.files[name] = {"path": name, "size_bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
        return raw

    def text(self, name: str) -> str:
        return self.read(name).decode("utf-8").strip()


def _check(checks: list, name: str, passed: bool, detail: str) -> None:
    checks.append({"name": name, "state": "pass" if passed else "fail", "detail": detail})


def _ids(value) -> set[str] | None:
    if not isinstance(value, list) or any(not isinstance(v, str) for v in value) or len(set(value)) != len(value):
        return None
    return set(value)


def evaluate_outcome(name: str, capture: dict, analysis: dict, exit_code: int,
                     injected_signal: str | None = None) -> list[dict]:
    """Check a known fixture's outcomes, separate from provenance and build checks."""
    checks = []
    positive = name in {"baseline", "async"}
    raw_status = capture["manifest"].get("capture_status", {})
    status = raw_status if isinstance(raw_status, dict) else {}
    telemetry = capture.get("telemetry", {})
    events = capture.get("events", [])
    expected_exit = 0 if positive else 1
    _check(checks, "process_exit", type(exit_code) is int and exit_code == expected_exit,
           f"Recorded exit {exit_code}; expected {expected_exit}. A negative exit alone is insufficient.")
    _check(checks, "complete_capture", analysis["quality"]["state"] == "pass",
           f"Core evidence quality is {analysis['quality']['state']}; loss, missing summaries or malformed events do not pass a negative case.")
    _check(checks, "explicit_run_status", isinstance(raw_status, dict) and type(status.get("run_error")) is int and
           status["run_error"] == expected_exit, "The capture's explicit run status must agree with the expected outcome.")
    expected = {f"item{i:06d}" for i in range(1, SCENARIOS[name]["requests"] + 1)}
    stages = {key: _ids(telemetry.get(key)) for key in
              ("expected_ids", "accepted_ids", "completed_ids", "failed_ids", "rejected_ids")}
    valid = all(value is not None for value in stages.values())
    accepted, completed, failed, rejected = (stages[k] or set() for k in
                                           ("accepted_ids", "completed_ids", "failed_ids", "rejected_ids"))
    accounted = valid and stages["expected_ids"] == expected and not (accepted & rejected or completed & failed)
    accounted = accounted and completed | failed == accepted and accepted | rejected <= expected
    if name != "interrupt":
        accounted = accounted and accepted | rejected == expected
    # Every admitted item needs one terminal record even when the scenario is
    # intentionally unsuccessful. No missing worker output is invented here.
    for kind, ids in (("telemetry.enqueue", accepted), ("telemetry.complete", completed),
                      ("telemetry.failed", failed), ("telemetry.rejected", rejected)):
        observed = [e.get("work_item_id") for e in events if e.get("event_type") == kind]
        accounted = accounted and len(observed) == len(ids) and set(observed) == ids
    _check(checks, "admitted_work_accounted", accounted,
           "Expected identities and all admission/terminal events must reconcile, including accepted work during cancellation.")
    sink = telemetry.get("sink_records")
    sink_ok = isinstance(sink, list)
    sink_ids = set()
    for row in sink if isinstance(sink, list) else []:
        if not isinstance(row, dict) or not isinstance(row.get("work_item_id"), str) or row["work_item_id"] not in accepted:
            sink_ok = False
            continue
        item = row["work_item_id"]
        value = int(item[4:])
        sink_ok = sink_ok and item not in sink_ids and type(row.get("deliveries")) is int and row["deliveries"] == 1
        sink_ok = sink_ok and type(row.get("actual_value")) is int and type(row.get("expected_value")) is int
        sink_ok = sink_ok and row.get("expected_value") == row.get("actual_value") == value
        sink_ids.add(item)
    _check(checks, "sink_payloads_preserved", sink_ok and completed <= sink_ids,
           "All observed sink values/delivery counts must be correct and every acknowledged completion must have a sink record; failed acknowledgements may still have a sink side effect.")
    if positive:
        _check(checks, "functional_equivalence", analysis["functional"]["state"] == "pass" and
               analysis["execution"]["state"] == "pass" and not status.get("interrupted") and
               analysis["summary"]["total_requests"] == SCENARIOS[name]["requests"],
               "Every response, telemetry identity, sink payload and runtime check must succeed.")
    else:
        _check(checks, "failure_visible_to_engine", analysis["summary"]["state"] == "fail" and
               analysis["execution"]["state"] == "fail" and analysis["functional"]["state"] == "fail",
               "The analyzer must preserve the runtime/functional failure instead of treating it as successful timing.")
        if name != "interrupt":
            _check(checks, "no_unexpected_signal", status.get("interrupted") is False,
                   "Queue, timeout and drain cases must not be explained by an unrelated signal.")
    if name == "queue-full":
        responses = {r.get("request_id"): r for r in capture.get("responses", []) if isinstance(r, dict)}
        rejected_responses = all(responses.get("req" + item[4:], {}).get("status") == "error" for item in rejected)
        _check(checks, "explicit_queue_rejection", bool(rejected) and not failed and rejected_responses and
               telemetry.get("drain_complete") is True,
               "At least one request must be explicitly rejected, while admitted work completes and drains.")
    elif name == "timeout":
        _check(checks, "actual_timeout_recorded", bool(failed) and telemetry.get("drain_complete") is False and
               any(e.get("event_type") == "ipc.send.return" and e.get("operation") == "telemetry.write" and
                   e.get("status") == "timeout" for e in events),
               "Require an actual telemetry send timeout and failed work, not merely a nonzero exit.")
    elif name == "drain-expiry":
        _check(checks, "actual_drain_expiry_recorded", bool(failed) and telemetry.get("drain_expired") is True and
               telemetry.get("drain_complete") is False and
               any(e.get("event_type") == "telemetry.failed" and e.get("status") == "timeout" for e in events),
               "Require deadline expiry, incomplete drain and explicit timed-out work identities.")
    elif name == "interrupt":
        _check(checks, "actual_signal_recorded", injected_signal == "SIGTERM" and
               status.get("interrupted") is True and status.get("signal_name") == "SIGTERM" and
               type(status.get("signal_number")) is int and status["signal_number"] > 0 and
               (bool(failed) or accepted | rejected != expected),
               "The runner and application must both record SIGTERM with interrupted or cancelled work.")
    return checks


def inspect_suite(directory: Path) -> tuple[dict, dict, dict, dict | None]:
    inputs = Inputs(directory)
    checks, captures, analyses, scenario_results = [], {}, {}, []
    comparison = None
    report = {"schema_version": "casebook.native-verification.v1", "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
              "scope": "Host verification of supplied command, build and application records only",
              "engine_version": ENGINE_VERSION, "state": "fail", "checks": checks, "scenarios": scenario_results,
              "native_build_verified": False, "target_execution_verified": False,
              "authenticity": "Not authenticated. Files, hashes, compiler names and uname records can be supplied or edited by an operator.",
              "limitations": ["A passing record check applies only to these captured scenarios.",
                              "This is application-call timing, not a kernel scheduler trace or a hard real-time guarantee.",
                              "Native execution remains a separate operator-reviewed claim; no verification flag is promoted by this script."]}
    try:
        _check(checks, "suite_completed", inputs.text("suite_version.txt") == "casebook.native-suite.v1" and
               inputs.text("suite_complete.txt") == "complete", "A supported, fully collected suite is required.")
        session = inputs.text("session_id.txt")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,40}", session) or session in {".", ".."}:
            raise VerificationError("Invalid session identifier.")
        os_name, release, architecture = (inputs.text(name) for name in
                                         ("target_os.txt", "target_release.txt", "target_architecture.txt"))
        _check(checks, "declared_qnx_target", os_name == "QNX" and release.startswith("8.") and bool(architecture),
               "Recorded uname must declare QNX 8.x; this is consistency evidence, not OS authentication.")
        for name in ("target_uname.txt", "started_utc.txt", "finished_utc.txt"):
            _check(checks, name, bool(inputs.text(name)), "Preserve the actual target command output.")
        _check(checks, "collection_exit", inputs.text("collection_exit_code.txt") == "0",
               "The target collector must have finished every expected process outcome without its watchdog.")
        revision, source_files = source_identity()
        build = _json(inputs.read("build.json"), "build.json")
        if not isinstance(build, dict):
            raise VerificationError("build.json must be an object.")
        _check(checks, "source_matches_this_release", build.get("source_revision") == revision and
               build.get("source_files") == source_files and inputs.text("source_revision.txt") == revision,
               "Recorded native source hashes must match this checkout; verify older captures with their matching release.")
        inventory = build.get("compiler_inventory", {})
        command = build.get("command", [])
        target = build.get("target")
        if target not in ("gcc_ntox86_64", "gcc_ntoaarch64le"):
            raise VerificationError("Unsupported build target.")
        if (not isinstance(inventory, dict) or not isinstance(inventory.get("qcc_targets"), list) or
                any(not isinstance(t, str) for t in inventory["qcc_targets"]) or
                not isinstance(inventory.get("qcc_version"), str)):
            raise VerificationError("Invalid compiler inventory.")
        command_ok = (isinstance(inventory, dict) and isinstance(command, list) and len(command) == len(BUILD_FLAGS) + 6 and
                      all(isinstance(v, str) for v in command) and command[0] == inventory.get("qcc_path") and
                      command[1] == f"-V{target}" and command[2:2 + len(BUILD_FLAGS)] == list(BUILD_FLAGS) and
                      command[-2] == "-o" and command[-4].replace("\\", "/").endswith("/casebook_demo.c") and
                      command[-3].replace("\\", "/").endswith("/queue.c") and
                      command[-1].replace("\\", "/").endswith("/casebook_demo"))
        _check(checks, "recorded_compiler_success", build.get("schema_version") == "casebook.native-build.v1" and
               build.get("status") == "RECORDED" and type(build.get("returncode")) is int and build["returncode"] == 0 and
               command_ok and inventory.get("qcc_available") is True and bool(inventory.get("qcc_version")) and
               target in inventory.get("qcc_targets", []),
               "Require the actual qcc command, selected installed target, compiler diagnostics and successful exit record.")
        binary = inputs.read("executed_casebook_demo")
        descriptor = build.get("binary", {})
        _check(checks, "executed_binary_matches_build", isinstance(descriptor, dict) and
               descriptor.get("size_bytes") == len(binary) and descriptor.get("sha256") == hashlib.sha256(binary).hexdigest(),
               "The target runner executes this preserved copy; its bytes must match the build descriptor.")
        machine = int.from_bytes(binary[18:20], "little") if len(binary) >= 20 else None
        _check(checks, "binary_architecture", binary[:6] == b"\x7fELF\x02\x01" and
               machine == {"gcc_ntox86_64": 62, "gcc_ntoaarch64le": 183}.get(target) and machine is not None,
               "Require a 64-bit little-endian ELF for the selected architecture; an ELF header does not establish its OS.")
        support = build.get("support_files", [])
        if not isinstance(support, list) or any(not isinstance(v, dict) for v in support):
            raise VerificationError("Invalid build support file descriptors.")
        support_names = [v.get("path") for v in support]
        if any(not isinstance(name, str) for name in support_names):
            raise VerificationError("Invalid build support file path.")
        _check(checks, "build_support_inventory", len(support_names) == 3 and set(support_names) ==
               {"compiler.log", "source_revision.txt", "run_verification.sh"}, "Keep the compiler log and exact deployed runner with the build record.")
        for name in ("compiler.log", "source_revision.txt", "run_verification.sh"):
            raw = inputs.read(name)
            matches = [v for v in support if v.get("path") == name]
            _check(checks, "build_support:" + name, len(matches) == 1 and matches[0].get("sha256") == hashlib.sha256(raw).hexdigest()
                   and matches[0].get("size_bytes") == len(raw), "Support bytes must agree with the build descriptor.")
        _check(checks, "runner_matches_this_release", inputs.read("run_verification.sh") ==
               (ROOT / "qnx-sample/run_verification.sh").read_bytes(), "Use the target runner from this verifier's release.")
        rows = list(csv.DictReader(io.StringIO(inputs.text("results.tsv")), delimiter="\t"))
        if len(rows) != len(SCENARIOS) or {row.get("scenario") for row in rows} != set(SCENARIOS):
            raise VerificationError("results.tsv must contain exactly the six declared scenarios.")
        exits = {}
        for row in rows:
            if set(row) != {"scenario", "exit_code", "expected_exit_code"}:
                raise VerificationError("Invalid result columns.")
            if not isinstance(row.get("exit_code"), str) or not re.fullmatch(r"[0-9]{1,3}", row["exit_code"]):
                raise VerificationError("Invalid process exit code.")
            exits[row["scenario"]] = int(row["exit_code"])
            expected = 0 if row["scenario"] in {"baseline", "async"} else 1
            _check(checks, "runner_expectation:" + row["scenario"], row["expected_exit_code"] == str(expected),
                   "The negative-case expectation must not be edited to match an unrelated failure.")
        for name, settings in SCENARIOS.items():
            case_checks = []
            scenario_result = {"name": name, "state": "fail", "checks": case_checks}
            scenario_results.append(scenario_result)
            try:
                capture = build_capture(inputs.base / name)
                captures[name] = capture
                for item in capture["manifest"]["files"]:
                    descriptor = dict(item, path=f"{name}/{item['path']}")
                    inputs.files[descriptor["path"]] = descriptor
                manifest = capture["manifest"]
                _check(case_checks, "fixture_metadata", json.dumps(manifest.get("scenario"), sort_keys=True) == json.dumps(settings, sort_keys=True) and
                       manifest.get("source_kind") == "qnx_app_capture" and manifest.get("source_revision") == revision and
                       manifest.get("run_id") == f"{session}-{name}" and manifest.get("target_session_id") == session and
                       manifest.get("clock_domain_id") == f"{session}:CLOCK_MONOTONIC" and
                       manifest.get("target") == {"os": os_name, "version": release, "architecture": architecture,
                                                  "profile": "one-process-private-native-channels"},
                       "The actual capture must match the scenario, source, target and session; no fixture is relabeled.")
                _check(case_checks, "native_contract", manifest.get("workload_id") ==
                       f"control.v1.n{settings['requests']}.delay{settings['delay_ms']}.timeout{settings['timeout_ms']}" and
                       manifest.get("response_contract") == "control.response.v1:value=2*request+1;telemetry_accepted=true" and
                       manifest.get("instrumentation_version") == "buffered-app-spans.v1" and
                       capture.get("policy") == {"operation": "control.request", "budget_ns": "10000000"},
                       "Keep the emitted workload, response contract, instrumentation and 10 ms policy intact.")
                roles = ["client", "controller", "telemetry"] + ([] if name == "baseline" else ["worker"])
                _check(case_checks, "native_producers", manifest.get("expected_producers") == roles and
                       len(capture["events"]) <= 13 * settings["requests"] + 6,
                       "Require the expected role threads and bounded event inventory from this producer.")
                for log in ("argv.txt", "stdout.log", "stderr.log", "started_utc.txt", "finished_utc.txt"):
                    inputs.read(f"logs/{name}/{log}")
                argv = inputs.read(f"logs/{name}/argv.txt").decode("utf-8").splitlines()
                argv_ok = bool(argv) and argv[0].startswith("/") and argv[0].endswith("/executed_casebook_demo")
                if argv_ok:
                    target_parent = argv[0][:-len("executed_casebook_demo")]
                    expected_argv = [argv[0], "--out", target_parent + name, "--run-id", f"{session}-{name}",
                                     "--session-id", session, "--source-revision", revision]
                    for key, value in settings.items():
                        expected_argv.extend(("--" + key.replace("_", "-"), str(value)))
                    argv_ok = argv == expected_argv
                _check(case_checks, "recorded_command", argv_ok,
                       "The recorded argument vector must use this scenario's exact options and identities.")
                _check(case_checks, "no_watchdog", not (inputs.base / "logs" / name / "watchdog.txt").exists(),
                       "A watchdog termination is not an expected native negative result.")
                signal_path = inputs.base / "logs" / name / "injected_signal.txt"
                injected = inputs.text(f"logs/{name}/injected_signal.txt") if signal_path.exists() else None
                analysis = analyze_capture(capture)
                analyses[name] = analysis
                case_checks.extend(evaluate_outcome(name, capture, analysis, exits[name], injected))
                scenario_result["analysis_id"] = analysis["analysis_id"]
                scenario_result["summary"] = analysis["summary"]
                scenario_result["state"] = "pass" if all(c["state"] == "pass" for c in case_checks) else "fail"
            except (OSError, ValueError, UnicodeError, CaptureError, PackageError) as exc:
                _check(case_checks, "usable_evidence", False, str(exc))
        if "baseline" in analyses and "async" in analyses:
            _check(checks, "baseline_problem_observed", analyses["baseline"]["summary"]["budget_misses"] > 0 and
                   any(f["rule_id"] == "R002" for f in analyses["baseline"]["findings"]),
                   "The deliberately delayed baseline must actually show over-budget calls and nested IPC before a fix is claimed.")
            comparison = compare_analyses(analyses["baseline"], analyses["async"])
            _check(checks, "before_after_verdict", comparison["state"] == "pass",
                   f"Actual same-workload comparison is {comparison['state']}; candidate timing and functional checks must pass.")
            report["comparison"] = {"comparison_id": comparison["comparison_id"], "state": comparison["state"],
                                    "metrics": comparison["metrics"], "functional": comparison["functional"]}
        else:
            _check(checks, "before_after_verdict", False, "A usable baseline and candidate are both required.")
    except (OSError, ValueError, UnicodeError, CaptureError, PackageError) as exc:
        _check(checks, "usable_suite", False, str(exc))
    report["input_files"] = sorted(inputs.files.values(), key=lambda item: item["path"])
    report["state"] = "pass" if checks and len(scenario_results) == len(SCENARIOS) and all(
        c["state"] == "pass" for c in checks + scenario_results) else "fail"
    return report, captures, analyses, comparison


def write_results(output: Path, result: tuple) -> dict:
    if output.exists() or output.is_symlink():
        raise VerificationError("Output exists; choose a fresh verification directory.")
    output.mkdir()
    report, captures, analyses, comparison = result
    artifacts = []
    for name, capture in captures.items():
        filename = f"{name}.capture.json"
        write_capture(capture, output / filename)
        artifacts.append(filename)
    for name, analysis in analyses.items():
        filename = f"{name}.analysis.json"
        (output / filename).write_text(json.dumps(analysis, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        artifacts.append(filename)
        filename = f"{name}.report.html"
        (output / filename).write_text(render_report(analysis, comparison if name == "async" else None), encoding="utf-8")
        artifacts.append(filename)
    if comparison is not None:
        (output / "comparison.json").write_text(json.dumps(comparison, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        artifacts.append("comparison.json")
    report["output_files"] = [{"path": name, "sha256": hashlib.sha256((output / name).read_bytes()).hexdigest(),
                               "size_bytes": (output / name).stat().st_size} for name in artifacts]
    (output / "NATIVE_VERIFICATION.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Complete directory copied from run_verification.sh")
    parser.add_argument("--output", required=True, type=Path, help="Fresh host directory for packaged captures and the verification report")
    args = parser.parse_args()
    try:
        report = write_results(args.output, inspect_suite(args.directory))
    except (OSError, ValueError, PackageError) as exc:
        parser.exit(2, f"native record verification failed: {exc}\n")
    print(json.dumps({"recorded_check_state": report["state"], "report": str(args.output / "NATIVE_VERIFICATION.json"),
                      "native_build_verified": False, "target_execution_verified": False,
                      "scope": report["scope"]}, indent=2))
    return 0 if report["state"] == "pass" else 3


if __name__ == "__main__":
    raise SystemExit(main())
