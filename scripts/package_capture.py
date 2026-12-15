#!/usr/bin/env python3
"""Package an explicit native/fixture capture directory; never infer authenticity."""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import stat

MAX_TOTAL_BYTES = 50 * 1024 * 1024
MAX_EVENTS = 100_000
MAX_LINE_BYTES = 64 * 1024
SOURCE_KINDS = {"qnx_app_capture", "external_qnx_recording", "synthetic_fixture"}
REQUIRED = ("run_id", "label", "source_kind", "target_session_id", "clock_domain_id",
            "target", "workload_id", "response_contract", "instrumentation_version",
            "expected_producers", "source_revision", "provenance_note")


class PackageError(ValueError):
    pass


def _object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise PackageError(f"Duplicate JSON object key: {key}")
        obj[key] = value
    return obj


def _json(raw: bytes, label: str):
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_object,
                          parse_constant=lambda value: (_ for _ in ()).throw(PackageError(f"Non-finite JSON number: {value}")))
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise PackageError(f"{label}: invalid JSON ({exc})") from exc


def build_capture(directory: str | Path) -> dict:
    base = Path(directory)
    if base.is_symlink() or not base.is_dir():
        raise PackageError("Capture input must be a real directory, not a symlink.")
    base = base.resolve()
    files = []
    total = 0
    used_names = set()

    def read(name: str) -> bytes:
        nonlocal total
        if not isinstance(name, str) or name in {"", ".", ".."} or Path(name).name != name or "/" in name or "\\" in name:
            raise PackageError("Capture file names must be simple relative basenames.")
        if name in used_names:
            raise PackageError(f"Repeated input file: {name}")
        path = base / name
        if path.is_symlink() or not path.is_file() or path.resolve().parent != base:
            raise PackageError(f"Missing, unsafe or non-regular capture file: {name}")
        # Bound the actual read as well as the advertised size: a concurrently
        # growing file must not force an unbounded allocation. Reject a replaced
        # final-component symlink where the host supports O_NOFOLLOW.
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        fd = os.open(path, flags)
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise PackageError(f"Non-regular capture file: {name}")
            if info.st_size > MAX_TOTAL_BYTES - total:
                raise PackageError("Capture exceeds the 50 MiB uncompressed input limit.")
            raw = handle.read(MAX_TOTAL_BYTES - total + 1)
        total += len(raw)
        if total > MAX_TOTAL_BYTES:
            raise PackageError("Capture changed size or exceeds the input limit.")
        used_names.add(name)
        files.append({"path": name, "size_bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
        return raw

    meta = _json(read("run_meta.json"), "run_meta.json")
    if not isinstance(meta, dict):
        raise PackageError("run_meta.json must contain an object.")
    for key in REQUIRED:
        if key not in meta:
            raise PackageError(f"run_meta.json is missing {key}.")
    for key in ("run_id", "label", "target_session_id", "clock_domain_id", "workload_id",
                "response_contract", "instrumentation_version", "source_revision", "provenance_note"):
        if not isinstance(meta[key], str) or not meta[key].strip():
            raise PackageError(f"Manifest {key} must be a nonempty string.")
    if not isinstance(meta["source_kind"], str) or meta["source_kind"] not in SOURCE_KINDS:
        raise PackageError("Unknown source_kind; no provenance is inferred from a filename.")
    target = meta["target"]
    if not isinstance(target, dict) or not all(isinstance(target.get(k), str) and target[k] for k in ("os", "version", "architecture", "profile")):
        raise PackageError("Manifest target needs os, version, architecture and profile strings.")
    producers = meta["expected_producers"]
    if not isinstance(producers, list) or not producers or not all(isinstance(p, str) and p for p in producers) or len(set(producers)) != len(producers):
        raise PackageError("expected_producers must be a nonempty list of unique strings.")
    names = meta.get("event_files")
    if not isinstance(names, list) or not names or len(names) > 16:
        raise PackageError("event_files must explicitly list between 1 and 16 producer files.")
    events = []
    seen_ids = set()
    last_sequence = {}
    summaries = {p: 0 for p in producers}
    for name in names:
        raw = read(name)
        for line_no, line in enumerate(raw.splitlines(), 1):
            if not line.strip():
                continue
            if len(line) > MAX_LINE_BYTES:
                raise PackageError(f"{name}:{line_no}: record exceeds 64 KiB.")
            event = _json(line, f"{name}:{line_no}")
            if not isinstance(event, dict) or event.get("schema_version") != "casebook.capture.v1":
                raise PackageError(f"{name}:{line_no}: unsupported event schema.")
            for field in ("run_id", "target_session_id", "clock_domain_id"):
                if event.get(field) != meta[field]:
                    raise PackageError(f"{name}:{line_no}: {field} differs from the manifest.")
            producer = event.get("producer_id")
            if not isinstance(producer, str) or producer not in summaries:
                raise PackageError(f"{name}:{line_no}: undeclared producer.")
            eid = event.get("event_id")
            if not isinstance(eid, str) or not eid or eid in seen_ids:
                raise PackageError(f"{name}:{line_no}: absent or duplicate event_id.")
            seq = event.get("sequence")
            if not isinstance(seq, int) or isinstance(seq, bool) or seq < 0 or seq <= last_sequence.get(producer, -1):
                raise PackageError(f"{name}:{line_no}: producer sequence is not strictly increasing.")
            ts = event.get("ts_ns")
            if not isinstance(ts, str) or len(ts) > 20 or not ts.isascii() or not ts.isdecimal() or int(ts) > (1 << 64) - 1:
                raise PackageError(f"{name}:{line_no}: timestamp must be an unsigned 64-bit decimal string.")
            if event.get("event_type") == "capture.summary":
                summaries[producer] += 1
            seen_ids.add(eid)
            last_sequence[producer] = seq
            events.append(event)
            if len(events) > MAX_EVENTS:
                raise PackageError("Capture exceeds the 100,000 event limit.")
    responses = _json(read("responses.json"), "responses.json")
    telemetry = _json(read("telemetry.json"), "telemetry.json")
    if not isinstance(responses, list) or not isinstance(telemetry, dict):
        raise PackageError("responses.json must be an array and telemetry.json an object.")
    manifest = {k: deepcopy(meta[k]) for k in REQUIRED}
    manifest["schema_version"] = "casebook.manifest.v1"
    manifest["files"] = files
    manifest["sequence_bounds"] = {p: {"last": last_sequence.get(p), "summary_count": summaries[p]} for p in producers}
    manifest["verification"] = {
        "host_validated": False,
        "qnx_build_verified": False,
        "target_execution_verified": False,
        "note": "Packaging checks byte integrity and record scope only. Provenance is an operator assertion, not an authenticated runtime attestation.",
    }
    for optional in ("runtime", "scenario", "build", "capture_status"):
        if optional in meta:
            manifest[optional] = deepcopy(meta[optional])
    policy = deepcopy(meta.get("policy", {"operation": "control.request", "budget_ns": "10000000"}))
    if not isinstance(policy, dict):
        raise PackageError("policy must be an object.")
    return {"manifest": manifest, "events": events, "responses": responses,
            "telemetry": telemetry, "policy": policy}


def write_capture(capture: dict, output: str | Path) -> str:
    path = Path(output)
    if path.exists() or path.is_symlink():
        raise PackageError("Output already exists; choose a fresh capture path.")
    raw = (json.dumps(capture, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    if len(raw) > MAX_TOTAL_BYTES:
        raise PackageError("Packaged JSON exceeds the 50 MiB import limit. Split the workload into smaller complete runs; do not truncate evidence.")
    # Exclusive create prevents silently replacing a source or another capture.
    try:
        with path.open("xb") as handle:
            handle.write(raw)
    except OSError as exc:
        raise PackageError(f"Cannot create output: {exc}") from exc
    return hashlib.sha256(raw).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        capture = build_capture(args.directory)
        digest = write_capture(capture, args.output)
    except (OSError, PackageError) as exc:
        parser.exit(2, f"capture packaging failed: {exc}\n")
    print(json.dumps({"output": str(args.output), "sha256": digest, "events": len(capture["events"]),
                      "source_kind": capture["manifest"]["source_kind"], "target_execution_verified": False}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
