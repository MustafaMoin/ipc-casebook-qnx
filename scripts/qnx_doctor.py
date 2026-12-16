#!/usr/bin/env python3
"""Inventory the SDK, or explicitly record a real qcc build. Never attest a target."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
SOURCE_FILES = ("casebook_demo.c", "queue.c", "queue.h", "stop.h")
BUILD_FLAGS = ("-std=c11", "-D_QNX_SOURCE=1", "-Wall", "-Wextra", "-Werror", "-O2", "-g")


def inventory() -> dict:
    qcc = shutil.which("qcc")
    result = {
        "schema_version": "casebook.doctor.v1",
        "host_os": platform.system(),
        "host_architecture": platform.machine(),
        "python_version": platform.python_version(),
        "qcc_available": qcc is not None,
        "qcc_path": qcc,
        "qcc_version": None,
        "qcc_targets": [],
        "qemu_x86_64_available": shutil.which("qemu-system-x86_64") is not None,
        "qemu_aarch64_available": shutil.which("qemu-system-aarch64") is not None,
        "native_build_verified": False,
        "target_execution_verified": False,
        "compiler_queries": [],
        "sdk_environment": {key: os.environ.get(key) for key in ("QNX_HOST", "QNX_TARGET", "QCC_CONF_PATH")},
        "issues": [],
    }
    if not qcc:
        result["issues"].append("qcc is absent from PATH. Native compilation and QNX execution are UNVERIFIED. Host replay can still run.")
        return result
    for arg, key in (("--version", "qcc_version"), ("-V", "qcc_targets")):
        try:
            proc = subprocess.run([qcc, arg], capture_output=True, text=True,
                                  timeout=15, check=False)
            output = (proc.stdout + "\n" + proc.stderr).strip()[:12000]
            result["compiler_queries"].append({"command": [qcc, arg], "returncode": proc.returncode,
                                                "output": output, "output_truncated": len(proc.stdout + proc.stderr) > 12000})
            if key == "qcc_version":
                result[key] = output
            else:
                result[key] = sorted(set(re.findall(r"gcc_nto[a-zA-Z0-9_]+", output)))
                result["qcc_target_query_output"] = output
            # qcc -V can use a nonzero status when listing choices without input.
            if proc.returncode and not output:
                result["issues"].append(f"qcc {arg} returned {proc.returncode} without diagnostic output.")
        except (OSError, subprocess.TimeoutExpired) as exc:
            result["issues"].append(f"qcc {arg} inspection failed: {type(exc).__name__}")
    result["issues"].append("SDK presence is inventory only; build/run verification requires saved actual evidence.")
    return result


def source_identity(root: Path = ROOT) -> tuple[str, list[dict]]:
    entries = []
    for name in SOURCE_FILES:
        path = root / "qnx-sample" / name
        raw = path.read_bytes()
        entries.append({"path": f"qnx-sample/{name}", "size_bytes": len(raw),
                        "sha256": hashlib.sha256(raw).hexdigest()})
    encoded = json.dumps(entries, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "src-" + hashlib.sha256(encoded).hexdigest()[:32], entries


def record_build(output: Path, target: str, root: Path = ROOT) -> dict:
    """Record actual subprocess evidence; an SDK/filename is not authentication."""
    if not re.fullmatch(r"gcc_nto(?:x86_64|aarch64le)", target):
        raise ValueError("Choose the installed C target gcc_ntox86_64 or gcc_ntoaarch64le.")
    if output.exists() or output.is_symlink():
        raise ValueError("Build output already exists; choose a fresh directory.")
    revision, entries = source_identity(root)
    sdk = inventory()
    output.mkdir(parents=False)
    output = output.resolve()
    source = output / "source"
    source.mkdir()
    for name, entry in zip(SOURCE_FILES, entries):
        shutil.copyfile(root / "qnx-sample" / name, source / name)
        if hashlib.sha256((source / name).read_bytes()).hexdigest() != entry["sha256"]:
            raise ValueError("Native source changed during snapshotting; start again in a fresh output directory.")
    # These are this project's source/scripts only, never SDK or system images.
    shutil.copyfile(root / "qnx-sample/run_verification.sh", output / "run_verification.sh")
    (output / "source_revision.txt").write_text(revision + "\n", encoding="utf-8", newline="\n")
    record = {
        "schema_version": "casebook.native-build.v1",
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "NOT_RUN", "target": target, "source_revision": revision,
        "source_files": entries, "compiler_inventory": sdk, "command": None,
        "returncode": None, "duration_seconds": None, "binary": None,
        "native_build_verified": False, "target_execution_verified": False,
        "provenance_note": "Local command and byte records, not authenticated compiler or runtime attestation. Review the compiler, source snapshot and target evidence.",
    }
    log_path = output / "compiler.log"
    reason = None
    if not sdk["qcc_available"]:
        reason = "qcc is absent from PATH; no build was attempted. Initialize an authorized QNX SDP 8 installation."
    elif target not in sdk["qcc_targets"]:
        reason = "The requested target was not reported by qcc -V; inspect the saved inventory and select an installed target."
    if reason:
        record["reason"] = reason
        log_path.write_text(reason + "\n", encoding="utf-8")
    else:
        command = [sdk["qcc_path"], f"-V{target}", *BUILD_FLAGS,
                   str(source / "casebook_demo.c"), str(source / "queue.c"),
                   "-o", str(output / "casebook_demo")]
        record["command"] = command
        started = time.monotonic()
        try:
            with log_path.open("xb") as log:
                proc = subprocess.run(command, cwd=source, stdout=log, stderr=subprocess.STDOUT,
                                      timeout=60, check=False)
            record["returncode"] = proc.returncode
            binary = output / "casebook_demo"
            if proc.returncode == 0 and binary.is_file() and binary.stat().st_size > 0:
                raw = binary.read_bytes()
                record["status"] = "RECORDED"
                record["binary"] = {"path": "casebook_demo", "size_bytes": len(raw),
                                    "sha256": hashlib.sha256(raw).hexdigest()}
            else:
                record["status"] = "FAIL"
                record["reason"] = "The compiler returned an error or did not produce a nonempty executable."
        except (OSError, subprocess.TimeoutExpired) as exc:
            record["status"] = "FAIL"
            record["reason"] = f"Build invocation failed: {type(exc).__name__}: {exc}"
        record["duration_seconds"] = round(time.monotonic() - started, 6)
    # Save hashes for the compiler log and exact target runner that will be copied.
    record["support_files"] = []
    for name in ("compiler.log", "source_revision.txt", "run_verification.sh"):
        raw = (output / name).read_bytes()
        record["support_files"].append({"path": name, "size_bytes": len(raw),
                                         "sha256": hashlib.sha256(raw).hexdigest()})
    (output / "build.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-sdk", action="store_true", help="Exit 2 when qcc is unavailable.")
    parser.add_argument("--record-build", type=Path, metavar="NEW_DIR", help="Run actual qcc and preserve source, command, compiler output and binary hashes.")
    parser.add_argument("--target", help="Installed C target, required with --record-build.")
    args = parser.parse_args()
    if args.record_build:
        if not args.target:
            parser.error("--record-build requires --target from the local qcc -V listing.")
        try:
            data = record_build(args.record_build, args.target)
        except (ValueError, OSError) as exc:
            parser.exit(2, f"build recording failed: {exc}\n")
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0 if data["status"] == "RECORDED" else 2
    if args.target:
        parser.error("--target is used only with --record-build.")
    data = inventory()
    print(json.dumps(data, indent=2, ensure_ascii=False))
    return 2 if args.require_sdk and not data["qcc_available"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
