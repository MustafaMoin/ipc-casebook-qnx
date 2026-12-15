#!/usr/bin/env python3
"""Record actual host validation; never upgrade native/browser status by inference."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ipc_casebook import __version__


class RecordedResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.cases = []

    def addSuccess(self, test):
        super().addSuccess(test)
        self.cases.append({"id": test.id(), "status": "PASS"})

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.cases.append({"id": test.id(), "status": "FAIL"})

    def addError(self, test, err):
        super().addError(test, err)
        self.cases.append({"id": test.id(), "status": "ERROR"})

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self.cases.append({"id": test.id(), "status": "SKIP", "reason": reason})


def check(command):
    started = time.monotonic()
    try:
        completed = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=60)
        return {"command": command, "status": "PASS" if completed.returncode == 0 else "FAIL",
                "returncode": completed.returncode, "seconds": round(time.monotonic() - started, 4),
                "output": completed.stdout + completed.stderr}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"command": command, "status": "NOT_RUN", "reason": str(exc)}


def source_digest():
    entries = []
    for directory in ("ipc_casebook", "qnx-sample", "scripts", "tests"):
        for path in sorted((ROOT / directory).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and "build" not in path.parts:
                entries.append({"path": path.relative_to(ROOT).as_posix(), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    encoded = json.dumps(entries, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest(), entries


def main():
    os.chdir(ROOT)
    output = ROOT / "evidence"
    output.mkdir(exist_ok=True)
    stream = io.StringIO()
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT))
    started = time.monotonic()
    result = unittest.TextTestRunner(stream=stream, verbosity=2, resultclass=RecordedResult).run(suite)
    checks = [check([sys.executable, "-m", "compileall", "-q", "ipc_casebook", "scripts", "tests"])]
    checks.append(check([sys.executable, "scripts/check_ui_static.py"]))
    node = shutil.which("node")
    checks.append(check([node, "--check", "ipc_casebook/static/app.js"]) if node else
                  {"command": ["node", "--check", "ipc_casebook/static/app.js"], "status": "NOT_RUN", "reason": "Node is unavailable; it is optional for static validation."})
    if shutil.which("sh"):
        for script in ("start.sh", "qnx-sample/run_pair.sh", "qnx-sample/run_verification.sh"):
            checks.append(check(["sh", "-n", script]))
    doctor = check([sys.executable, "scripts/qnx_doctor.py"])
    try:
        environment = json.loads(doctor.get("output", "{}"))
    except json.JSONDecodeError:
        environment = {"status": "error", "diagnostic": doctor}
    now = datetime.now(timezone.utc)
    source_hash, files = source_digest()
    record = {
        "schema_version": "casebook.validation.v1", "product_version": __version__,
        "recorded_at_utc": now.isoformat(), "recorded_at_pakistan": now.astimezone(timezone(timedelta(hours=5))).isoformat(),
        "environment": {"python": platform.python_version(), "system": platform.system(), "machine": platform.machine(),
                        "runtime_dependencies": "Python standard library only", "cc_available": shutil.which("cc") is not None},
        "source_sha256": source_hash, "source_files": files,
        "automated_host_tests": {"status": "PASS" if result.wasSuccessful() else "FAIL", "run": result.testsRun,
            "passed": sum(case["status"] == "PASS" for case in result.cases), "failed": len(result.failures),
            "errors": len(result.errors), "skipped": len(result.skipped), "seconds": round(time.monotonic() - started, 4),
            "cases": result.cases},
        "static_checks": checks,
        "native_qnx": {"status": "NOT_RUN", "reason": "No native build/target run is performed by this host validation script.", "doctor": environment},
        "rendered_browser": {"status": "NOT_RUN", "reason": "Run scripts/browser_smoke.py with an installed supported browser and retain its separate result."},
        "claims": {"synthetic_fixtures_are_qnx_measurements": False, "qnx_target_verified": False,
                   "ui_visual_review_verified": False, "published": False, "hackathon_submitted": False},
    }
    (output / "VALIDATION.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    log = stream.getvalue() + "\nSTATIC CHECKS\n" + json.dumps(checks, indent=2) + "\n"
    (output / "VALIDATION.log").write_text(log, encoding="utf-8")
    (output / "QNX_ENVIRONMENT.json").write_text(json.dumps(environment, indent=2) + "\n", encoding="utf-8")
    for case in result.cases:
        if case["status"] in ("FAIL", "ERROR"):
            print(case["status"] + ": " + case["id"], file=sys.stderr)
    for item in checks:
        if item["status"] == "FAIL":
            print("FAIL: " + " ".join(item["command"]), file=sys.stderr)
    print(json.dumps({"tests": record["automated_host_tests"]["run"], "passed": record["automated_host_tests"]["passed"],
                      "failures": len(result.failures), "errors": len(result.errors), "skipped": len(result.skipped),
                      "source_sha256": source_hash, "report": "evidence/VALIDATION.json",
                      "native_qnx": "NOT_RUN", "rendered_browser": "NOT_RUN"}, indent=2))
    return 0 if result.wasSuccessful() and all(item["status"] != "FAIL" for item in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
