#!/usr/bin/env python3
"""Read-only SDK inventory. Finding qcc never attests a native build or run."""
from __future__ import annotations

import argparse
import json
import platform
import re
import shutil
import subprocess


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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-sdk", action="store_true", help="Exit 2 when qcc is unavailable.")
    args = parser.parse_args()
    data = inventory()
    print(json.dumps(data, indent=2, ensure_ascii=False))
    return 2 if args.require_sdk and not data["qcc_available"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
